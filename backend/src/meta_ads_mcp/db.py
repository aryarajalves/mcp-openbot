"""Camada de persistência PostgreSQL (com pool configurável) e repositório em memória para testes."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any, Protocol

from psycopg_pool import ConnectionPool

from meta_ads_mcp.config import DatabaseConfig
from meta_ads_mcp.security import TokenCipher, hash_password, mask_token

_BM_SELECTION_KEY = "bm_selection"
DEFAULT_PAGE = 1
DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def validate_pagination_params(page: int, limit: int) -> tuple[int, int]:
    """Valida parâmetros de paginação offset garantindo teto máximo."""
    if isinstance(page, bool) or page < 1:
        raise ValueError("Parâmetro 'page' deve ser >= 1.")
    if isinstance(limit, bool) or limit < 1 or limit > MAX_LIMIT:
        raise ValueError(f"Parâmetro 'limit' deve estar entre 1 e {MAX_LIMIT}.")
    return page, limit


class AdminRepository(Protocol):
    """Contrato do repositório de usuários, BMs e configuração ativa."""

    def ensure_super_admin(self, email: str | None, password: str | None) -> bool: ...
    def get_user_by_email(self, email: str) -> dict[str, Any] | None: ...
    def update_user_password_hash(self, user_id: int, new_password_hash: str) -> None: ...
    def list_bms(
        self,
        *,
        page: int = DEFAULT_PAGE,
        limit: int = DEFAULT_LIMIT,
        search: str | None = None,
        is_active: bool | None = None,
    ) -> dict[str, Any]: ...
    def get_bm(self, bm_id: int) -> dict[str, Any] | None: ...
    def create_bm(
        self,
        name: str,
        access_token: str,
        allowed_account_ids: str = "",
        is_active: bool = True,
    ) -> dict[str, Any]: ...
    def update_bm(
        self,
        bm_id: int,
        *,
        name: str | None = None,
        access_token: str | None = None,
        allowed_account_ids: str | None = None,
        is_active: bool | None = None,
    ) -> dict[str, Any] | None: ...
    def delete_bm(self, bm_id: int) -> bool: ...
    def get_bm_selection(self) -> dict[str, Any]: ...
    def set_bm_selection(
        self, mode: str, selected_bm_id: int | None
    ) -> dict[str, Any]: ...
    def get_active_bms_with_tokens(
        self, limit: int = MAX_LIMIT
    ) -> list[dict[str, Any]]: ...


class PostgresDatabase:
    """Gerencia pool PostgreSQL direto e CRUD de Super Admin / BMs."""

    def __init__(self, config: DatabaseConfig, cipher: TokenCipher) -> None:
        if not config.database_url:
            raise ValueError("DATABASE_URL é obrigatória para inicializar o PostgreSQL.")
        self.config = config
        self.cipher = cipher
        self.pool = ConnectionPool(
            conninfo=config.database_url,
            min_size=config.min_size,
            max_size=config.max_size,
            max_idle=config.max_idle_seconds,
            open=False,
        )

    def open(self) -> None:
        """Abre o pool de conexões com o PostgreSQL."""
        self.pool.open(wait=True)

    def close(self) -> None:
        """Fecha o pool de conexões com o PostgreSQL."""
        self.pool.close()

    def init_schema(self) -> None:
        """Cria as tabelas necessárias se ainda não existirem."""
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        id SERIAL PRIMARY KEY,
                        email TEXT UNIQUE NOT NULL,
                        password_hash TEXT NOT NULL,
                        role TEXT NOT NULL DEFAULT 'super_admin',
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    CREATE TABLE IF NOT EXISTS business_managers (
                        id SERIAL PRIMARY KEY,
                        name TEXT NOT NULL,
                        token_encrypted TEXT NOT NULL,
                        allowed_account_ids TEXT NOT NULL DEFAULT '',
                        is_active BOOLEAN NOT NULL DEFAULT TRUE,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    CREATE INDEX IF NOT EXISTS idx_business_managers_is_active_id
                        ON business_managers (is_active, id);
                    CREATE INDEX IF NOT EXISTS idx_business_managers_name_lower
                        ON business_managers (LOWER(name));
                    CREATE TABLE IF NOT EXISTS app_settings (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL,
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """
                )
            conn.commit()

    def ensure_super_admin(self, email: str | None, password: str | None) -> bool:
        """Garante a existência do primeiro Super Admin configurado na env."""
        if not email or not password:
            return False
        normalized_email = email.strip().lower()
        pw_hash = hash_password(password)
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO users (email, password_hash, role)
                    VALUES (%s, %s, 'super_admin')
                    ON CONFLICT (email) DO NOTHING
                    RETURNING id;
                    """,
                    (normalized_email, pw_hash),
                )
                created = cur.fetchone() is not None
            conn.commit()
        return created

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        normalized_email = email.strip().lower()
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, email, password_hash, role, created_at
                    FROM users
                    WHERE email = %s;
                    """,
                    (normalized_email,),
                )
                row = cur.fetchone()
        if row is None:
            return None
        return {
            "id": row[0],
            "email": row[1],
            "password_hash": row[2],
            "role": row[3],
            "created_at": row[4].isoformat(),
        }

    def update_user_password_hash(
        self, user_id: int, new_password_hash: str
    ) -> None:
        """Atualiza o hash da senha de um usuário (ex.: migração automática para Argon2id)."""
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE users SET password_hash = %s WHERE id = %s;",
                    (new_password_hash, user_id),
                )
            conn.commit()

    def _row_to_bm(self, row: tuple[Any, ...]) -> dict[str, Any]:
        decrypted = self.cipher.decrypt(row[2])
        return {
            "id": row[0],
            "name": row[1],
            "token_masked": mask_token(decrypted),
            "allowed_account_ids": row[3],
            "is_active": bool(row[4]),
            "created_at": row[5].isoformat(),
            "updated_at": row[6].isoformat(),
        }

    def list_bms(
        self,
        *,
        page: int = DEFAULT_PAGE,
        limit: int = DEFAULT_LIMIT,
        search: str | None = None,
        is_active: bool | None = None,
    ) -> dict[str, Any]:
        validate_pagination_params(page, limit)
        conditions: list[str] = []
        params: list[Any] = []
        if is_active is not None:
            conditions.append("is_active = %s")
            params.append(is_active)
        cleaned_search = search.strip() if search is not None else ""
        if cleaned_search:
            conditions.append("(name ILIKE %s OR allowed_account_ids ILIKE %s)")
            like_pattern = f"%{cleaned_search}%"
            params.extend([like_pattern, like_pattern])

        where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        offset = (page - 1) * limit

        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT COUNT(*) FROM business_managers {where_sql};",
                    tuple(params),
                )
                count_row = cur.fetchone()
                total = int(count_row[0]) if count_row is not None else 0

                cur.execute(
                    f"""
                    SELECT id, name, token_encrypted, allowed_account_ids, is_active, created_at, updated_at
                    FROM business_managers
                    {where_sql}
                    ORDER BY id ASC
                    LIMIT %s OFFSET %s;
                    """,
                    tuple([*params, limit, offset]),
                )
                rows = cur.fetchall()

        total_pages = (total + limit - 1) // limit if total > 0 else 0
        return {
            "items": [self._row_to_bm(row) for row in rows],
            "total": total,
            "page": page,
            "limit": limit,
            "total_pages": total_pages,
        }

    def get_bm(self, bm_id: int) -> dict[str, Any] | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, name, token_encrypted, allowed_account_ids, is_active, created_at, updated_at
                    FROM business_managers
                    WHERE id = %s;
                    """,
                    (bm_id,),
                )
                row = cur.fetchone()
        return self._row_to_bm(row) if row is not None else None

    def create_bm(
        self,
        name: str,
        access_token: str,
        allowed_account_ids: str = "",
        is_active: bool = True,
    ) -> dict[str, Any]:
        encrypted = self.cipher.encrypt(access_token.strip())
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO business_managers (name, token_encrypted, allowed_account_ids, is_active)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id, name, token_encrypted, allowed_account_ids, is_active, created_at, updated_at;
                    """,
                    (name.strip(), encrypted, allowed_account_ids.strip(), is_active),
                )
                row = cur.fetchone()
            conn.commit()
        assert row is not None
        return self._row_to_bm(row)

    def update_bm(
        self,
        bm_id: int,
        *,
        name: str | None = None,
        access_token: str | None = None,
        allowed_account_ids: str | None = None,
        is_active: bool | None = None,
    ) -> dict[str, Any] | None:
        assignments: list[str] = []
        values: list[Any] = []
        if name is not None:
            assignments.append("name = %s")
            values.append(name.strip())
        if access_token is not None and access_token.strip():
            assignments.append("token_encrypted = %s")
            values.append(self.cipher.encrypt(access_token.strip()))
        if allowed_account_ids is not None:
            assignments.append("allowed_account_ids = %s")
            values.append(allowed_account_ids.strip())
        if is_active is not None:
            assignments.append("is_active = %s")
            values.append(is_active)

        if not assignments:
            return self.get_bm(bm_id)

        assignments.append("updated_at = NOW()")
        values.append(bm_id)
        query = f"""
            UPDATE business_managers
            SET {", ".join(assignments)}
            WHERE id = %s
            RETURNING id, name, token_encrypted, allowed_account_ids, is_active, created_at, updated_at;
        """
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, tuple(values))
                row = cur.fetchone()
            conn.commit()
        return self._row_to_bm(row) if row is not None else None

    def delete_bm(self, bm_id: int) -> bool:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM business_managers WHERE id = %s RETURNING id;",
                    (bm_id,),
                )
                deleted = cur.fetchone() is not None
            conn.commit()
        if deleted:
            selection = self.get_bm_selection()
            if selection["selected_bm_id"] == bm_id:
                self.set_bm_selection("all", None)
        return deleted

    def get_bm_selection(self) -> dict[str, Any]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT value FROM app_settings WHERE key = %s;",
                    (_BM_SELECTION_KEY,),
                )
                row = cur.fetchone()
        if row is None:
            return {"mode": "all", "selected_bm_id": None}
        data = json.loads(row[0])
        return {
            "mode": data.get("mode", "all"),
            "selected_bm_id": data.get("selected_bm_id"),
        }

    def set_bm_selection(
        self, mode: str, selected_bm_id: int | None
    ) -> dict[str, Any]:
        payload = {"mode": mode, "selected_bm_id": selected_bm_id}
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO app_settings (key, value, updated_at)
                    VALUES (%s, %s, NOW())
                    ON CONFLICT (key) DO UPDATE
                    SET value = EXCLUDED.value, updated_at = NOW();
                    """,
                    (_BM_SELECTION_KEY, json.dumps(payload)),
                )
            conn.commit()
        return payload

    def get_active_bms_with_tokens(
        self, limit: int = MAX_LIMIT
    ) -> list[dict[str, Any]]:
        """Retorna as BMs ativas (com token descriptografado) conforme o dropdown do painel."""
        validate_pagination_params(DEFAULT_PAGE, limit)
        selection = self.get_bm_selection()
        mode = selection.get("mode", "all")
        selected_id = selection.get("selected_bm_id")

        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                if mode == "single" and selected_id is not None:
                    cur.execute(
                        """
                        SELECT id, name, token_encrypted, allowed_account_ids
                        FROM business_managers
                        WHERE id = %s AND is_active = TRUE
                        LIMIT 1;
                        """,
                        (selected_id,),
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, name, token_encrypted, allowed_account_ids
                        FROM business_managers
                        WHERE is_active = TRUE
                        ORDER BY id ASC
                        LIMIT %s;
                        """,
                        (limit,),
                    )
                rows = cur.fetchall()

        return [
            {
                "id": row[0],
                "name": row[1],
                "access_token": self.cipher.decrypt(row[2]),
                "allowed_account_ids": row[3],
            }
            for row in rows
        ]


class InMemoryAdminRepository:
    """Repositório em memória para testes unitários sem dependência de PostgreSQL."""

    def __init__(self, cipher: TokenCipher) -> None:
        self.cipher = cipher
        self._users: dict[str, dict[str, Any]] = {}
        self._bms: dict[int, dict[str, Any]] = {}
        self._next_user_id = 1
        self._next_bm_id = 1
        self._selection: dict[str, Any] = {"mode": "all", "selected_bm_id": None}

    def ensure_super_admin(self, email: str | None, password: str | None) -> bool:
        if not email or not password:
            return False
        normalized = email.strip().lower()
        if normalized in self._users:
            return False
        self._users[normalized] = {
            "id": self._next_user_id,
            "email": normalized,
            "password_hash": hash_password(password),
            "role": "super_admin",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self._next_user_id += 1
        return True

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        user = self._users.get(email.strip().lower())
        return dict(user) if user is not None else None

    def update_user_password_hash(
        self, user_id: int, new_password_hash: str
    ) -> None:
        for user in self._users.values():
            if user["id"] == user_id:
                user["password_hash"] = new_password_hash
                break

    def _serialize_bm(self, record: dict[str, Any]) -> dict[str, Any]:
        decrypted = self.cipher.decrypt(record["token_encrypted"])
        return {
            "id": record["id"],
            "name": record["name"],
            "token_masked": mask_token(decrypted),
            "allowed_account_ids": record["allowed_account_ids"],
            "is_active": record["is_active"],
            "created_at": record["created_at"],
            "updated_at": record["updated_at"],
        }

    def list_bms(
        self,
        *,
        page: int = DEFAULT_PAGE,
        limit: int = DEFAULT_LIMIT,
        search: str | None = None,
        is_active: bool | None = None,
    ) -> dict[str, Any]:
        validate_pagination_params(page, limit)
        cleaned_search = search.strip().lower() if search is not None else ""
        filtered = [
            self._bms[bm_id]
            for bm_id in sorted(self._bms.keys())
            if (is_active is None or bool(self._bms[bm_id]["is_active"]) is is_active)
            and (
                not cleaned_search
                or cleaned_search in self._bms[bm_id]["name"].lower()
                or cleaned_search in self._bms[bm_id]["allowed_account_ids"].lower()
            )
        ]
        total = len(filtered)
        total_pages = (total + limit - 1) // limit if total > 0 else 0
        offset = (page - 1) * limit
        page_records = filtered[offset : offset + limit]
        return {
            "items": [self._serialize_bm(rec) for rec in page_records],
            "total": total,
            "page": page,
            "limit": limit,
            "total_pages": total_pages,
        }

    def get_bm(self, bm_id: int) -> dict[str, Any] | None:
        record = self._bms.get(bm_id)
        return self._serialize_bm(record) if record is not None else None

    def create_bm(
        self,
        name: str,
        access_token: str,
        allowed_account_ids: str = "",
        is_active: bool = True,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        bm_id = self._next_bm_id
        self._next_bm_id += 1
        self._bms[bm_id] = {
            "id": bm_id,
            "name": name.strip(),
            "token_encrypted": self.cipher.encrypt(access_token.strip()),
            "allowed_account_ids": allowed_account_ids.strip(),
            "is_active": is_active,
            "created_at": now,
            "updated_at": now,
        }
        return self._serialize_bm(self._bms[bm_id])

    def update_bm(
        self,
        bm_id: int,
        *,
        name: str | None = None,
        access_token: str | None = None,
        allowed_account_ids: str | None = None,
        is_active: bool | None = None,
    ) -> dict[str, Any] | None:
        record = self._bms.get(bm_id)
        if record is None:
            return None
        if name is not None:
            record["name"] = name.strip()
        if access_token is not None and access_token.strip():
            record["token_encrypted"] = self.cipher.encrypt(access_token.strip())
        if allowed_account_ids is not None:
            record["allowed_account_ids"] = allowed_account_ids.strip()
        if is_active is not None:
            record["is_active"] = is_active
        record["updated_at"] = datetime.now(timezone.utc).isoformat()
        return self._serialize_bm(record)

    def delete_bm(self, bm_id: int) -> bool:
        if bm_id not in self._bms:
            return False
        del self._bms[bm_id]
        if self._selection["selected_bm_id"] == bm_id:
            self._selection = {"mode": "all", "selected_bm_id": None}
        return True

    def get_bm_selection(self) -> dict[str, Any]:
        return dict(self._selection)

    def set_bm_selection(
        self, mode: str, selected_bm_id: int | None
    ) -> dict[str, Any]:
        self._selection = {"mode": mode, "selected_bm_id": selected_bm_id}
        return dict(self._selection)

    def get_active_bms_with_tokens(
        self, limit: int = MAX_LIMIT
    ) -> list[dict[str, Any]]:
        validate_pagination_params(DEFAULT_PAGE, limit)
        selection = self.get_bm_selection()
        mode = selection.get("mode", "all")
        selected_id = selection.get("selected_bm_id")

        if mode == "single" and selected_id is not None:
            record = self._bms.get(selected_id)
            if record is None or not record["is_active"]:
                return []
            records = [record]
        else:
            records = [
                self._bms[bm_id]
                for bm_id in sorted(self._bms.keys())
                if self._bms[bm_id]["is_active"]
            ][:limit]

        return [
            {
                "id": rec["id"],
                "name": rec["name"],
                "access_token": self.cipher.decrypt(rec["token_encrypted"]),
                "allowed_account_ids": rec["allowed_account_ids"],
            }
            for rec in records
        ]

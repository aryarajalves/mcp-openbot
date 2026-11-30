"""Testes unitários para configuração PostgreSQL, segurança e API administrativa React."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import anyio
import pytest

from meta_ads_mcp.admin_api import create_admin_routes
from meta_ads_mcp.config import (
    AdminAuthConfig,
    DatabaseConfig,
    load_database_config,
)
from meta_ads_mcp.db import InMemoryAdminRepository, PostgresDatabase
from meta_ads_mcp.security import (
    LoginRateLimiter,
    TokenCipher,
    create_access_token,
    decode_access_token,
    hash_password,
    mask_token,
    needs_password_rehash,
    verify_password,
)
from meta_ads_mcp.server import build_http_app, create_server


async def _call_asgi(
    app: Any,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
    req_headers = list(headers or [])
    if body is not None:
        req_headers.append((b"content-type", b"application/json"))

    status_code = 0
    response_headers: dict[str, str] = {}
    chunks: list[bytes] = []

    clean_path, _, query_str = path.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": clean_path,
        "raw_path": clean_path.encode("ascii"),
        "query_string": query_str.encode("ascii"),
        "headers": req_headers,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8000),
    }

    sent = False
    done = anyio.Event()

    async def receive() -> dict[str, Any]:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": raw_body, "more_body": False}
        await done.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status_code, response_headers
        if message["type"] == "http.response.start":
            status_code = message["status"]
            response_headers = {
                k.decode("latin-1").lower(): v.decode("latin-1")
                for k, v in message.get("headers", [])
            }
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    await app(scope, receive, send)
    done.set()
    return status_code, response_headers, b"".join(chunks)


def _request(
    app: Any,
    method: str,
    path: str,
    *,
    body: dict[str, Any] | None = None,
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    return anyio.run(_call_asgi, app, method, path, body, headers)


def test_load_database_config_reads_pool_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db:5432/mcp")
    monkeypatch.setenv("DB_POOL_MIN_SIZE", "3")
    monkeypatch.setenv("DB_POOL_MAX_IDLE_SECONDS", "180")
    monkeypatch.setenv("DB_POOL_MAX_SIZE", "12")

    cfg = load_database_config()
    assert cfg.database_url == "postgresql://user:pass@db:5432/mcp"
    assert cfg.min_size == 3
    assert cfg.max_idle_seconds == 180.0
    assert cfg.max_size == 12


@pytest.mark.parametrize(
    "kwargs",
    [
        {"min_size": 0, "max_size": 5, "max_idle_seconds": 60},
        {"min_size": 5, "max_size": 3, "max_idle_seconds": 60},
        {"min_size": 1, "max_size": 5, "max_idle_seconds": 0},
    ],
)
def test_database_config_validation(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        DatabaseConfig(database_url="postgresql://u:p@h:5432/db", **kwargs)


def test_postgres_database_configures_pool_without_connecting() -> None:
    cfg = DatabaseConfig(
        database_url="postgresql://postgres:secret@postgres:5432/mcp_meta_ads",
        min_size=2,
        max_idle_seconds=300,
        max_size=10,
    )
    db = PostgresDatabase(cfg, TokenCipher("enc-key"))
    assert db.pool.min_size == 2
    assert db.pool.max_size == 10
    assert db.pool.max_idle == 300


def test_security_password_cipher_mask_and_jwt() -> None:
    pw_hash = hash_password("MinhaSenhaForte!123")
    assert pw_hash.startswith("$argon2id$")
    assert not needs_password_rehash(pw_hash)
    assert verify_password("MinhaSenhaForte!123", pw_hash)
    assert not verify_password("errada", pw_hash)
    assert not verify_password("x", "formato-invalido")

    salt = bytes.fromhex("00112233445566778899aabbccddeeff")
    legacy_digest = hashlib.pbkdf2_hmac("sha256", b"SenhaLegada!1", salt, 1000)
    legacy_hash = f"pbkdf2_sha256$1000${salt.hex()}${legacy_digest.hex()}"
    assert verify_password("SenhaLegada!1", legacy_hash)
    assert not verify_password("errada", legacy_hash)
    assert needs_password_rehash(legacy_hash)

    cipher = TokenCipher("chave-secreta-32")
    encrypted = cipher.encrypt("EAA1234567890TOKENFINAL")
    assert "EAA1234567890" not in encrypted
    assert cipher.decrypt(encrypted) == "EAA1234567890TOKENFINAL"
    assert mask_token("EAA1234567890TOKENFINAL") == "EAA123...INAL"
    assert mask_token("curto") == "***"

    jwt_secret = "jwt-secret-test-minimum-32-bytes-long!"
    token = create_access_token(1, "admin@empresa.com", "super_admin", jwt_secret)
    claims = decode_access_token(token, jwt_secret)
    assert claims["sub"] == "1"
    assert claims["email"] == "admin@empresa.com"
    assert claims["role"] == "super_admin"


def test_admin_api_auth_crud_and_dropdown_selection(tmp_path: Path) -> None:
    auth_config = AdminAuthConfig(
        super_admin_email="super@crassus.com",
        super_admin_password="SenhaSuperSegura!1",
        jwt_secret="jwt-secret-test-minimum-32-bytes-long!",
        encryption_key="enc-secret-test",
    )
    repo = InMemoryAdminRepository(TokenCipher(auth_config.encryption_key))
    assert repo.ensure_super_admin(
        auth_config.super_admin_email, auth_config.super_admin_password
    )
    assert not repo.ensure_super_admin(
        auth_config.super_admin_email, auth_config.super_admin_password
    )

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html><body>React Admin</body></html>")

    app = build_http_app(
        create_server(),
        transport="streamable-http",
        host="0.0.0.0",
        api_token="mcp-bearer-token",
        admin_repo=repo,
        auth_config=auth_config,
        static_dir=static_dir,
    )

    # SPA acessível sem MCP_API_TOKEN; /mcp continua protegido
    spa_status, _, spa_body = _request(app, "GET", "/")
    assert spa_status == 200
    assert b"React Admin" in spa_body

    mcp_status, _, _ = _request(app, "POST", "/mcp")
    assert mcp_status == 401

    # Sem JWT, /api/bms retorna 401
    unauth_status, _, _ = _request(app, "GET", "/api/bms")
    assert unauth_status == 401

    # Login com senha errada -> 401
    bad_login_status, _, _ = _request(
        app,
        "POST",
        "/api/auth/login",
        body={"email": "super@crassus.com", "password": "errada"},
    )
    assert bad_login_status == 401

    # Login válido
    login_status, _, login_body = _request(
        app,
        "POST",
        "/api/auth/login",
        body={"email": "super@crassus.com", "password": "SenhaSuperSegura!1"},
    )
    assert login_status == 200
    login_data = json.loads(login_body)
    assert login_data["user"]["email"] == "super@crassus.com"
    assert login_data["user"]["role"] == "super_admin"
    jwt_headers = [(b"authorization", f"Bearer {login_data['token']}".encode("ascii"))]

    # Criar BM
    create_status, _, create_body = _request(
        app,
        "POST",
        "/api/bms",
        body={
            "name": "BM Principal Crassus",
            "access_token": "EAAXYZ1234567890ABCD",
            "allowed_account_ids": "act_1001, act_1002",
            "is_active": True,
        },
        headers=jwt_headers,
    )
    assert create_status == 201
    created_bm = json.loads(create_body)["item"]
    assert created_bm["name"] == "BM Principal Crassus"
    assert created_bm["token_masked"] == "EAAXYZ...ABCD"
    assert "EAAXYZ1234567890ABCD" not in create_body.decode("utf-8")
    bm_id = created_bm["id"]

    # Selecionar BM específica no dropdown
    sel_status, _, sel_body = _request(
        app,
        "PUT",
        "/api/settings/bm-selection",
        body={"mode": "single", "selected_bm_id": bm_id},
        headers=jwt_headers,
    )
    assert sel_status == 200
    assert json.loads(sel_body)["selection"] == {
        "mode": "single",
        "selected_bm_id": bm_id,
    }

    # Atualizar BM (desativar)
    upd_status, _, upd_body = _request(
        app,
        "PUT",
        f"/api/bms/{bm_id}",
        body={"is_active": False, "name": "BM Contingencia 01"},
        headers=jwt_headers,
    )
    assert upd_status == 200
    assert json.loads(upd_body)["item"]["is_active"] is False
    assert json.loads(upd_body)["item"]["name"] == "BM Contingencia 01"

    # Excluir BM volta seleção para "all"
    del_status, _, del_body = _request(
        app,
        "DELETE",
        f"/api/bms/{bm_id}",
        headers=jwt_headers,
    )
    assert del_status == 200
    assert json.loads(del_body)["selection"] == {
        "mode": "all",
        "selected_bm_id": None,
    }


def test_admin_api_returns_503_when_postgres_not_configured() -> None:
    app = build_http_app(
        create_server(),
        transport="streamable-http",
        host="0.0.0.0",
        admin_repo=None,
        enable_postgres_from_env=False,
    )
    status, _, body = _request(
        app,
        "POST",
        "/api/auth/login",
        body={"email": "a@b.com", "password": "123"},
    )
    assert status == 503
    assert "PostgreSQL não configurado" in json.loads(body)["error"]


def test_login_upgrades_legacy_pbkdf2_hash_to_argon2id() -> None:
    auth_config = AdminAuthConfig(
        super_admin_email="legacy@crassus.com",
        super_admin_password="SenhaLegada!1",
        jwt_secret="jwt-secret-test-minimum-32-bytes-long!",
        encryption_key="enc-secret-test",
    )
    repo = InMemoryAdminRepository(TokenCipher(auth_config.encryption_key))
    salt = bytes.fromhex("00112233445566778899aabbccddeeff")
    legacy_digest = hashlib.pbkdf2_hmac("sha256", b"SenhaLegada!1", salt, 1000)
    repo._users["legacy@crassus.com"] = {
        "id": 1,
        "email": "legacy@crassus.com",
        "password_hash": f"pbkdf2_sha256$1000${salt.hex()}${legacy_digest.hex()}",
        "role": "super_admin",
        "created_at": "2026-11-28T15:00:00Z",
    }

    app = build_http_app(
        create_server(),
        transport="streamable-http",
        host="0.0.0.0",
        admin_repo=repo,
        auth_config=auth_config,
    )

    status, _, _ = _request(
        app,
        "POST",
        "/api/auth/login",
        body={"email": "legacy@crassus.com", "password": "SenhaLegada!1"},
    )
    assert status == 200
    upgraded = repo.get_user_by_email("legacy@crassus.com")
    assert upgraded is not None
    assert upgraded["password_hash"].startswith("$argon2id$")


def test_login_rate_limiter_blocks_after_max_failures_and_resets() -> None:
    from starlette.applications import Starlette

    now = [1000.0]
    limiter = LoginRateLimiter(max_attempts=5, window_seconds=900, clock=lambda: now[0])
    auth_config = AdminAuthConfig(
        super_admin_email="super@crassus.com",
        super_admin_password="SenhaSuperSegura!1",
        jwt_secret="jwt-secret-test-minimum-32-bytes-long!",
        encryption_key="enc-secret-test",
    )
    repo = InMemoryAdminRepository(TokenCipher(auth_config.encryption_key))
    repo.ensure_super_admin(
        auth_config.super_admin_email, auth_config.super_admin_password
    )

    app = Starlette(
        routes=create_admin_routes(
            lambda: repo, auth_config, rate_limiter=limiter
        )
    )

    ip1_headers = [(b"x-forwarded-for", b"203.0.113.10, 10.0.0.1")]
    for _ in range(5):
        status, _, _ = _request(
            app,
            "POST",
            "/api/auth/login",
            body={"email": "super@crassus.com", "password": "errada"},
            headers=ip1_headers,
        )
        assert status == 401

    blocked_status, blocked_headers, blocked_body = _request(
        app,
        "POST",
        "/api/auth/login",
        body={"email": "super@crassus.com", "password": "SenhaSuperSegura!1"},
        headers=ip1_headers,
    )
    assert blocked_status == 429
    assert int(blocked_headers["retry-after"]) == 900
    assert "Muitas tentativas de login" in json.loads(blocked_body)["error"]

    # Outro IP continua podendo logar normalmente
    other_ip_status, _, _ = _request(
        app,
        "POST",
        "/api/auth/login",
        body={"email": "super@crassus.com", "password": "SenhaSuperSegura!1"},
        headers=[(b"x-forwarded-for", b"198.51.100.7")],
    )
    assert other_ip_status == 200

    # Avançar o relógio além da janela de 900s libera o IP1
    now[0] += 901.0
    unblocked_status, _, _ = _request(
        app,
        "POST",
        "/api/auth/login",
        body={"email": "super@crassus.com", "password": "SenhaSuperSegura!1"},
        headers=ip1_headers,
    )
    assert unblocked_status == 200


def test_spa_routes_serve_public_root_files_and_keep_mcp_protected(
    tmp_path: Path,
) -> None:
    static_dir = tmp_path / "static"
    assets_dir = static_dir / "assets"
    assets_dir.mkdir(parents=True)
    (static_dir / "index.html").write_text("<html><body>React Admin</body></html>")
    hero_bytes = b"\xff\xd8\xff\xe0fake-jpeg"
    (static_dir / "login-hero.jpg").write_bytes(hero_bytes)
    (assets_dir / "app.js").write_text("console.log('ok');")

    app = build_http_app(
        create_server(),
        transport="streamable-http",
        host="0.0.0.0",
        api_token="mcp-bearer-token",
        static_dir=static_dir,
    )

    hero_status, hero_headers, hero_body = _request(app, "GET", "/login-hero.jpg")
    assert hero_status == 200
    assert hero_headers["content-type"].startswith("image/jpeg")
    assert hero_body == hero_bytes

    asset_status, _, asset_body = _request(app, "GET", "/assets/app.js")
    assert asset_status == 200
    assert b"console.log('ok');" in asset_body

    missing_status, _, _ = _request(app, "GET", "/nao-existe.jpg")
    assert missing_status == 404

    mcp_status, _, _ = _request(app, "POST", "/mcp")
    assert mcp_status == 401


def test_admin_api_bms_pagination_filters_and_validation() -> None:
    auth_config = AdminAuthConfig(
        super_admin_email="super@crassus.com",
        super_admin_password="SenhaSuperSegura!1",
        jwt_secret="jwt-secret-test-minimum-32-bytes-long!",
        encryption_key="enc-secret-test",
    )
    repo = InMemoryAdminRepository(TokenCipher(auth_config.encryption_key))
    repo.ensure_super_admin(
        auth_config.super_admin_email, auth_config.super_admin_password
    )
    bm1 = repo.create_bm("BM Alpha", "EAA1111111111", allowed_account_ids="act_101", is_active=True)
    bm2 = repo.create_bm("BM Beta", "EAA2222222222", allowed_account_ids="act_202", is_active=False)
    bm3 = repo.create_bm("BM Gamma", "EAA3333333333", allowed_account_ids="act_303", is_active=True)
    bm4 = repo.create_bm("BM Delta", "EAA4444444444", allowed_account_ids="act_404", is_active=True)
    repo.set_bm_selection("single", bm4["id"])

    app = build_http_app(
        create_server(),
        transport="streamable-http",
        host="0.0.0.0",
        admin_repo=repo,
        auth_config=auth_config,
    )

    _, _, login_body = _request(
        app,
        "POST",
        "/api/auth/login",
        body={"email": "super@crassus.com", "password": "SenhaSuperSegura!1"},
    )
    token = json.loads(login_body)["token"]
    jwt_headers = [(b"authorization", f"Bearer {token}".encode("ascii"))]

    # Página 1 com limit=2
    st1, _, body1 = _request(app, "GET", "/api/bms?page=1&limit=2", headers=jwt_headers)
    assert st1 == 200
    data1 = json.loads(body1)
    assert [item["id"] for item in data1["items"]] == [bm1["id"], bm2["id"]]
    assert data1["total"] == 4
    assert data1["page"] == 1
    assert data1["limit"] == 2
    assert data1["total_pages"] == 2
    assert data1["selected_bm"]["id"] == bm4["id"]

    # Página 2 com limit=2
    st2, _, body2 = _request(app, "GET", "/api/bms?page=2&limit=2", headers=jwt_headers)
    assert st2 == 200
    data2 = json.loads(body2)
    assert [item["id"] for item in data2["items"]] == [bm3["id"], bm4["id"]]

    # Filtro is_active=true + busca textual
    st_active, _, body_active = _request(
        app, "GET", "/api/bms?is_active=true&limit=10", headers=jwt_headers
    )
    assert st_active == 200
    data_active = json.loads(body_active)
    assert [item["id"] for item in data_active["items"]] == [bm1["id"], bm3["id"], bm4["id"]]
    assert data_active["total"] == 3

    st_search, _, body_search = _request(
        app, "GET", "/api/bms?search=beta", headers=jwt_headers
    )
    assert st_search == 200
    assert [item["id"] for item in json.loads(body_search)["items"]] == [bm2["id"]]

    # Validação de limites e parâmetros inválidos
    for invalid_query in (
        "/api/bms?limit=101",
        "/api/bms?limit=0",
        "/api/bms?page=0",
        "/api/bms?is_active=talvez",
    ):
        err_status, _, err_body = _request(app, "GET", invalid_query, headers=jwt_headers)
        assert err_status == 400
        assert "error" in json.loads(err_body)

    # get_active_bms_with_tokens respeita teto e limit
    assert [bm["id"] for bm in repo.get_active_bms_with_tokens(limit=2)] == [bm4["id"]]
    repo.set_bm_selection("all", None)
    assert [bm["id"] for bm in repo.get_active_bms_with_tokens(limit=2)] == [bm1["id"], bm3["id"]]
    with pytest.raises(ValueError, match="limit"):
        repo.get_active_bms_with_tokens(limit=101)


def test_postgres_database_init_schema_and_list_bms_emit_indexes_and_limit() -> None:
    executed_queries: list[tuple[str, tuple[Any, ...] | None]] = []

    class FakeCursor:
        def __init__(self) -> None:
            self._call = 0

        def __enter__(self) -> FakeCursor:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> None:
            executed_queries.append((sql, params))
            self._call += 1

        def fetchone(self) -> tuple[Any, ...]:
            return (1,)

        def fetchall(self) -> list[tuple[Any, ...]]:
            return []

    class FakeConn:
        def __enter__(self) -> FakeConn:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def cursor(self) -> FakeCursor:
            return FakeCursor()

        def commit(self) -> None:
            return None

    class FakePool:
        def connection(self) -> FakeConn:
            return FakeConn()

    cfg = DatabaseConfig(database_url="postgresql://u:p@h:5432/db")
    db = PostgresDatabase(cfg, TokenCipher("enc-secret-test"))
    db.pool = FakePool()  # type: ignore[assignment]

    db.init_schema()
    schema_sql = executed_queries[0][0]
    assert "idx_business_managers_is_active_id" in schema_sql
    assert "idx_business_managers_name_lower" in schema_sql

    executed_queries.clear()
    result = db.list_bms(page=2, limit=15, search="Crassus", is_active=True)
    assert result["total"] == 1
    assert result["page"] == 2
    assert result["limit"] == 15
    assert result["total_pages"] == 1
    assert "SELECT COUNT(*) FROM business_managers WHERE is_active = %s AND (name ILIKE %s OR allowed_account_ids ILIKE %s);" in executed_queries[0][0]
    assert executed_queries[0][1] == (True, "%Crassus%", "%Crassus%")
    assert "ORDER BY id ASC" in executed_queries[1][0]
    assert "LIMIT %s OFFSET %s" in executed_queries[1][0]
    assert executed_queries[1][1] == (True, "%Crassus%", "%Crassus%", 15, 15)

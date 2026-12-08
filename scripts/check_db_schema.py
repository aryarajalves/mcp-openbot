"""Validador de schema e pool de conexões PostgreSQL (MCP - Meta Ads)."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[1]
REQUIRED_TABLES = ("users", "business_managers", "app_settings")
REQUIRED_INDEXES = ("idx_business_managers_is_active_id", "idx_business_managers_name_lower")


def check_db_schema(root_dir: Path = ROOT_DIR) -> list[str]:
    """Verifica se `db.py` possui DDL idempotente e ConnectionPool configurado."""
    db_path = root_dir / "backend" / "src" / "meta_ads_mcp" / "db.py"
    if not db_path.exists():
        return ["Arquivo backend/src/meta_ads_mcp/db.py não encontrado."]

    content = db_path.read_text(encoding="utf-8", errors="ignore")
    errors: list[str] = []

    if "ConnectionPool(" not in content:
        errors.append("ConnectionPool não encontrado em db.py.")
    for table in REQUIRED_TABLES:
        if f"CREATE TABLE IF NOT EXISTS {table}" not in content:
            errors.append(f"Tabela '{table}' sem CREATE TABLE IF NOT EXISTS em db.py.")
    for index in REQUIRED_INDEXES:
        if f"CREATE INDEX IF NOT EXISTS {index}" not in content:
            errors.append(f"Índice '{index}' sem CREATE INDEX IF NOT EXISTS em db.py.")

    return errors


def main() -> int:
    errors = check_db_schema()
    if errors:
        print("[ERRO] check_db_schema falhou:")
        for err in errors:
            print(f"  - {err}")
        return 1
    print("[OK] check_db_schema: tabelas, índices e ConnectionPool validados.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

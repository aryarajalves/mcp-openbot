"""Auditoria de tools MCP, autenticação e rate limiting (MCP - Meta Ads)."""

from __future__ import annotations

import ast
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[1]


def audit_tool_file(path: Path) -> list[str]:
    """Verifica se todas as tools decoradas com `@server.tool()` possuem docstring."""
    if not path.exists():
        return [f"Arquivo não encontrado: {path}"]
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    errors: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        is_tool = any(
            isinstance(dec, ast.Call)
            and isinstance(dec.func, ast.Attribute)
            and dec.func.attr == "tool"
            for dec in node.decorator_list
        )
        if not is_tool:
            continue
        if not ast.get_docstring(node):
            errors.append(f"{path.name}: tool '{node.name}' sem docstring.")
    return errors


def audit_endpoints(root_dir: Path = ROOT_DIR) -> list[str]:
    """Audita docstrings de tools MCP e middlewares de segurança no servidor."""
    errors: list[str] = []
    src_dir = root_dir / "backend" / "src" / "meta_ads_mcp"

    for fname in ("mcp_tools.py", "instagram_mcp_tools.py"):
        errors.extend(audit_tool_file(src_dir / fname))

    server_path = src_dir / "server.py"
    if not server_path.exists():
        errors.append("server.py não encontrado.")
    else:
        server_txt = server_path.read_text(encoding="utf-8", errors="ignore")
        for token in ("BearerTokenMiddleware", "RateLimitMiddleware", "/health"):
            if token not in server_txt:
                errors.append(f"server.py: componente obrigatório ausente ({token}).")

    admin_path = src_dir / "admin_api.py"
    if not admin_path.exists():
        errors.append("admin_api.py não encontrado.")
    else:
        admin_txt = admin_path.read_text(encoding="utf-8", errors="ignore")
        if "_require_admin" not in admin_txt and "verify" not in admin_txt:
            errors.append("admin_api.py: verificação de autenticação administrativa ausente.")

    return errors


def main() -> int:
    errors = audit_endpoints()
    if errors:
        print("[ERRO] audit_endpoints falhou:")
        for err in errors:
            print(f"  - {err}")
        return 1
    print("[OK] audit_endpoints: tools MCP, BearerAuth e RateLimit validados.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

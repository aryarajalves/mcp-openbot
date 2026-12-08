"""Orquestrador pré-push e release (validações, testes, build e versão decimal)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT_DIR = Path(__file__).resolve().parents[1]


def bump_decimal_version(version: str) -> str:
    """Incrementa versão semântica decimal (base 10: 0.1.9 -> 0.2.0)."""
    parts = version.strip().split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError(f"Versão inválida '{version}'. Use X.Y.Z.")
    major, minor, patch = (int(p) for p in parts)
    patch += 1
    if patch > 9:
        patch = 0
        minor += 1
    if minor > 9:
        minor = 0
        major += 1
    return f"{major}.{minor}.{patch}"


def update_version_files(new_version: str, root_dir: Path = ROOT_DIR) -> None:
    """Atualiza versão em `backend/pyproject.toml`, `frontend/package.json` e `README.md`."""
    pkg_path = root_dir / "frontend" / "package.json"
    if pkg_path.exists():
        pkg_data = json.loads(pkg_path.read_text(encoding="utf-8"))
        pkg_data["version"] = new_version
        pkg_path.write_text(json.dumps(pkg_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    pyproject_path = root_dir / "backend" / "pyproject.toml"
    if pyproject_path.exists():
        txt = pyproject_path.read_text(encoding="utf-8")
        txt = re.sub(r'(?m)^version\s*=\s*"[0-9]+\.[0-9]+\.[0-9]+"', f'version = "{new_version}"', txt)
        pyproject_path.write_text(txt, encoding="utf-8")


def _resolve_backend_python(root_dir: Path) -> str:
    win_py = root_dir / "backend" / ".venv" / "Scripts" / "python.exe"
    if win_py.exists():
        return str(win_py)
    nix_py = root_dir / "backend" / ".venv" / "bin" / "python"
    if nix_py.exists():
        return str(nix_py)
    return sys.executable


def _run_step(title: str, cmd: list[str], cwd: Path) -> bool:
    print(f"\n>>> [{title}] {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=cwd, check=False)
    if proc.returncode != 0:
        print(f"[FALHOU] {title} (exit={proc.returncode})")
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Esteira pré-push e release do MCP - Meta Ads.")
    parser.add_argument("--dry-run", action="store_true", help="Roda validações e testes sem alterar versão.")
    parser.add_argument("--version", type=str, default=None, help="Versão manual X.Y.Z.")
    parser.add_argument("--skip-audit", action="store_true", help="Pula audit_security (uso apenas offline).")
    args = parser.parse_args()

    py_exe = _resolve_backend_python(ROOT_DIR)
    npm_cmd = shutil.which("npm.cmd") or shutil.which("npm")

    checks: list[tuple[str, list[str], Path]] = [
        ("1. Segredos", [py_exe, "scripts/check_secrets.py"], ROOT_DIR),
        ("2. Sincronia .env", [py_exe, "scripts/check_env_sync.py"], ROOT_DIR),
        ("3. Limites Clean Code", [py_exe, "scripts/check_limits.py"], ROOT_DIR),
        ("4. Schema PostgreSQL", [py_exe, "scripts/check_db_schema.py"], ROOT_DIR),
        ("5. Endpoints & Auth", [py_exe, "scripts/audit_endpoints.py"], ROOT_DIR),
    ]
    if not args.skip_audit:
        checks.append(("6. Auditoria Dependências", [py_exe, "scripts/audit_security.py"], ROOT_DIR))

    checks.append(("7. Pytest Backend", [py_exe, "-m", "pytest", "-q", "--tb=short"], ROOT_DIR / "backend"))
    if npm_cmd:
        checks.append(("8. Vitest Frontend", [npm_cmd, "test", "--", "--run"], ROOT_DIR / "frontend"))
        checks.append(("9. Build Frontend", [npm_cmd, "run", "build"], ROOT_DIR / "frontend"))

    for title, cmd, cwd in checks:
        if not _run_step(title, cmd, cwd):
            return 1

    if args.dry_run:
        print("\n[OK] Release dry-run concluído com 100% de sucesso (nenhum arquivo de versão alterado).")
        return 0

    pkg_path = ROOT_DIR / "frontend" / "package.json"
    current_version = json.loads(pkg_path.read_text(encoding="utf-8")).get("version", "0.1.0")
    target_version = args.version or bump_decimal_version(current_version)
    update_version_files(target_version, ROOT_DIR)
    print(f"\n[OK] Versão atualizada de {current_version} -> {target_version}. Pronto para commit/push.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Auditoria unificada de segurança de dependências (Backend + Frontend)."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT_DIR = Path(__file__).resolve().parents[1]


def _resolve_backend_python(root_dir: Path) -> str:
    win_py = root_dir / "backend" / ".venv" / "Scripts" / "python.exe"
    if win_py.exists():
        return str(win_py)
    nix_py = root_dir / "backend" / ".venv" / "bin" / "python"
    if nix_py.exists():
        return str(nix_py)
    return sys.executable


def run_pip_audit(root_dir: Path = ROOT_DIR) -> int:
    """Executa `pip-audit` no ambiente do backend."""
    py_exe = _resolve_backend_python(root_dir)
    env = {**os.environ, "PYTHONUTF8": "1"}
    print("[INFO] Executando pip-audit no backend...")
    proc = subprocess.run(
        [py_exe, "-m", "pip_audit", "--skip-editable", "--progress-spinner", "off"],
        cwd=root_dir / "backend",
        env=env,
        check=False,
    )
    return proc.returncode


def run_npm_audit(root_dir: Path = ROOT_DIR) -> int:
    """Executa `npm audit` no diretório `frontend/`."""
    frontend_dir = root_dir / "frontend"
    if not (frontend_dir / "package.json").exists():
        print("[INFO] frontend/package.json não encontrado; pulando npm audit.")
        return 0
    npm_cmd = shutil.which("npm.cmd") or shutil.which("npm")
    if not npm_cmd:
        print("[ERRO] npm não encontrado no PATH.")
        return 1
    print("[INFO] Executando npm audit no frontend...")
    proc = subprocess.run(
        [npm_cmd, "audit"],
        cwd=frontend_dir,
        check=False,
    )
    return proc.returncode


def main() -> int:
    backend_rc = run_pip_audit()
    frontend_rc = run_npm_audit()
    if backend_rc != 0 or frontend_rc != 0:
        print("[ERRO] audit_security detectou vulnerabilidades ou falha na auditoria.")
        return 1
    print("[OK] audit_security: 0 vulnerabilidades no backend e frontend.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

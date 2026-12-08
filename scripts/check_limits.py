"""Validador de limites de linhas por arquivo (Clean Code - MCP - Meta Ads)."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[1]
FRONTEND_EXTS = {".js", ".jsx", ".ts", ".tsx", ".css"}
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "dist", "__pycache__", "backups_refactor"}


def count_lines(path: Path) -> int:
    """Conta o número de linhas de um arquivo texto."""
    with path.open("r", encoding="utf-8", errors="ignore") as f:
        return sum(1 for _ in f)


def check_limits(
    root_dir: Path = ROOT_DIR,
    backend_limit: int = 1000,
    frontend_limit: int = 500,
) -> tuple[list[tuple[str, int]], list[tuple[str, int]]]:
    """Retorna listas de arquivos que excedem os limites de backend e frontend."""
    backend_over: list[tuple[str, int]] = []
    frontend_over: list[tuple[str, int]] = []

    backend_src = root_dir / "backend" / "src"
    if backend_src.exists():
        for py_file in backend_src.rglob("*.py"):
            if any(part in SKIP_DIRS for part in py_file.parts):
                continue
            lines = count_lines(py_file)
            if lines > backend_limit:
                backend_over.append((py_file.relative_to(root_dir).as_posix(), lines))

    frontend_src = root_dir / "frontend" / "src"
    if frontend_src.exists():
        for fe_file in frontend_src.rglob("*"):
            if not fe_file.is_file() or fe_file.suffix.lower() not in FRONTEND_EXTS:
                continue
            if any(part in SKIP_DIRS for part in fe_file.parts):
                continue
            lines = count_lines(fe_file)
            if lines > frontend_limit:
                frontend_over.append((fe_file.relative_to(root_dir).as_posix(), lines))

    return sorted(backend_over), sorted(frontend_over)


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica limites de linhas do projeto.")
    parser.add_argument("--backend", type=int, default=1000)
    parser.add_argument("--frontend", type=int, default=500)
    args = parser.parse_args()

    backend_over, frontend_over = check_limits(
        ROOT_DIR, backend_limit=args.backend, frontend_limit=args.frontend
    )

    print(f"=== FRONTEND ACIMA DE {args.frontend} LINHAS ===")
    if frontend_over:
        for path, lines in frontend_over:
            print(f"[EXCEDEU] {lines} linhas -> {path}")
    else:
        print("[OK] Nenhum arquivo excedeu.")

    print(f"\n=== BACKEND ACIMA DE {args.backend} LINHAS ===")
    if backend_over:
        for path, lines in backend_over:
            print(f"[EXCEDEU] {lines} linhas -> {path}")
    else:
        print("[OK] Nenhum arquivo excedeu.")

    return 1 if (backend_over or frontend_over) else 0


if __name__ == "__main__":
    sys.exit(main())

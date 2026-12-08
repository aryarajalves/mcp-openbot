"""Validador de sincronia de variáveis de ambiente com .env.example (MCP - Meta Ads)."""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT_DIR = Path(__file__).resolve().parents[1]
ENV_CALL_RE = re.compile(r"""os\.(?:getenv|environ\.get)\(\s*["']([A-Z0-9_]+)["']""")


def extract_env_vars_from_code(src_dir: Path) -> set[str]:
    """Extrai nomes de variáveis de ambiente usadas em `os.getenv` / `os.environ.get`."""
    used: set[str] = set()
    for py_file in src_dir.rglob("*.py"):
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        for match in ENV_CALL_RE.finditer(content):
            used.add(match.group(1))
    return used


def extract_env_vars_from_example(env_file: Path) -> set[str]:
    """Extrai chaves declaradas em um arquivo .env.example."""
    if not env_file.exists():
        return set()
    declared: set[str] = set()
    for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key = stripped.split("=", 1)[0].strip()
        if key:
            declared.add(key)
    return declared


def check_env_sync(root_dir: Path = ROOT_DIR) -> dict[str, list[str]]:
    """Retorna variáveis usadas no backend que faltam em cada `.env.example`."""
    used = extract_env_vars_from_code(root_dir / "backend" / "src")
    targets = {
        "backend/.env.example": root_dir / "backend" / ".env.example",
        "docker/.env.example": root_dir / "docker" / ".env.example",
    }
    missing: dict[str, list[str]] = {}
    for label, path in targets.items():
        declared = extract_env_vars_from_example(path)
        diff = sorted(used - declared)
        if diff:
            missing[label] = diff
    return missing


def main() -> int:
    missing = check_env_sync()
    if missing:
        print("[ERRO] Variáveis usadas no backend ausentes em .env.example:")
        for target, vars_list in missing.items():
            print(f"  - {target}: {', '.join(vars_list)}")
        return 1
    print("[OK] check_env_sync: todas as variáveis de ambiente estão sincronizadas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

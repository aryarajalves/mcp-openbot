"""Scanner de segredos e credenciais para pré-push (MCP - Meta Ads)."""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys

ROOT_DIR = Path(__file__).resolve().parents[1]

SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "dist",
    "__pycache__",
    ".pytest_cache",
    "backups_refactor",
}
SCAN_EXTENSIONS = {".py", ".js", ".jsx", ".ts", ".tsx", ".yml", ".yaml", ".json", ".md", ".sh", ".env"}

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("OpenAI Key", re.compile(r"sk-proj-[A-Za-z0-9_-]{20,}")),
    ("GitHub Token", re.compile(r"ghp_[A-Za-z0-9]{20,}")),
    ("AWS Access Key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("Brevo API Key", re.compile(r"xkeysib-[A-Za-z0-9-]{20,}")),
    ("Private Key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("Slack Webhook", re.compile(r"https://hooks\.slack\.com/services/T[A-Za-z0-9]+/B[A-Za-z0-9]+/[A-Za-z0-9]+")),
)


def mask_secret(value: str) -> str:
    """Mascara um segredo exibindo apenas início e fim."""
    if len(value) <= 8:
        return "****"
    return f"{value[:4]}****{value[-4:]}"


def check_staged_env_files(root_dir: Path = ROOT_DIR) -> list[str]:
    """Verifica se há arquivos .env reais staged no Git."""
    try:
        proc = subprocess.run(
            ["git", "diff", "--cached", "--name-only"],
            cwd=root_dir,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return []
    if proc.returncode != 0:
        return []
    staged: list[str] = []
    for line in proc.stdout.splitlines():
        name = line.strip()
        base = Path(name).name
        if base == ".env" or (base.startswith(".env.") and not base.endswith(".example")):
            staged.append(name)
    return staged


def scan_secrets(root_dir: Path = ROOT_DIR) -> list[tuple[str, int, str, str]]:
    """Varre o repositório em busca de padrões de segredos reais."""
    findings: list[tuple[str, int, str, str]] = []
    for dirpath, dirnames, filenames in os.walk(root_dir):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fname in filenames:
            fpath = Path(dirpath) / fname
            if fname == ".env" or (fname.startswith(".env.") and not fname.endswith(".example")):
                continue
            if fpath.suffix.lower() not in SCAN_EXTENSIONS:
                continue
            rel = fpath.relative_to(root_dir).as_posix()
            try:
                content = fpath.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for idx, line in enumerate(content.splitlines(), start=1):
                for label, pattern in SECRET_PATTERNS:
                    match = pattern.search(line)
                    if match:
                        findings.append((rel, idx, label, mask_secret(match.group(0))))
    return findings


def main() -> int:
    staged_envs = check_staged_env_files()
    findings = scan_secrets()

    if staged_envs:
        print("[ERRO] Arquivos .env reais staged no Git:")
        for item in staged_envs:
            print(f"  - {item}")

    if findings:
        print("[ERRO] Possíveis segredos encontrados no código:")
        for rel, line_no, label, masked in findings:
            print(f"  - {rel}:{line_no} [{label}] -> {masked}")

    if staged_envs or findings:
        return 1

    print("[OK] check_secrets: nenhum segredo real ou .env staged encontrado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

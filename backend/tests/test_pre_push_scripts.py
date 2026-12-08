"""Testes unitários para os scripts de validação pré-push em `scripts/`."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT_DIR / "scripts"


def _load_script(name: str):
    path = SCRIPTS_DIR / name
    spec = importlib.util.spec_from_file_location(name.removesuffix(".py"), path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_check_secrets_masks_and_detects_patterns(tmp_path: Path) -> None:
    mod = _load_script("check_secrets.py")
    assert mod.mask_secret("sk-proj-1234567890abcdef") == "sk-p****cdef"
    assert mod.mask_secret("short") == "****"

    fake_token = "ghp_" + ("a1b2c3d4" * 3)
    sample = tmp_path / "sample.py"
    sample.write_text(f'TOKEN = "{fake_token}"\n', encoding="utf-8")
    findings = mod.scan_secrets(tmp_path)
    assert len(findings) == 1
    assert findings[0][2] == "GitHub Token"


def test_check_env_sync_and_db_schema_and_endpoints_pass_on_repo() -> None:
    env_mod = _load_script("check_env_sync.py")
    assert env_mod.check_env_sync(ROOT_DIR) == {}

    db_mod = _load_script("check_db_schema.py")
    assert db_mod.check_db_schema(ROOT_DIR) == []

    ep_mod = _load_script("audit_endpoints.py")
    assert ep_mod.audit_endpoints(ROOT_DIR) == []

    lim_mod = _load_script("check_limits.py")
    backend_over, frontend_over = lim_mod.check_limits(ROOT_DIR)
    assert backend_over == []
    assert frontend_over == []


def test_release_decimal_bump_rules() -> None:
    rel_mod = _load_script("release.py")
    assert rel_mod.bump_decimal_version("0.1.0") == "0.1.1"
    assert rel_mod.bump_decimal_version("0.1.9") == "0.2.0"
    assert rel_mod.bump_decimal_version("1.9.9") == "2.0.0"

"""Configurações de banco de dados, autenticação admin e arquivos estáticos."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class DatabaseConfig:
    """Configuração de conexão direta e pool do PostgreSQL."""

    database_url: str | None
    min_size: int = 2
    max_idle_seconds: float = 300.0
    max_size: int = 10

    def __post_init__(self) -> None:
        if self.min_size < 1:
            raise ValueError("DB_POOL_MIN_SIZE deve ser >= 1.")
        if self.max_size < self.min_size:
            raise ValueError("DB_POOL_MAX_SIZE deve ser >= DB_POOL_MIN_SIZE.")
        if self.max_idle_seconds <= 0:
            raise ValueError("DB_POOL_MAX_IDLE_SECONDS deve ser > 0.")


@dataclass(frozen=True)
class AdminAuthConfig:
    """Configuração de Super Admin, JWT, criptografia e rate limit do login."""

    super_admin_email: str | None
    super_admin_password: str | None
    jwt_secret: str
    encryption_key: str
    login_rate_limit_max_attempts: int = 5
    login_rate_limit_window_seconds: int = 900

    def __post_init__(self) -> None:
        if self.login_rate_limit_max_attempts < 1:
            raise ValueError("LOGIN_RATE_LIMIT_MAX_ATTEMPTS deve ser >= 1.")
        if self.login_rate_limit_window_seconds < 1:
            raise ValueError("LOGIN_RATE_LIMIT_WINDOW_SECONDS deve ser >= 1.")


@dataclass(frozen=True)
class RateLimitConfig:
    """Configuração de rate limit para endpoints MCP (/mcp, /mcp-instagram) e API admin (/api/*)."""

    mcp_max_requests: int = 120
    mcp_window_seconds: int = 60
    mcp_auth_max_failures: int = 10
    mcp_auth_window_seconds: int = 900
    api_max_requests: int = 60
    api_window_seconds: int = 60

    def __post_init__(self) -> None:
        if self.mcp_max_requests < 1:
            raise ValueError("MCP_RATE_LIMIT_MAX_REQUESTS deve ser >= 1.")
        if self.mcp_window_seconds < 1:
            raise ValueError("MCP_RATE_LIMIT_WINDOW_SECONDS deve ser >= 1.")
        if self.mcp_auth_max_failures < 1:
            raise ValueError("MCP_AUTH_RATE_LIMIT_MAX_FAILURES deve ser >= 1.")
        if self.mcp_auth_window_seconds < 1:
            raise ValueError("MCP_AUTH_RATE_LIMIT_WINDOW_SECONDS deve ser >= 1.")
        if self.api_max_requests < 1:
            raise ValueError("API_RATE_LIMIT_MAX_REQUESTS deve ser >= 1.")
        if self.api_window_seconds < 1:
            raise ValueError("API_RATE_LIMIT_WINDOW_SECONDS deve ser >= 1.")


def load_dotenv_if_present(path: Path | None = None) -> None:
    """Carrega variáveis de um arquivo .env sem sobrescrever variáveis já definidas."""
    candidates = (
        [path]
        if path is not None
        else [
            Path.cwd() / ".env",
            Path(__file__).resolve().parents[2] / ".env",
        ]
    )
    for env_path in candidates:
        if not env_path.is_file():
            continue
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            if key:
                os.environ.setdefault(key, value)
        break


def load_database_config() -> DatabaseConfig:
    """Lê a configuração do pool PostgreSQL a partir das variáveis de ambiente."""
    raw_url = (os.environ.get("DATABASE_URL") or "").strip()
    database_url = raw_url or None
    min_size = int(os.environ.get("DB_POOL_MIN_SIZE", "2"))
    max_idle_seconds = float(os.environ.get("DB_POOL_MAX_IDLE_SECONDS", "300"))
    max_size = int(os.environ.get("DB_POOL_MAX_SIZE", "10"))
    return DatabaseConfig(
        database_url=database_url,
        min_size=min_size,
        max_idle_seconds=max_idle_seconds,
        max_size=max_size,
    )


def load_admin_auth_config() -> AdminAuthConfig:
    """Lê credenciais iniciais do Super Admin, rate limit e segredos JWT/criptografia."""
    email = (os.environ.get("SUPER_ADMIN_EMAIL") or "").strip().lower() or None
    password = os.environ.get("SUPER_ADMIN_PASSWORD") or None
    jwt_secret = (os.environ.get("JWT_SECRET") or "").strip() or "dev-insecure-jwt-secret-change-me"
    encryption_key = (
        (os.environ.get("MCP_ENCRYPTION_KEY") or "").strip()
        or jwt_secret
    )
    max_attempts = int(os.environ.get("LOGIN_RATE_LIMIT_MAX_ATTEMPTS", "5"))
    window_seconds = int(os.environ.get("LOGIN_RATE_LIMIT_WINDOW_SECONDS", "900"))
    return AdminAuthConfig(
        super_admin_email=email,
        super_admin_password=password,
        jwt_secret=jwt_secret,
        encryption_key=encryption_key,
        login_rate_limit_max_attempts=max_attempts,
        login_rate_limit_window_seconds=window_seconds,
    )


def load_rate_limit_config() -> RateLimitConfig:
    """Lê os limites de requisições dos endpoints MCP e da API admin."""
    return RateLimitConfig(
        mcp_max_requests=int(os.environ.get("MCP_RATE_LIMIT_MAX_REQUESTS", "120")),
        mcp_window_seconds=int(os.environ.get("MCP_RATE_LIMIT_WINDOW_SECONDS", "60")),
        mcp_auth_max_failures=int(
            os.environ.get("MCP_AUTH_RATE_LIMIT_MAX_FAILURES", "10")
        ),
        mcp_auth_window_seconds=int(
            os.environ.get("MCP_AUTH_RATE_LIMIT_WINDOW_SECONDS", "900")
        ),
        api_max_requests=int(os.environ.get("API_RATE_LIMIT_MAX_REQUESTS", "60")),
        api_window_seconds=int(os.environ.get("API_RATE_LIMIT_WINDOW_SECONDS", "60")),
    )


def load_static_dir() -> Path | None:
    """Localiza o diretório de build estático do frontend React, se existir."""
    env_dir = (os.environ.get("MCP_STATIC_DIR") or "").strip()
    candidates = [
        *( [Path(env_dir)] if env_dir else [] ),
        Path("/app/static"),
        Path(__file__).resolve().parents[3] / "frontend" / "dist",
    ]
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None

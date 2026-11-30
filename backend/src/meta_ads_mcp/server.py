"""Servidor MCP para Meta Ads (API real via PostgreSQL ou mock) e painel React."""

from __future__ import annotations

import argparse
from collections.abc import AsyncIterator, Awaitable, Callable, MutableMapping
from contextlib import asynccontextmanager
import hmac
import os
from pathlib import Path
from typing import Any, Sequence

from mcp.server.mcpserver import MCPServer
from starlette.requests import Request
from starlette.responses import JSONResponse
import uvicorn

from meta_ads_mcp import service
from meta_ads_mcp.admin_api import create_admin_routes, create_spa_routes
from meta_ads_mcp.config import (
    AdminAuthConfig,
    RateLimitConfig,
    load_admin_auth_config,
    load_database_config,
    load_dotenv_if_present,
    load_rate_limit_config,
    load_static_dir,
)
from meta_ads_mcp.db import AdminRepository, PostgresDatabase
from meta_ads_mcp.instagram_client import InstagramClient
from meta_ads_mcp.instagram_mcp_tools import register_instagram_tools
from meta_ads_mcp.mcp_tools import register_meta_ads_tools
from meta_ads_mcp.meta_client import MetaAdsClient
from meta_ads_mcp.meta_write_client import MetaAdsWriteClient
from meta_ads_mcp.security import (
    LoginRateLimiter,
    SlidingWindowRateLimiter,
    TokenCipher,
    extract_client_ip_from_scope,
)

VALID_TRANSPORTS = ("stdio", "streamable-http", "sse")
ASGIApp = Callable[
    [
        MutableMapping[str, Any],
        Callable[[], Awaitable[MutableMapping[str, Any]]],
        Callable[[MutableMapping[str, Any]], Awaitable[None]],
    ],
    Awaitable[None],
]


class BearerTokenMiddleware:
    """Middleware ASGI que exige autenticação Bearer e protege contra força bruta nos endpoints MCP."""

    def __init__(
        self,
        app: ASGIApp,
        token: str,
        exempt_paths: Sequence[str] = ("/health",),
        protected_prefixes: Sequence[str] = (
            "/mcp",
            "/mcp-instagram",
            "/sse",
            "/messages",
        ),
        auth_failure_limiter: LoginRateLimiter | None = None,
    ) -> None:
        self.app = app
        self.token = token
        self.exempt_paths = set(exempt_paths)
        self.protected_prefixes = tuple(protected_prefixes)
        self.auth_failure_limiter = auth_failure_limiter

    def _requires_auth(self, path: str) -> bool:
        if path in self.exempt_paths:
            return False
        return any(
            path == prefix or path.startswith(f"{prefix}/")
            for prefix in self.protected_prefixes
        )

    async def __call__(
        self,
        scope: MutableMapping[str, Any],
        receive: Callable[[], Awaitable[MutableMapping[str, Any]]],
        send: Callable[[MutableMapping[str, Any]], Awaitable[None]],
    ) -> None:
        if scope.get("type") != "http" or not self._requires_auth(
            str(scope.get("path") or "")
        ):
            await self.app(scope, receive, send)
            return

        client_ip = extract_client_ip_from_scope(scope)
        if self.auth_failure_limiter is not None:
            retry_after = self.auth_failure_limiter.check(client_ip)
            if retry_after is not None:
                service.logger.warning(
                    "[MCP AUTH] Bloqueado por rate limit para ip=%s retry_after=%ds",
                    client_ip,
                    retry_after,
                )
                blocked_resp = JSONResponse(
                    {
                        "error": (
                            "Muitas tentativas inválidas de autenticação MCP. "
                            f"Tente novamente em {retry_after}s."
                        )
                    },
                    status_code=429,
                    headers={"Retry-After": str(retry_after)},
                )
                await blocked_resp(scope, receive, send)
                return

        auth_header = ""
        for name, value in scope.get("headers", ()):
            if name.lower() == b"authorization":
                auth_header = value.decode("latin-1")
                break

        scheme, _, provided_token = auth_header.strip().partition(" ")
        provided_token = provided_token.strip()
        if (
            scheme.lower() == "bearer"
            and provided_token
            and hmac.compare_digest(provided_token, self.token)
        ):
            if self.auth_failure_limiter is not None:
                self.auth_failure_limiter.reset(client_ip)
            await self.app(scope, receive, send)
            return

        if self.auth_failure_limiter is not None:
            self.auth_failure_limiter.record_failure(client_ip)

        response = JSONResponse(
            {"error": "Unauthorized"},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
        await response(scope, receive, send)


class RateLimitMiddleware:
    """Middleware ASGI de rate limit por IP para endpoints MCP e rotas /api/*."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        mcp_limiter: SlidingWindowRateLimiter,
        api_limiter: SlidingWindowRateLimiter,
        mcp_prefixes: Sequence[str] = (
            "/mcp",
            "/mcp-instagram",
            "/sse",
            "/messages",
        ),
    ) -> None:
        self.app = app
        self.mcp_limiter = mcp_limiter
        self.api_limiter = api_limiter
        self.mcp_prefixes = tuple(mcp_prefixes)

    def _is_mcp_path(self, path: str) -> bool:
        return any(
            path == prefix or path.startswith(f"{prefix}/")
            for prefix in self.mcp_prefixes
        )

    async def __call__(
        self,
        scope: MutableMapping[str, Any],
        receive: Callable[[], Awaitable[MutableMapping[str, Any]]],
        send: Callable[[MutableMapping[str, Any]], Awaitable[None]],
    ) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path") or "")
        client_ip = extract_client_ip_from_scope(scope)

        if self._is_mcp_path(path):
            retry_after = self.mcp_limiter.hit(client_ip)
            if retry_after is not None:
                service.logger.warning(
                    "[RATE LIMIT] MCP bloqueado para ip=%s path=%s retry_after=%ds",
                    client_ip,
                    path,
                    retry_after,
                )
                resp = JSONResponse(
                    {
                        "error": f"Limite de requisições MCP excedido. Tente novamente em {retry_after}s."
                    },
                    status_code=429,
                    headers={"Retry-After": str(retry_after)},
                )
                await resp(scope, receive, send)
                return
        elif path.startswith("/api/") and path != "/api/auth/login":
            retry_after = self.api_limiter.hit(client_ip)
            if retry_after is not None:
                service.logger.warning(
                    "[RATE LIMIT] API bloqueada para ip=%s path=%s retry_after=%ds",
                    client_ip,
                    path,
                    retry_after,
                )
                resp = JSONResponse(
                    {
                        "error": f"Limite de requisições da API excedido. Tente novamente em {retry_after}s."
                    },
                    status_code=429,
                    headers={"Retry-After": str(retry_after)},
                )
                await resp(scope, receive, send)
                return

        await self.app(scope, receive, send)


def create_server(
    repo_getter: Callable[[], AdminRepository | None] | None = None,
    meta_client: MetaAdsClient | None = None,
    write_client: MetaAdsWriteClient | None = None,
) -> MCPServer:
    """Cria e configura o servidor MCP com as 19 tools de Meta Ads."""
    repo_holder: list[Callable[[], AdminRepository | None]] = [
        repo_getter or (lambda: None)
    ]

    server = MCPServer(
        name="meta-ads-mcp",
        version="0.1.0",
        instructions=(
            "Servidor MCP para consultar contas de anúncio, páginas, campanhas, "
            "conjuntos, anúncios, métricas detalhadas (CPC, CPA, CPL, ROAS) e "
            "criar/gerenciar anúncios no Meta Ads. Criações usam status PAUSED "
            "por padrão; sempre confirme com o usuário antes de ativar anúncios "
            "ou alterar orçamentos."
        ),
    )

    def _set_repo_getter(getter: Callable[[], AdminRepository | None]) -> None:
        repo_holder[0] = getter

    setattr(server, "_set_repo_getter", _set_repo_getter)

    @server.custom_route("/health", methods=["GET"])
    async def health_check(_request: Request) -> JSONResponse:
        """Retorna o status de saúde do servidor MCP."""
        return JSONResponse(
            {"status": "ok", "server": "meta-ads-mcp", "version": "0.1.0"}
        )

    register_meta_ads_tools(
        server,
        repo_holder,
        meta_client=meta_client,
        write_client=write_client,
    )
    return server


def create_instagram_server(
    repo_getter: Callable[[], AdminRepository | None] | None = None,
    instagram_client: InstagramClient | None = None,
) -> MCPServer:
    """Cria e configura o servidor MCP separado para Instagram com 16 tools."""
    repo_holder: list[Callable[[], AdminRepository | None]] = [
        repo_getter or (lambda: None)
    ]

    server = MCPServer(
        name="instagram-mcp",
        version="0.1.0",
        instructions=(
            "Servidor MCP dedicado ao Instagram (Graph API): listar contas, perfil, "
            "mídias, Stories, ranquear Top N posts/Reels, buscar comentários por termo, "
            "publicar imagem/Reel/carrossel/Story, consultar insights e moderar comentários."
        ),
    )

    def _set_repo_getter(getter: Callable[[], AdminRepository | None]) -> None:
        repo_holder[0] = getter

    setattr(server, "_set_repo_getter", _set_repo_getter)
    register_instagram_tools(
        server,
        repo_holder,
        instagram_client=instagram_client,
    )
    return server


def build_http_app(
    server: MCPServer,
    *,
    transport: str,
    host: str = "127.0.0.1",
    api_token: str | None = None,
    admin_repo: AdminRepository | None = None,
    auth_config: AdminAuthConfig | None = None,
    static_dir: Path | None = None,
    enable_postgres_from_env: bool = False,
    instagram_server: MCPServer | None = None,
    rate_limit_config: RateLimitConfig | None = None,
) -> Any:
    """Constrói a aplicação ASGI com MCP Meta Ads (/mcp), MCP Instagram (/mcp-instagram), API admin e PostgreSQL."""
    if transport == "streamable-http":
        starlette_app = server.streamable_http_app(host=host)
    elif transport == "sse":
        starlette_app = server.sse_app(host=host)
    else:
        raise ValueError(f"Transporte HTTP inválido: {transport}")

    resolved_auth = auth_config or load_admin_auth_config()
    owned_db: PostgresDatabase | None = None
    active_repo: AdminRepository | None = admin_repo

    if active_repo is None and enable_postgres_from_env:
        db_config = load_database_config()
        if db_config.database_url:
            owned_db = PostgresDatabase(
                config=db_config,
                cipher=TokenCipher(resolved_auth.encryption_key),
            )
            active_repo = owned_db

    set_repo_getter = getattr(server, "_set_repo_getter", None)
    if active_repo is not None and callable(set_repo_getter):
        set_repo_getter(lambda: active_repo)

    resolved_ig_server = instagram_server or create_instagram_server()
    ig_set_repo_getter = getattr(resolved_ig_server, "_set_repo_getter", None)
    if active_repo is not None and callable(ig_set_repo_getter):
        ig_set_repo_getter(lambda: active_repo)

    ig_lifespan: Any = None
    if transport == "streamable-http":
        ig_starlette_app = resolved_ig_server.streamable_http_app(
            streamable_http_path="/mcp-instagram", host=host
        )
        starlette_app.router.routes.extend(ig_starlette_app.router.routes)
        ig_lifespan = ig_starlette_app.router.lifespan_context

    starlette_app.router.routes.extend(
        create_admin_routes(lambda: active_repo, resolved_auth)
    )
    resolved_static = static_dir if static_dir is not None else load_static_dir()
    starlette_app.router.routes.extend(create_spa_routes(resolved_static))

    original_lifespan = starlette_app.router.lifespan_context

    @asynccontextmanager
    async def combined_lifespan(app_instance: Any) -> AsyncIterator[Any]:
        if owned_db is not None:
            owned_db.open()
            owned_db.init_schema()
            created = owned_db.ensure_super_admin(
                resolved_auth.super_admin_email,
                resolved_auth.super_admin_password,
            )
            service.logger.info(
                "PostgreSQL conectado (pool min=%d, max=%d, idle=%ss, super_admin_criado=%s)",
                owned_db.config.min_size,
                owned_db.config.max_size,
                owned_db.config.max_idle_seconds,
                created,
            )
        try:
            async with original_lifespan(app_instance) as state:
                if ig_lifespan is not None:
                    async with ig_lifespan(app_instance):
                        yield state
                else:
                    yield state
        finally:
            if owned_db is not None:
                owned_db.close()

    starlette_app.router.lifespan_context = combined_lifespan

    resolved_limits = rate_limit_config or load_rate_limit_config()
    app: Any = RateLimitMiddleware(
        starlette_app,
        mcp_limiter=SlidingWindowRateLimiter(
            max_requests=resolved_limits.mcp_max_requests,
            window_seconds=resolved_limits.mcp_window_seconds,
        ),
        api_limiter=SlidingWindowRateLimiter(
            max_requests=resolved_limits.api_max_requests,
            window_seconds=resolved_limits.api_window_seconds,
        ),
    )
    token = (api_token or "").strip()
    if token:
        app = BearerTokenMiddleware(
            app,
            token=token,
            auth_failure_limiter=LoginRateLimiter(
                max_attempts=resolved_limits.mcp_auth_max_failures,
                window_seconds=resolved_limits.mcp_auth_window_seconds,
            ),
        )

    return app


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Faz o parsing dos argumentos de linha de comando do servidor MCP."""
    parser = argparse.ArgumentParser(
        prog="meta-ads-mcp",
        description="Servidor MCP para Meta Ads.",
    )
    parser.add_argument(
        "--transport",
        choices=VALID_TRANSPORTS,
        default=os.environ.get("MCP_TRANSPORT", "stdio"),
        help="Modo de transporte MCP (padrão: stdio ou MCP_TRANSPORT).",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("MCP_HOST", "127.0.0.1"),
        help="Host para modos HTTP/SSE (padrão: 127.0.0.1 ou MCP_HOST).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("MCP_PORT", "8000")),
        help="Porta para modos HTTP/SSE (padrão: 8000 ou MCP_PORT).",
    )
    parser.add_argument(
        "--api-token",
        default=os.environ.get("MCP_API_TOKEN") or None,
        help="Token Bearer opcional para proteger endpoints MCP (ou MCP_API_TOKEN).",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    """Ponto de entrada CLI do servidor MCP."""
    load_dotenv_if_present()
    service.configure_logging()
    args = parse_args(argv)
    server = create_server()

    if args.transport == "stdio":
        service.logger.info("Iniciando servidor Meta Ads MCP em modo stdio")
        server.run(transport="stdio")
        return

    app = build_http_app(
        server,
        transport=args.transport,
        host=args.host,
        api_token=args.api_token,
        enable_postgres_from_env=True,
    )
    auth_enabled = bool((args.api_token or "").strip())
    service.logger.info(
        "Iniciando servidor Meta Ads MCP em modo %s (%s:%d, auth_bearer=%s)",
        args.transport,
        args.host,
        args.port,
        "ativada" if auth_enabled else "desativada",
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()

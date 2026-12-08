"""Testes unitários para o servidor MCP de Meta Ads."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from meta_ads_mcp.config import RateLimitConfig, load_rate_limit_config
from meta_ads_mcp.security import LoginRateLimiter, SlidingWindowRateLimiter
from meta_ads_mcp.server import (
    BearerTokenMiddleware,
    RateLimitMiddleware,
    build_http_app,
    create_server,
    parse_args,
)


def _extract_tool_payload(result: Any) -> dict[str, Any]:
    """Extrai o payload JSON retornado por MCPServer.call_tool."""
    assert not result.is_error
    if result.structured_content is not None:
        return result.structured_content
    assert result.content
    return json.loads(result.content[0].text)


async def _call_asgi_http(
    app: Any,
    method: str,
    path: str,
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """Executa uma requisição HTTP diretamente contra uma app ASGI sem depender de httpx."""
    status_code = 0
    response_headers: dict[str, str] = {}
    body_chunks: list[bytes] = []

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": headers or [],
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8000),
    }

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status_code, response_headers
        if message["type"] == "http.response.start":
            status_code = message["status"]
            response_headers = {
                key.decode("latin-1").lower(): value.decode("latin-1")
                for key, value in message.get("headers", [])
            }
        elif message["type"] == "http.response.body":
            body_chunks.append(message.get("body", b""))

    await app(scope, receive, send)
    return status_code, response_headers, b"".join(body_chunks)


def test_parse_args_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for env_var in ("MCP_TRANSPORT", "MCP_HOST", "MCP_PORT", "MCP_API_TOKEN"):
        monkeypatch.delenv(env_var, raising=False)

    args = parse_args([])

    assert args.transport == "stdio"
    assert args.host == "127.0.0.1"
    assert args.port == 8000
    assert args.api_token is None


def test_parse_args_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_TRANSPORT", "streamable-http")
    monkeypatch.setenv("MCP_HOST", "0.0.0.0")
    monkeypatch.setenv("MCP_PORT", "8123")
    monkeypatch.setenv("MCP_API_TOKEN", "env-secret")

    args = parse_args([])

    assert args.transport == "streamable-http"
    assert args.host == "0.0.0.0"
    assert args.port == 8123
    assert args.api_token == "env-secret"

    override_args = parse_args(["--port", "9001", "--api-token", "cli-secret"])
    assert override_args.port == 9001
    assert override_args.api_token == "cli-secret"


def test_parse_args_custom_http_options(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_API_TOKEN", raising=False)
    args = parse_args(
        ["--transport", "streamable-http", "--host", "0.0.0.0", "--port", "9000"]
    )

    assert args.transport == "streamable-http"
    assert args.host == "0.0.0.0"
    assert args.port == 9000
    assert args.api_token is None


def test_create_server_registers_expected_tools() -> None:
    server = create_server()
    tools = anyio.run(server.list_tools)

    assert {tool.name for tool in tools} == {
        "list_ad_accounts",
        "list_pages",
        "list_ad_videos",
        "list_businesses",
        "list_ab_tests",
        "search_ad_library",
        "list_campaigns",
        "list_adsets",
        "list_ads",
        "get_campaign_insights",
        "get_insights",
        "update_status",
        "update_budget",
        "create_campaign",
        "create_adset",
        "upload_ad_image",
        "upload_ad_video",
        "create_ad_creative",
        "create_ad",
        "create_ab_test",
    }


def test_call_tool_list_ad_accounts() -> None:
    server = create_server()
    result = anyio.run(server.call_tool, "list_ad_accounts", {})
    payload = _extract_tool_payload(result)

    assert payload["total"] == 2
    assert [acc["id"] for acc in payload["accounts"]] == ["act_1001", "act_1002"]


def test_call_tool_list_campaigns() -> None:
    server = create_server()
    result = anyio.run(
        server.call_tool,
        "list_campaigns",
        {"account_id": "act_1001", "status": "ACTIVE"},
    )
    payload = _extract_tool_payload(result)

    assert payload["account_id"] == "act_1001"
    assert payload["total"] == 2
    assert [camp["id"] for camp in payload["campaigns"]] == [
        "camp_2001",
        "camp_2002",
    ]


def test_call_tool_get_campaign_insights() -> None:
    server = create_server()
    result = anyio.run(
        server.call_tool,
        "get_campaign_insights",
        {"campaign_id": "camp_2004", "date_preset": "today"},
    )
    payload = _extract_tool_payload(result)

    assert payload["campaign_id"] == "camp_2004"
    assert payload["date_preset"] == "today"
    assert payload["metrics"]["conversions"] == 24


def test_call_tool_invalid_input_raises_tool_error() -> None:
    server = create_server()
    with pytest.raises(ToolError, match="Conta de anúncio inválida"):
        anyio.run(
            server.call_tool,
            "list_campaigns",
            {"account_id": "act_inexistente"},
        )


def test_call_tool_pagination_and_max_limit_validation() -> None:
    server = create_server()
    page1 = _extract_tool_payload(
        anyio.run(
            server.call_tool,
            "list_campaigns",
            {"account_id": "act_1001", "limit": 2},
        )
    )
    assert [c["id"] for c in page1["campaigns"]] == ["camp_2001", "camp_2002"]
    assert page1["has_more"] is True
    assert page1["next_cursor"] == "2"

    page2 = _extract_tool_payload(
        anyio.run(
            server.call_tool,
            "list_campaigns",
            {"account_id": "act_1001", "limit": 2, "cursor": page1["next_cursor"]},
        )
    )
    assert [c["id"] for c in page2["campaigns"]] == ["camp_2003"]
    assert page2["has_more"] is False
    assert page2["next_cursor"] is None

    with pytest.raises(ToolError, match="limit"):
        anyio.run(
            server.call_tool,
            "list_campaigns",
            {"account_id": "act_1001", "limit": 101},
        )

    videos_res = _extract_tool_payload(
        anyio.run(
            server.call_tool,
            "list_ad_videos",
            {"account_id": "act_1001", "limit": 10},
        )
    )
    assert videos_res["videos"] == []
    assert videos_res["has_more"] is False

    with pytest.raises(ToolError, match="limit"):
        anyio.run(
            server.call_tool,
            "list_ad_videos",
            {"account_id": "act_1001", "limit": 101},
        )

    with pytest.raises(ToolError, match="Ações de escrita exigem"):
        anyio.run(
            server.call_tool,
            "upload_ad_video",
            {"account_id": "act_1001", "video_url": "https://cdn.site.com/v.mp4"},
        )

    biz_res = _extract_tool_payload(
        anyio.run(server.call_tool, "list_businesses", {"limit": 10})
    )
    assert biz_res["businesses"] == []
    assert biz_res["has_more"] is False

    ab_res = _extract_tool_payload(
        anyio.run(
            server.call_tool,
            "list_ab_tests",
            {"business_id": "biz_1", "limit": 10},
        )
    )
    assert ab_res["studies"] == []
    assert ab_res["has_more"] is False

    with pytest.raises(ToolError, match="limit"):
        anyio.run(
            server.call_tool,
            "list_ab_tests",
            {"business_id": "biz_1", "limit": 101},
        )

    with pytest.raises(ToolError, match="Ações de escrita exigem"):
        anyio.run(
            server.call_tool,
            "create_ab_test",
            {
                "business_id": "biz_1",
                "name": "Teste A/B",
                "start_time": "2026-12-01T00:00:00Z",
                "end_time": "2026-12-08T00:00:00Z",
                "cells": [
                    {"name": "A", "treatment_percentage": 50, "campaigns": ["1"]},
                    {"name": "B", "treatment_percentage": 50, "campaigns": ["2"]},
                ],
            },
        )


def test_health_endpoint_without_auth() -> None:
    server = create_server()
    app = build_http_app(server, transport="streamable-http", host="0.0.0.0")

    status, _, body = anyio.run(_call_asgi_http, app, "GET", "/health")

    assert status == 200
    assert json.loads(body) == {
        "status": "ok",
        "server": "meta-ads-mcp",
        "version": "0.1.0",
    }


def test_health_endpoint_exempt_from_bearer_auth() -> None:
    server = create_server()
    app = build_http_app(
        server,
        transport="streamable-http",
        host="0.0.0.0",
        api_token="secret-123",
    )

    status, _, body = anyio.run(_call_asgi_http, app, "GET", "/health")

    assert status == 200
    assert json.loads(body)["status"] == "ok"


@pytest.mark.parametrize(
    "headers",
    [
        [],
        [(b"authorization", b"Basic secret-123")],
        [(b"authorization", b"Bearer")],
        [(b"authorization", b"Bearer wrong-token")],
    ],
)
def test_bearer_auth_rejects_missing_and_invalid_token(
    headers: list[tuple[bytes, bytes]],
) -> None:
    server = create_server()
    app = build_http_app(
        server,
        transport="streamable-http",
        host="0.0.0.0",
        api_token="secret-123",
    )

    status, resp_headers, body = anyio.run(
        _call_asgi_http, app, "POST", "/mcp", headers
    )

    assert status == 401
    assert resp_headers.get("www-authenticate") == "Bearer"
    assert json.loads(body) == {"error": "Unauthorized"}


@pytest.mark.parametrize(
    "auth_value",
    [b"Bearer secret-123", b"bearer secret-123"],
)
def test_bearer_auth_allows_valid_token_and_passes_lifespan(
    auth_value: bytes,
) -> None:
    calls: list[str] = []

    async def dummy_app(scope: Any, _receive: Any, send: Any) -> None:
        calls.append(scope["type"])
        if scope["type"] == "http":
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"content-type", b"application/json")],
                }
            )
            await send({"type": "http.response.body", "body": b'{"ok":true}'})

    middleware = BearerTokenMiddleware(dummy_app, token="secret-123")

    status, _, body = anyio.run(
        _call_asgi_http,
        middleware,
        "POST",
        "/mcp",
        [(b"authorization", auth_value)],
    )
    assert status == 200
    assert body == b'{"ok":true}'

    async def dummy_receive() -> dict[str, Any]:
        return {"type": "lifespan.startup"}

    async def dummy_send(_msg: dict[str, Any]) -> None:
        return None

    anyio.run(middleware, {"type": "lifespan"}, dummy_receive, dummy_send)
    assert calls == ["http", "lifespan"]


def test_build_http_app_invalid_transport_raises() -> None:
    server = create_server()
    with pytest.raises(ValueError, match="Transporte HTTP inválido"):
        build_http_app(server, transport="stdio")


def test_docker_prod_stack_matches_server_configuration() -> None:
    docker_dir = Path(__file__).resolve().parents[2] / "docker"
    prod_content = (docker_dir / "docker-compose.prod.yml").read_text(encoding="utf-8")
    dockerfile_content = (docker_dir / "Dockerfile").read_text(encoding="utf-8")

    for expected in (
        'version: "3.7"',
        "TZ=America/Sao_Paulo",
        "MCP_TRANSPORT=streamable-http",
        "MCP_HOST=0.0.0.0",
        "MCP_PORT=8000",
        "MCP_API_TOKEN=",
        "DATABASE_URL=",
        "DB_POOL_MIN_SIZE=",
        "DB_POOL_MAX_IDLE_SECONDS=",
        "DB_POOL_MAX_SIZE=",
        "SUPER_ADMIN_EMAIL=",
        "SUPER_ADMIN_PASSWORD=",
        "JWT_SECRET=",
        "MCP_ENCRYPTION_KEY=",
        "LOGIN_RATE_LIMIT_MAX_ATTEMPTS=",
        "LOGIN_RATE_LIMIT_WINDOW_SECONDS=",
        "network_swarm_public",
        "replicas: 1",
        "traefik.enable=1",
        "traefik.http.services.meta_ads_mcp.loadbalancer.server.port=8000",
    ):
        assert expected in prod_content

    for unused in ("META_ACCESS_TOKEN=", "META_ALLOWED_ACCOUNT_IDS=", "META_API_VERSION="):
        assert unused not in prod_content

    assert "TZ=America/Sao_Paulo" in dockerfile_content


def test_call_tool_logs_audit_entry_in_brasilia_time(
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = create_server()
    anyio.run(
        server.call_tool,
        "list_campaigns",
        {"account_id": "act_1001", "status": "ACTIVE"},
    )

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "BRT]" in captured.err
    assert "[MCP TOOL]" in captured.err
    assert "tool=list_campaigns" in captured.err
    assert "status=OK" in captured.err
    assert "duration_ms=" in captured.err


def test_call_tool_error_logs_audit_entry(
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = create_server()
    with pytest.raises(ToolError, match="Conta de anúncio inválida"):
        anyio.run(
            server.call_tool,
            "list_campaigns",
            {"account_id": "act_inexistente"},
        )

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "[MCP TOOL]" in captured.err
    assert "tool=list_campaigns" in captured.err
    assert "status=ERROR" in captured.err
    assert "Conta de anúncio inválida" in captured.err


def test_env_example_files_list_all_variables() -> None:
    root_dir = Path(__file__).resolve().parents[2]
    expected_vars = (
        "TZ=",
        "MCP_TRANSPORT=",
        "MCP_HOST=",
        "MCP_PORT=",
        "MCP_API_TOKEN=",
        "DATABASE_URL=",
        "DB_POOL_MIN_SIZE=",
        "DB_POOL_MAX_IDLE_SECONDS=",
        "DB_POOL_MAX_SIZE=",
        "SUPER_ADMIN_EMAIL=",
        "SUPER_ADMIN_PASSWORD=",
        "JWT_SECRET=",
        "MCP_ENCRYPTION_KEY=",
        "LOGIN_RATE_LIMIT_MAX_ATTEMPTS=",
        "LOGIN_RATE_LIMIT_WINDOW_SECONDS=",
        "MCP_RATE_LIMIT_MAX_REQUESTS=",
        "MCP_RATE_LIMIT_WINDOW_SECONDS=",
        "MCP_AUTH_RATE_LIMIT_MAX_FAILURES=",
        "MCP_AUTH_RATE_LIMIT_WINDOW_SECONDS=",
        "API_RATE_LIMIT_MAX_REQUESTS=",
        "API_RATE_LIMIT_WINDOW_SECONDS=",
    )
    unused_vars = (
        "META_ACCESS_TOKEN=",
        "META_ALLOWED_ACCOUNT_IDS=",
        "META_API_VERSION=",
    )

    for rel_path in ("backend/.env.example", "docker/.env.example"):
        content = (root_dir / rel_path).read_text(encoding="utf-8")
        for var in expected_vars:
            assert var in content, f"{var} ausente em {rel_path}"
        for unused in unused_vars:
            assert unused not in content, f"{unused} não deveria estar em {rel_path}"


def test_docker_local_compose_separates_postgres_backend_and_frontend() -> None:
    local_compose = (
        Path(__file__).resolve().parents[2] / "docker" / "docker-compose.local.yml"
    )
    content = local_compose.read_text(encoding="utf-8")

    for expected in (
        "postgres:",
        "backend:",
        "frontend:",
        "DATABASE_URL:",
        "VITE_API_PROXY_TARGET:",
    ):
        assert expected in content


def test_rate_limit_config_loading_and_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MCP_RATE_LIMIT_MAX_REQUESTS", "200")
    monkeypatch.setenv("MCP_RATE_LIMIT_WINDOW_SECONDS", "30")
    monkeypatch.setenv("MCP_AUTH_RATE_LIMIT_MAX_FAILURES", "7")
    monkeypatch.setenv("MCP_AUTH_RATE_LIMIT_WINDOW_SECONDS", "600")
    monkeypatch.setenv("API_RATE_LIMIT_MAX_REQUESTS", "40")
    monkeypatch.setenv("API_RATE_LIMIT_WINDOW_SECONDS", "120")

    cfg = load_rate_limit_config()
    assert cfg.mcp_max_requests == 200
    assert cfg.mcp_window_seconds == 30
    assert cfg.mcp_auth_max_failures == 7
    assert cfg.mcp_auth_window_seconds == 600
    assert cfg.api_max_requests == 40
    assert cfg.api_window_seconds == 120

    with pytest.raises(ValueError):
        RateLimitConfig(mcp_max_requests=0)
    with pytest.raises(ValueError):
        RateLimitConfig(api_window_seconds=0)


def test_sliding_window_rate_limiter_blocks_and_recovers() -> None:
    now = [100.0]
    limiter = SlidingWindowRateLimiter(
        max_requests=2, window_seconds=60, clock=lambda: now[0]
    )

    assert limiter.hit("1.2.3.4") is None
    assert limiter.hit("1.2.3.4") is None
    retry_after = limiter.hit("1.2.3.4")
    assert retry_after == 60
    assert limiter.hit("5.6.7.8") is None

    now[0] += 61.0
    assert limiter.hit("1.2.3.4") is None


def test_rate_limit_middleware_protects_mcp_instagram_and_api_exempts_health() -> None:
    async def ok_app(_scope: Any, _receive: Any, send: Any) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": b'{"ok":true}'})

    now = [500.0]
    middleware = RateLimitMiddleware(
        ok_app,
        mcp_limiter=SlidingWindowRateLimiter(2, 60, clock=lambda: now[0]),
        api_limiter=SlidingWindowRateLimiter(2, 60, clock=lambda: now[0]),
    )
    ip1 = [(b"x-forwarded-for", b"203.0.113.50")]
    ip2 = [(b"x-forwarded-for", b"198.51.100.99")]

    # /mcp e /mcp-instagram compartilham cota de MCP por IP
    assert anyio.run(_call_asgi_http, middleware, "POST", "/mcp", ip1)[0] == 200
    assert anyio.run(_call_asgi_http, middleware, "POST", "/mcp-instagram", ip1)[0] == 200
    st_mcp, h_mcp, b_mcp = anyio.run(
        _call_asgi_http, middleware, "POST", "/mcp-instagram", ip1
    )
    assert st_mcp == 429
    assert int(h_mcp["retry-after"]) == 60
    assert "Limite de requisições MCP excedido" in json.loads(b_mcp)["error"]

    # Outro IP continua passando
    assert anyio.run(_call_asgi_http, middleware, "POST", "/mcp-instagram", ip2)[0] == 200

    # /api/bms tem limite próprio; /api/auth/login e /health são isentos deste middleware
    assert anyio.run(_call_asgi_http, middleware, "GET", "/api/bms", ip1)[0] == 200
    assert anyio.run(_call_asgi_http, middleware, "GET", "/api/bms", ip1)[0] == 200
    st_api, h_api, b_api = anyio.run(_call_asgi_http, middleware, "GET", "/api/bms", ip1)
    assert st_api == 429
    assert int(h_api["retry-after"]) == 60
    assert "Limite de requisições da API excedido" in json.loads(b_api)["error"]

    for _ in range(5):
        assert anyio.run(_call_asgi_http, middleware, "GET", "/health", ip1)[0] == 200
        assert anyio.run(_call_asgi_http, middleware, "POST", "/api/auth/login", ip1)[0] == 200


def test_bearer_auth_rate_limits_brute_force_failures_on_mcp_instagram() -> None:
    app = build_http_app(
        create_server(),
        transport="streamable-http",
        host="0.0.0.0",
        api_token="real-mcp-secret",
        rate_limit_config=RateLimitConfig(
            mcp_max_requests=50,
            mcp_window_seconds=60,
            mcp_auth_max_failures=3,
            mcp_auth_window_seconds=300,
            api_max_requests=50,
            api_window_seconds=60,
        ),
    )
    attacker_headers = [
        (b"x-forwarded-for", b"192.0.2.77"),
        (b"authorization", b"Bearer wrong-token"),
    ]
    for _ in range(3):
        st, _, _ = anyio.run(
            _call_asgi_http, app, "POST", "/mcp-instagram", attacker_headers
        )
        assert st == 401

    blocked_st, blocked_headers, blocked_body = anyio.run(
        _call_asgi_http, app, "POST", "/mcp-instagram", attacker_headers
    )
    assert blocked_st == 429
    assert int(blocked_headers["retry-after"]) == 300
    assert "Muitas tentativas inválidas" in json.loads(blocked_body)["error"]

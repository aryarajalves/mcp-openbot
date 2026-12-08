"""Testes unitários para o servidor MCP separado de Instagram (/mcp-instagram)."""

from __future__ import annotations

import json
from typing import Any

import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from meta_ads_mcp.db import InMemoryAdminRepository
from meta_ads_mcp.instagram_client import InstagramClient
from meta_ads_mcp.security import TokenCipher
from meta_ads_mcp.server import build_http_app, create_instagram_server, create_server


async def _call_asgi_http(
    app: Any,
    method: str,
    path: str,
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int, dict[str, str], bytes]:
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
                k.decode("latin-1").lower(): v.decode("latin-1")
                for k, v in message.get("headers", [])
            }
        elif message["type"] == "http.response.body":
            body_chunks.append(message.get("body", b""))

    await app(scope, receive, send)
    return status_code, response_headers, b"".join(body_chunks)


def _extract_payload(result: Any) -> dict[str, Any]:
    assert not result.is_error
    if result.structured_content is not None:
        return result.structured_content
    assert result.content
    return json.loads(result.content[0].text)


def test_instagram_server_is_isolated_and_protected_by_bearer() -> None:
    ads_server = create_server()
    ig_server = create_instagram_server()

    ads_tools = {t.name for t in anyio.run(ads_server.list_tools)}
    ig_tools = {t.name for t in anyio.run(ig_server.list_tools)}

    assert len(ads_tools) == 20
    assert ig_tools == {
        "list_instagram_accounts",
        "get_instagram_profile",
        "get_publishing_limit",
        "list_instagram_media",
        "list_instagram_stories",
        "rank_instagram_media",
        "search_instagram_comments",
        "publish_instagram_image",
        "publish_instagram_reel",
        "publish_instagram_trial_reel",
        "publish_instagram_carousel",
        "publish_instagram_story",
        "get_media_insights",
        "get_account_insights",
        "list_media_comments",
        "reply_instagram_comment",
        "moderate_instagram_comment",
    }
    assert ads_tools.isdisjoint(ig_tools)

    app = build_http_app(
        ads_server,
        transport="streamable-http",
        host="0.0.0.0",
        api_token="secret-ig",
        instagram_server=ig_server,
    )
    status_ig, headers_ig, _ = anyio.run(_call_asgi_http, app, "POST", "/mcp-instagram")
    assert status_ig == 401
    assert headers_ig.get("www-authenticate") == "Bearer"

    status_health, _, _ = anyio.run(_call_asgi_http, app, "GET", "/health")
    assert status_health == 200


def test_instagram_mock_mode_reads_and_write_guards() -> None:
    server = create_instagram_server()

    acc = _extract_payload(
        anyio.run(server.call_tool, "list_instagram_accounts", {"limit": 10})
    )
    assert acc["accounts"] == []
    assert acc["has_more"] is False

    media = _extract_payload(
        anyio.run(
            server.call_tool,
            "list_instagram_media",
            {"ig_user_id": "ig_1", "limit": 5},
        )
    )
    assert media["media"] == []

    with pytest.raises(ToolError, match="limit"):
        anyio.run(
            server.call_tool,
            "list_instagram_media",
            {"ig_user_id": "ig_1", "limit": 101},
        )

    with pytest.raises(ToolError, match="Ações de escrita exigem"):
        anyio.run(
            server.call_tool,
            "publish_instagram_image",
            {"ig_user_id": "ig_1", "image_url": "https://cdn.site.com/img.jpg"},
        )


def test_instagram_read_rank_and_comment_search_flows() -> None:
    repo = InMemoryAdminRepository(TokenCipher("enc-secret-test"))
    repo.create_bm("BM Oficial", "EAA_IG_SECRET")

    def fake_get(url: str, _token: str) -> dict[str, Any]:
        if "/me/accounts?" in url:
            return {
                "data": [
                    {"id": "pg_no_ig", "name": "Página Sem IG"},
                    {
                        "id": "pg_1",
                        "name": "Página Crassus",
                        "instagram_business_account": {
                            "id": "ig_100",
                            "username": "crassus.oficial",
                            "followers_count": 15200,
                        },
                    },
                ]
            }
        if "/ig_100?" in url:
            return {"id": "ig_100", "username": "crassus.oficial", "followers_count": 15200}
        if "/ig_100/content_publishing_limit?" in url:
            return {"data": [{"quota_usage": 3, "config": {"quota_total": 100}}]}
        if "/ig_100/stories?" in url:
            return {"data": [{"id": "story_1", "media_type": "IMAGE"}]}
        if "/ig_100/media?" in url and "comments.limit" in url:
            return {
                "data": [
                    {
                        "id": "m_1",
                        "media_type": "VIDEO",
                        "permalink": "https://instagram.com/p/1",
                        "comments": {
                            "data": [
                                {"id": "c_1", "text": "Qual o preço?", "username": "joao"},
                                {"id": "c_2", "text": "Lindo!", "username": "maria"},
                            ]
                        },
                    },
                    {
                        "id": "m_2",
                        "media_type": "IMAGE",
                        "permalink": "https://instagram.com/p/2",
                        "comments": {"data": [{"id": "c_3", "text": "Top", "username": "ana"}]},
                    },
                ]
            }
        if "/ig_100/media?" in url:
            return {
                "data": [
                    {
                        "id": "r_1",
                        "media_type": "VIDEO",
                        "media_product_type": "REELS",
                        "like_count": 120,
                        "comments_count": 10,
                        "timestamp": "2026-11-28T10:00:00+0000",
                    },
                    {
                        "id": "r_2",
                        "media_type": "VIDEO",
                        "media_product_type": "REELS",
                        "like_count": 980,
                        "comments_count": 45,
                        "timestamp": "2026-11-29T10:00:00+0000",
                    },
                    {
                        "id": "img_1",
                        "media_type": "IMAGE",
                        "media_product_type": "FEED",
                        "like_count": 5000,
                        "comments_count": 200,
                        "timestamp": "2026-11-29T12:00:00+0000",
                    },
                ],
                "paging": {"cursors": {"after": "cur_m1"}, "next": "https://graph/next"},
            }
        if "/r_1/insights?" in url:
            return {"data": [{"name": "shares", "values": [{"value": 340}]}]}
        if "/r_2/insights?" in url:
            return {"data": [{"name": "shares", "values": [{"value": 85}]}]}
        if "/m_1/comments?" in url:
            return {
                "data": [{"id": "c_1", "text": "Qual o preço?", "username": "joao"}],
                "paging": {"cursors": {"after": "cur_c1"}, "next": "https://graph/cnext"},
            }
        if "/ig_100/insights?" in url:
            return {"data": [{"name": "reach", "values": [{"value": 42000}]}]}
        raise AssertionError(f"URL inesperada: {url}")

    client = InstagramClient(http_get=fake_get, sleep_fn=lambda _: None)
    server = create_instagram_server(repo_getter=lambda: repo, instagram_client=client)

    acc = _extract_payload(anyio.run(server.call_tool, "list_instagram_accounts", {}))
    assert acc["total"] == 1
    assert acc["accounts"][0]["id"] == "ig_100"

    prof = _extract_payload(
        anyio.run(server.call_tool, "get_instagram_profile", {"ig_user_id": "ig_100"})
    )
    assert prof["profile"]["followers_count"] == 15200

    quota = _extract_payload(
        anyio.run(server.call_tool, "get_publishing_limit", {"ig_user_id": "ig_100"})
    )
    assert quota["publishing_limit"]["quota_usage"] == 3

    stories = _extract_payload(
        anyio.run(server.call_tool, "list_instagram_stories", {"ig_user_id": "ig_100"})
    )
    assert stories["stories"][0]["id"] == "story_1"

    # Top Reels por curtidas (ignora IMAGE img_1)
    top_likes = _extract_payload(
        anyio.run(
            server.call_tool,
            "rank_instagram_media",
            {
                "ig_user_id": "ig_100",
                "sort_by": "likes",
                "media_type": "REELS",
                "top_n": 10,
            },
        )
    )
    assert [i["id"] for i in top_likes["items"]] == ["r_2", "r_1"]
    assert top_likes["items"][0]["metric_value"] == 980

    # Top Reels por compartilhamentos (via /insights)
    top_shares = _extract_payload(
        anyio.run(
            server.call_tool,
            "rank_instagram_media",
            {
                "ig_user_id": "ig_100",
                "sort_by": "shares",
                "media_type": "REELS",
                "scan_limit": 20,
            },
        )
    )
    assert [i["id"] for i in top_shares["items"]] == ["r_1", "r_2"]
    assert top_shares["items"][0]["metric_value"] == 340

    # Teto de segurança scan_limit=51 para métricas de insights
    with pytest.raises(ToolError, match="scan_limit"):
        anyio.run(
            server.call_tool,
            "rank_instagram_media",
            {"ig_user_id": "ig_100", "sort_by": "shares", "scan_limit": 51},
        )

    # Busca de comentários por termo (Field Expansion)
    hits = _extract_payload(
        anyio.run(
            server.call_tool,
            "search_instagram_comments",
            {"ig_user_id": "ig_100", "query": "PREÇO"},
        )
    )
    assert hits["total_matches"] == 1
    assert hits["matches"][0]["media_id"] == "m_1"
    assert hits["matches"][0]["comments"][0]["id"] == "c_1"

    # Busca dentro de um media_id específico
    hits_single = _extract_payload(
        anyio.run(
            server.call_tool,
            "search_instagram_comments",
            {"ig_user_id": "ig_100", "query": "preço", "media_id": "m_1"},
        )
    )
    assert hits_single["total_matches"] == 1

    # Métricas da mídia e da conta + lista de comentários com cursor
    m_ins = _extract_payload(
        anyio.run(
            server.call_tool,
            "get_media_insights",
            {"media_id": "r_1", "metrics": ["shares"]},
        )
    )
    assert m_ins["metrics"]["shares"] == 340

    acc_ins = _extract_payload(
        anyio.run(
            server.call_tool,
            "get_account_insights",
            {"ig_user_id": "ig_100", "period": "day", "metrics": ["reach"]},
        )
    )
    assert acc_ins["metrics"]["reach"] == 42000

    comments_res = _extract_payload(
        anyio.run(server.call_tool, "list_media_comments", {"media_id": "m_1", "limit": 10})
    )
    assert comments_res["has_more"] is True
    assert comments_res["next_cursor"] == "cur_c1"


def test_instagram_publish_polling_ssrf_and_comment_moderation() -> None:
    repo = InMemoryAdminRepository(TokenCipher("enc-secret-test"))
    repo.create_bm("BM Oficial", "EAA_IG_SECRET")

    status_checks: dict[str, int] = {}
    posts: list[tuple[str, dict[str, Any]]] = []
    deletes: list[str] = []

    def fake_get(url: str, _token: str) -> dict[str, Any]:
        # Polling de status: 1ª chamada IN_PROGRESS, 2ª FINISHED
        for cid in ("cont_reel", "cont_child_vid", "cont_parent", "cont_story", "cont_img"):
            if f"/{cid}?" in url:
                count = status_checks.get(cid, 0) + 1
                status_checks[cid] = count
                return {"status_code": "IN_PROGRESS" if count == 1 else "FINISHED"}
        raise AssertionError(f"GET inesperado: {url}")

    def fake_post(url: str, _token: str, data: dict[str, Any]) -> dict[str, Any]:
        posts.append((url, data))
        if url.endswith("/ig_100/media"):
            if data.get("media_type") == "REELS":
                return {"id": "cont_reel"}
            if data.get("is_carousel_item") and data.get("media_type") == "VIDEO":
                return {"id": "cont_child_vid"}
            if data.get("is_carousel_item"):
                return {"id": "cont_child_img"}
            if data.get("media_type") == "CAROUSEL":
                return {"id": "cont_parent"}
            if data.get("media_type") == "STORIES":
                return {"id": "cont_story"}
            return {"id": "cont_img"}
        if url.endswith("/ig_100/media_publish"):
            return {"id": f"pub_{data['creation_id']}"}
        if url.endswith("/c_1/replies"):
            return {"id": "reply_1"}
        if url.endswith("/c_1"):
            return {"success": True}
        raise AssertionError(f"POST inesperado: {url}")

    def fake_delete(url: str, _token: str) -> dict[str, Any]:
        deletes.append(url)
        return {"success": True}

    client = InstagramClient(
        poll_interval_seconds=0,
        http_get=fake_get,
        http_post=fake_post,
        http_delete=fake_delete,
        sleep_fn=lambda _: None,
    )
    server = create_instagram_server(repo_getter=lambda: repo, instagram_client=client)

    # Anti-SSRF bloqueando localhost/IP privado
    with pytest.raises(ToolError, match="URL do vídeo inválida"):
        anyio.run(
            server.call_tool,
            "publish_instagram_reel",
            {"ig_user_id": "ig_100", "video_url": "http://127.0.0.1/reel.mp4"},
        )

    # Imagem
    img_res = _extract_payload(
        anyio.run(
            server.call_tool,
            "publish_instagram_image",
            {
                "ig_user_id": "ig_100",
                "image_url": "https://cdn.site.com/foto.jpg",
                "caption": "Post teste",
            },
        )
    )
    assert img_res["media_id"] == "pub_cont_img"

    # Reel com polling IN_PROGRESS -> FINISHED
    reel_res = _extract_payload(
        anyio.run(
            server.call_tool,
            "publish_instagram_reel",
            {
                "ig_user_id": "ig_100",
                "video_url": "https://cdn.site.com/reel.mp4",
                "caption": "Reel novo",
                "share_to_feed": True,
            },
        )
    )
    assert reel_res["media_id"] == "pub_cont_reel"
    assert status_checks["cont_reel"] == 2

    # Carrossel (imagem + vídeo)
    car_res = _extract_payload(
        anyio.run(
            server.call_tool,
            "publish_instagram_carousel",
            {
                "ig_user_id": "ig_100",
                "caption": "Carrossel completo",
                "items": [
                    {"media_type": "IMAGE", "url": "https://cdn.site.com/1.jpg"},
                    {"media_type": "VIDEO", "url": "https://cdn.site.com/2.mp4"},
                ],
            },
        )
    )
    assert car_res["media_id"] == "pub_cont_parent"
    assert car_res["children_ids"] == ["cont_child_img", "cont_child_vid"]

    # Story
    st_res = _extract_payload(
        anyio.run(
            server.call_tool,
            "publish_instagram_story",
            {
                "ig_user_id": "ig_100",
                "media_url": "https://cdn.site.com/story.mp4",
                "media_type": "VIDEO",
            },
        )
    )
    assert st_res["media_id"] == "pub_cont_story"
    assert st_res["asset_type"] == "VIDEO"

    # Responder e moderar comentários (hide, unhide, delete)
    rep = _extract_payload(
        anyio.run(
            server.call_tool,
            "reply_instagram_comment",
            {"comment_id": "c_1", "message": "Te enviei no Direct!"},
        )
    )
    assert rep["reply_id"] == "reply_1"

    hide_res = _extract_payload(
        anyio.run(
            server.call_tool,
            "moderate_instagram_comment",
            {"comment_id": "c_1", "action": "hide"},
        )
    )
    assert hide_res["action"] == "hide"
    assert posts[-1][1] == {"hide": True}

    del_res = _extract_payload(
        anyio.run(
            server.call_tool,
            "moderate_instagram_comment",
            {"comment_id": "c_1", "action": "delete"},
        )
    )
    assert del_res["action"] == "delete"
    assert any(u.endswith("/c_1") for u in deletes)


def test_instagram_publish_trial_reel_strategies_and_errors() -> None:
    repo = InMemoryAdminRepository(TokenCipher("enc-secret-test"))
    repo.create_bm("BM Oficial", "EAA_IG_SECRET")

    posts: list[tuple[str, dict[str, Any]]] = []

    def fake_get(url: str, _token: str) -> dict[str, Any]:
        if "/cont_trial?" in url:
            return {"status_code": "FINISHED"}
        raise AssertionError(f"GET inesperado: {url}")

    def fake_post(url: str, _token: str, data: dict[str, Any]) -> dict[str, Any]:
        posts.append((url, data))
        if url.endswith("/ig_100/media"):
            return {"id": "cont_trial"}
        if url.endswith("/ig_100/media_publish"):
            return {"id": "pub_cont_trial"}
        raise AssertionError(f"POST inesperado: {url}")

    client = InstagramClient(
        poll_interval_seconds=0,
        http_get=fake_get,
        http_post=fake_post,
        sleep_fn=lambda _: None,
    )
    server = create_instagram_server(repo_getter=lambda: repo, instagram_client=client)

    # 1. Estratégia MANUAL (padrão)
    manual_res = _extract_payload(
        anyio.run(
            server.call_tool,
            "publish_instagram_trial_reel",
            {
                "ig_user_id": "ig_100",
                "video_url": "https://cdn.site.com/trial1.mp4",
                "caption": "Teste manual",
            },
        )
    )
    assert manual_res["media_id"] == "pub_cont_trial"
    assert manual_res["is_trial"] is True
    assert manual_res["graduation_strategy"] == "MANUAL"
    assert manual_res["share_to_feed"] is False
    assert posts[0][1]["trial_params"] == {"graduation_strategy": "MANUAL"}
    assert posts[0][1]["share_to_feed"] is False

    # 2. Estratégia SS_PERFORMANCE (normalizada de minúsculas)
    perf_res = _extract_payload(
        anyio.run(
            server.call_tool,
            "publish_instagram_trial_reel",
            {
                "ig_user_id": "ig_100",
                "video_url": "https://cdn.site.com/trial2.mp4",
                "graduation_strategy": "ss_performance",
                "share_to_feed": True,
            },
        )
    )
    assert perf_res["graduation_strategy"] == "SS_PERFORMANCE"
    assert perf_res["share_to_feed"] is True
    assert posts[2][1]["trial_params"] == {"graduation_strategy": "SS_PERFORMANCE"}

    # 3. Estratégia inválida retorna erro explicativo
    with pytest.raises(ToolError, match="graduation_strategy inválida"):
        anyio.run(
            server.call_tool,
            "publish_instagram_trial_reel",
            {
                "ig_user_id": "ig_100",
                "video_url": "https://cdn.site.com/trial3.mp4",
                "graduation_strategy": "INVALIDA",
            },
        )

    # 4. Erro da Meta API retorna explicação detalhada sem fallback silencioso
    def failing_post(_url: str, _token: str, _data: dict[str, Any]) -> dict[str, Any]:
        raise ValueError("Conta não elegível para Trial Reels (código 2).")

    failing_client = InstagramClient(
        poll_interval_seconds=0,
        http_get=fake_get,
        http_post=failing_post,
        sleep_fn=lambda _: None,
    )
    failing_server = create_instagram_server(
        repo_getter=lambda: repo, instagram_client=failing_client
    )
    with pytest.raises(
        ToolError,
        match="Erro ao publicar Trial Reel \\(estratégia MANUAL\\): Conta não elegível para Trial Reels",
    ):
        anyio.run(
            failing_server.call_tool,
            "publish_instagram_trial_reel",
            {
                "ig_user_id": "ig_100",
                "video_url": "https://cdn.site.com/trial4.mp4",
            },
        )

"""Testes unitários para criação e gestão de campanhas, conjuntos, criativos e anúncios."""

from __future__ import annotations

import base64
import json
from typing import Any

import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from meta_ads_mcp.db import InMemoryAdminRepository
from meta_ads_mcp.meta_write_client import MetaAdsWriteClient
from meta_ads_mcp.security import TokenCipher
from meta_ads_mcp.server import create_server


def test_write_client_full_campaign_to_ad_flow_and_budget_status() -> None:
    posts: list[tuple[str, str, dict[str, Any]]] = []

    def fake_post(url: str, token: str, form_data: dict[str, Any]) -> dict[str, Any]:
        posts.append((url, token, form_data))
        if url.endswith("/act_111/campaigns"):
            return {"id": "camp_9001"}
        if url.endswith("/act_111/adsets"):
            return {"id": "adset_9001"}
        if url.endswith("/act_111/adimages"):
            return {"images": {"banner.jpg": {"hash": "hash_abc123", "url": "https://fbcdn.net/img.jpg"}}}
        if url.endswith("/act_111/adcreatives"):
            return {"id": "creative_9001"}
        if url.endswith("/act_111/ads"):
            return {"id": "ad_9001"}
        return {"success": True}

    client = MetaAdsWriteClient(
        api_version="v22.0",
        http_post=fake_post,
        fetch_url_bytes=lambda _url: b"fake-jpeg-bytes",
    )
    bms = [{"id": 1, "name": "BM Oficial", "access_token": "EAA_WRITE_SECRET", "allowed_account_ids": "act_111"}]

    camp = client.create_campaign(bms, account_id="111", name="Campanha Nova", daily_budget_brl=150.5)
    assert camp["campaign_id"] == "camp_9001"
    assert camp["status"] == "PAUSED"
    assert posts[-1][2]["daily_budget"] == 15050
    assert posts[-1][2]["special_ad_categories"] == []

    adset = client.create_adset(
        bms,
        account_id="act_111",
        campaign_id="camp_9001",
        name="Conjunto BR",
        daily_budget_brl=80.0,
        pixel_id="pix_123",
        custom_event_type="purchase",
    )
    assert adset["adset_id"] == "adset_9001"
    assert adset["status"] == "PAUSED"
    assert posts[-1][2]["targeting"]["geo_locations"]["countries"] == ["BR"]
    assert posts[-1][2]["promoted_object"] == {"pixel_id": "pix_123", "custom_event_type": "PURCHASE"}

    img = client.upload_ad_image(bms, account_id="act_111", image_url="https://site.com/banner.jpg", filename="banner.jpg")
    assert img["image_hash"] == "hash_abc123"
    assert posts[-1][2]["bytes"] == base64.b64encode(b"fake-jpeg-bytes").decode("ascii")

    creative = client.create_ad_creative(
        bms,
        account_id="act_111",
        name="Criativo 01",
        page_id="page_1",
        message="Conheça nosso mapa astral",
        link_url="https://crassus.com.br",
        headline="Mapa Completo",
        call_to_action="shop_now",
        image_hash="hash_abc123",
        instagram_actor_id="ig_1",
    )
    assert creative["creative_id"] == "creative_9001"
    story_spec = posts[-1][2]["object_story_spec"]
    assert story_spec["instagram_actor_id"] == "ig_1"
    assert story_spec["link_data"]["call_to_action"]["type"] == "SHOP_NOW"

    ad = client.create_ad(
        bms,
        account_id="act_111",
        adset_id="adset_9001",
        creative_id="creative_9001",
        name="Anuncio 01",
    )
    assert ad["ad_id"] == "ad_9001"
    assert ad["status"] == "PAUSED"

    upd_status = client.update_status(bms, object_id="ad_9001", status="active")
    assert upd_status["status"] == "ACTIVE"

    upd_budget = client.update_budget(bms, object_id="adset_9001", daily_budget_brl=200.0)
    assert upd_budget["daily_budget"] == 20000

    assert all("EAA_WRITE_SECRET" not in url for url, _, _ in posts)
    assert all(token == "EAA_WRITE_SECRET" for _, token, _ in posts)


def test_write_client_validations_and_mock_mode_guard() -> None:
    client = MetaAdsWriteClient(http_post=lambda *_args: {})
    bms = [{"id": 1, "name": "BM Oficial", "access_token": "EAA_X", "allowed_account_ids": ""}]

    with pytest.raises(ValueError, match="exatamente um orçamento"):
        client.update_budget(bms, object_id="camp_1")

    with pytest.raises(ValueError, match="maior que zero"):
        client.update_budget(bms, object_id="camp_1", daily_budget_brl=0)

    with pytest.raises(ValueError, match="URL da imagem inválida"):
        client.upload_ad_image(bms, account_id="act_1", image_url="file:///etc/passwd")

    # Sem repositório PostgreSQL (modo mock), escrita deve retornar ToolError claro
    server = create_server()
    with pytest.raises(ToolError, match="Ações de escrita exigem"):
        anyio.run(
            server.call_tool,
            "create_campaign",
            {"account_id": "act_1", "name": "Teste"},
        )


def test_mcp_server_executes_write_tool_through_active_bm() -> None:
    repo = InMemoryAdminRepository(TokenCipher("enc-secret-test"))
    repo.create_bm("BM Oficial", "EAA_LIVE_123456")

    def fake_post(url: str, _token: str, form_data: dict[str, Any]) -> dict[str, Any]:
        assert url.endswith("/act_777/ads")
        assert form_data["status"] == "PAUSED"
        return {"id": "ad_777"}

    server = create_server(
        repo_getter=lambda: repo,
        write_client=MetaAdsWriteClient(http_post=fake_post),
    )

    result = anyio.run(
        server.call_tool,
        "create_ad",
        {
            "account_id": "act_777",
            "adset_id": "adset_777",
            "creative_id": "creative_777",
            "name": "Anuncio MCP",
        },
    )
    payload = result.structured_content or json.loads(result.content[0].text)
    assert payload["ad_id"] == "ad_777"
    assert payload["status"] == "PAUSED"


def test_write_client_cbo_bid_amount_and_placements() -> None:
    posts: list[tuple[str, dict[str, Any]]] = []

    def fake_post(url: str, _token: str, form_data: dict[str, Any]) -> dict[str, Any]:
        posts.append((url, form_data))
        if url.endswith("/campaigns"):
            return {"id": "camp_cbo_1"}
        return {"id": "adset_cbo_1"}

    client = MetaAdsWriteClient(http_post=fake_post)
    bms = [{"id": 1, "name": "BM1", "access_token": "EAA_X", "allowed_account_ids": ""}]

    # Campanha CBO assume LOWEST_COST_WITHOUT_CAP por padrão
    camp = client.create_campaign(bms, account_id="act_1", name="CBO Sales", daily_budget_brl=100.0)
    assert camp["bid_strategy"] == "LOWEST_COST_WITHOUT_CAP"
    assert posts[-1][1]["bid_strategy"] == "LOWEST_COST_WITHOUT_CAP"
    assert posts[-1][1]["daily_budget"] == 10000

    # Conjunto dentro de campanha CBO sem orçamento próprio não envia bid_strategy
    adset_cbo = client.create_adset(
        bms,
        account_id="act_1",
        campaign_id="camp_cbo_1",
        name="Conjunto CBO Sem Feed Externo",
        publisher_platforms=["facebook", "instagram"],
        facebook_positions=["feed", "story", "facebook_reels"],
        instagram_positions=["stream", "story", "reels"],
        device_platforms=["mobile"],
    )
    assert adset_cbo["bid_strategy"] is None
    assert "bid_strategy" not in posts[-1][1]
    assert posts[-1][1]["targeting"]["publisher_platforms"] == ["facebook", "instagram"]
    assert posts[-1][1]["targeting"]["facebook_positions"] == ["feed", "story", "facebook_reels"]
    assert posts[-1][1]["targeting"]["instagram_positions"] == ["stream", "story", "reels"]
    assert posts[-1][1]["targeting"]["device_platforms"] == ["mobile"]

    # Conjunto com COST_CAP + bid_amount_brl e inferência de publisher_platforms
    adset_cap = client.create_adset(
        bms,
        account_id="act_1",
        campaign_id="camp_cbo_1",
        name="Conjunto Cost Cap",
        daily_budget_brl=50.0,
        bid_strategy="COST_CAP",
        bid_amount_brl=25.5,
        instagram_positions=["reels", "story"],
    )
    assert adset_cap["bid_strategy"] == "COST_CAP"
    assert adset_cap["bid_amount"] == 2550
    assert posts[-1][1]["bid_amount"] == 2550
    assert posts[-1][1]["targeting"]["publisher_platforms"] == ["instagram"]

    # Validações de erro
    with pytest.raises(ValueError, match="exige informar bid_amount_brl"):
        client.create_adset(
            bms, account_id="act_1", campaign_id="c1", name="Erro Cap", bid_strategy="COST_CAP"
        )
    with pytest.raises(ValueError, match="apenas um orçamento"):
        client.create_campaign(
            bms, account_id="act_1", name="Erro Orc", daily_budget_brl=10.0, lifetime_budget_brl=20.0
        )
    with pytest.raises(ValueError, match="não está em publisher_platforms"):
        client.create_adset(
            bms,
            account_id="act_1",
            campaign_id="c1",
            name="Erro Pos",
            publisher_platforms=["instagram"],
            facebook_positions=["feed"],
        )
    with pytest.raises(ValueError, match="Valor inválido"):
        client.create_adset(
            bms,
            account_id="act_1",
            campaign_id="c1",
            name="Erro Plat",
            publisher_platforms=["tiktok"],
        )


def test_write_client_video_upload_ssrf_guard_and_video_creative() -> None:
    posts: list[tuple[str, dict[str, Any]]] = []

    def fake_post(url: str, _token: str, form_data: dict[str, Any]) -> dict[str, Any]:
        posts.append((url, form_data))
        if url.endswith("/advideos"):
            return {"id": "vid_9001"}
        if url.endswith("/adcreatives"):
            return {"id": "creative_vid_1"}
        return {"id": "ok"}

    repo = InMemoryAdminRepository(TokenCipher("enc-secret-test"))
    repo.create_bm("BM Oficial", "EAA_LIVE_123456")
    write_client = MetaAdsWriteClient(http_post=fake_post)
    bms = repo.get_active_bms_with_tokens()

    # Bloqueio Anti-SSRF para URLs locais/privadas
    for bad_url in (
        "http://127.0.0.1/video.mp4",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.5/video.mp4",
        "http://localhost:8000/video.mp4",
        "file:///tmp/video.mp4",
    ):
        with pytest.raises(ValueError, match="URL do vídeo inválida"):
            write_client.upload_ad_video(bms, account_id="act_1", video_url=bad_url)

    # Vídeo sem thumbnail deve falhar
    with pytest.raises(ValueError, match="thumbnail"):
        write_client.create_ad_creative(
            bms,
            account_id="act_1",
            name="Criativo Video Sem Thumb",
            page_id="page_1",
            message="Assista agora",
            link_url="https://crassus.com.br",
            video_id="vid_9001",
        )

    # Fluxo completo via MCPServer.call_tool
    server = create_server(repo_getter=lambda: repo, write_client=write_client)
    up_res = anyio.run(
        server.call_tool,
        "upload_ad_video",
        {
            "account_id": "act_777",
            "video_url": "https://cdn.crassus.com.br/criativo.mp4",
            "title": "Hook 01",
        },
    )
    up_payload = up_res.structured_content or json.loads(up_res.content[0].text)
    assert up_payload["video_id"] == "vid_9001"
    assert posts[-1][1]["file_url"] == "https://cdn.crassus.com.br/criativo.mp4"

    cr_res = anyio.run(
        server.call_tool,
        "create_ad_creative",
        {
            "account_id": "act_777",
            "name": "Criativo Video 01",
            "page_id": "page_1",
            "message": "Descubra seu mapa",
            "link_url": "https://crassus.com.br",
            "headline": "Mapa Astral",
            "video_id": "vid_9001",
            "image_hash": "thumb_hash_1",
        },
    )
    cr_payload = cr_res.structured_content or json.loads(cr_res.content[0].text)
    assert cr_payload["creative_type"] == "video"
    assert cr_payload["video_id"] == "vid_9001"
    video_data = posts[-1][1]["object_story_spec"]["video_data"]
    assert video_data["video_id"] == "vid_9001"
    assert video_data["image_hash"] == "thumb_hash_1"
    assert video_data["title"] == "Mapa Astral"


def test_write_client_create_ab_test_and_validations() -> None:
    posts: list[tuple[str, dict[str, Any]]] = []

    def fake_post(url: str, _token: str, form_data: dict[str, Any]) -> dict[str, Any]:
        posts.append((url, form_data))
        return {"id": "study_9001"}

    repo = InMemoryAdminRepository(TokenCipher("enc-secret-test"))
    repo.create_bm("BM Oficial", "EAA_LIVE_123456")
    write_client = MetaAdsWriteClient(http_post=fake_post)
    bms = repo.get_active_bms_with_tokens()

    # Chamada via MCPServer.call_tool com datas ISO-8601 e campanhas 50/50
    server = create_server(repo_getter=lambda: repo, write_client=write_client)
    res = anyio.run(
        server.call_tool,
        "create_ab_test",
        {
            "business_id": "biz_123",
            "name": "Teste Criativos Vendas",
            "start_time": "2026-12-01T00:00:00Z",
            "end_time": "2026-12-08T00:00:00Z",
            "study_type": "split_test",
            "description": "Comparando campanha A vs B",
            "cells": [
                {"name": "Grupo A", "treatment_percentage": 50, "campaigns": ["camp_1"]},
                {"name": "Grupo B", "treatment_percentage": 50, "campaigns": ["camp_2"]},
            ],
        },
    )
    payload = res.structured_content or json.loads(res.content[0].text)
    assert payload["study_id"] == "study_9001"
    assert payload["type"] == "SPLIT_TEST"
    assert payload["end_time"] > payload["start_time"]
    assert posts[-1][0].endswith("/biz_123/ad_studies")
    assert posts[-1][1]["cells"] == [
        {"name": "Grupo A", "treatment_percentage": 50, "campaigns": ["camp_1"]},
        {"name": "Grupo B", "treatment_percentage": 50, "campaigns": ["camp_2"]},
    ]

    # Chamada direta com adsets e timestamps UNIX
    adset_res = write_client.create_ab_test(
        bms,
        business_id="biz_123",
        name="Teste Conjuntos",
        start_time=1796083200,
        end_time=1796688000,
        study_type="SPLIT_TEST_V2",
        cells=[
            {"name": "Célula 1", "treatment_percentage": 50, "adsets": ["adset_1"]},
            {"name": "Célula 2", "treatment_percentage": 50, "adsets": ["adset_2"]},
        ],
    )
    assert adset_res["type"] == "SPLIT_TEST_V2"

    # Validações de erro
    with pytest.raises(ValueError, match="entre 2 e 150"):
        write_client.create_ab_test(
            bms,
            business_id="biz_123",
            name="Inválido",
            start_time=1796083200,
            end_time=1796688000,
            cells=[{"name": "Só uma", "treatment_percentage": 100, "campaigns": ["c1"]}],
        )
    with pytest.raises(ValueError, match="posterior a start_time"):
        write_client.create_ab_test(
            bms,
            business_id="biz_123",
            name="Data invertida",
            start_time=1796688000,
            end_time=1796083200,
            cells=[
                {"name": "A", "treatment_percentage": 50, "campaigns": ["c1"]},
                {"name": "B", "treatment_percentage": 50, "campaigns": ["c2"]},
            ],
        )
    with pytest.raises(ValueError, match="ultrapassar 100"):
        write_client.create_ab_test(
            bms,
            business_id="biz_123",
            name="Soma > 100",
            start_time=1796083200,
            end_time=1796688000,
            cells=[
                {"name": "A", "treatment_percentage": 60, "campaigns": ["c1"]},
                {"name": "B", "treatment_percentage": 60, "campaigns": ["c2"]},
            ],
        )
    with pytest.raises(ValueError, match="mesmo tipo de entidade"):
        write_client.create_ab_test(
            bms,
            business_id="biz_123",
            name="Misto",
            start_time=1796083200,
            end_time=1796688000,
            cells=[
                {"name": "A", "treatment_percentage": 50, "campaigns": ["c1"]},
                {"name": "B", "treatment_percentage": 50, "adsets": ["a2"]},
            ],
        )
    with pytest.raises(ValueError, match="type inválido"):
        write_client.create_ab_test(
            bms,
            business_id="biz_123",
            name="Tipo inválido",
            start_time=1796083200,
            end_time=1796688000,
            study_type="INVALID",
            cells=[
                {"name": "A", "treatment_percentage": 50, "campaigns": ["c1"]},
                {"name": "B", "treatment_percentage": 50, "campaigns": ["c2"]},
            ],
        )
    with pytest.raises(ValueError, match="start_time inválido"):
        write_client.create_ab_test(
            bms,
            business_id="biz_123",
            name="Data inválida",
            start_time="nao-e-data",
            end_time=1796688000,
            cells=[
                {"name": "A", "treatment_percentage": 50, "campaigns": ["c1"]},
                {"name": "B", "treatment_percentage": 50, "campaigns": ["c2"]},
            ],
        )

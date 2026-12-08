"""Testes unitários para leitura, páginas, conjuntos e insights enriquecidos (CPC/CPA/CPL/ROAS)."""

from __future__ import annotations

from typing import Any

import anyio
import pytest

from meta_ads_mcp.db import InMemoryAdminRepository
from meta_ads_mcp.meta_client import MetaAdsClient
from meta_ads_mcp.meta_http import enrich_insight_row
from meta_ads_mcp.security import TokenCipher
from meta_ads_mcp.server import create_server


def test_in_memory_repo_get_active_bms_with_tokens_respects_dropdown() -> None:
    repo = InMemoryAdminRepository(TokenCipher("enc-secret-test"))
    bm1 = repo.create_bm("BM Oficial", "EAA1111111111", allowed_account_ids="act_111", is_active=True)
    bm2 = repo.create_bm("BM Contingencia", "EAA2222222222", is_active=True)
    bm3 = repo.create_bm("BM Inativa", "EAA3333333333", is_active=False)

    all_active = repo.get_active_bms_with_tokens()
    assert [bm["name"] for bm in all_active] == ["BM Oficial", "BM Contingencia"]
    assert all_active[0]["access_token"] == "EAA1111111111"

    repo.set_bm_selection("single", bm2["id"])
    single_active = repo.get_active_bms_with_tokens()
    assert [bm["name"] for bm in single_active] == ["BM Contingencia"]

    repo.update_bm(bm2["id"], is_active=False)
    assert repo.get_active_bms_with_tokens() == []
    assert bm3["id"] > 0


def test_enrich_insight_row_computes_cpc_cpa_cpl_and_roas() -> None:
    row = {
        "ad_id": "ad_1",
        "ad_name": "Criativo Campeao",
        "spend": "200.00",
        "impressions": "10000",
        "clicks": "250",
        "ctr": "2.5",
        "cpc": "0.80",
        "cpm": "20.00",
        "actions": [
            {"action_type": "purchase", "value": "4"},
            {"action_type": "lead", "value": "10"},
        ],
        "cost_per_action_type": [
            {"action_type": "purchase", "value": "50.00"},
        ],
        "purchase_roas": [{"action_type": "omni_purchase", "value": "3.75"}],
    }
    enriched = enrich_insight_row(row)
    summary = enriched["summary"]
    assert summary["spend_brl"] == 200.0
    assert summary["impressions"] == 10000
    assert summary["clicks"] == 250
    assert summary["ctr_percent"] == 2.5
    assert summary["cpc_brl"] == 0.8
    assert summary["cpm_brl"] == 20.0
    assert summary["purchases"] == 4
    assert summary["cpa_purchase_brl"] == 50.0
    assert summary["leads"] == 10
    assert summary["cpl_lead_brl"] == 20.0
    assert summary["roas"] == 3.75


def test_meta_client_lists_accounts_pages_campaigns_adsets_ads_and_insights() -> None:
    seen_calls: list[tuple[str, str]] = []

    def fake_http_get(url: str, token: str) -> dict[str, Any]:
        seen_calls.append((url, token))
        if "/me/adaccounts?" in url:
            return {
                "data": [
                    {"id": "act_111", "name": "Conta Crassus", "account_status": 1, "currency": "BRL"},
                    {"id": "act_999", "name": "Conta Bloqueada pelo Filtro", "account_status": 1},
                ]
            }
        if "/me/accounts?" in url:
            return {
                "data": [
                    {
                        "id": "page_10",
                        "name": "Crassus Astrologo",
                        "instagram_business_account": {"id": "ig_10", "username": "crassus"},
                    }
                ]
            }
        if "/act_111/campaigns?" in url:
            return {
                "data": [
                    {"id": "camp_1", "name": "Campanha A", "status": "ACTIVE"},
                    {"id": "camp_2", "name": "Campanha B", "status": "PAUSED"},
                ]
            }
        if "/camp_1/adsets?" in url:
            return {
                "data": [
                    {"id": "adset_1", "name": "Conjunto Aberto", "status": "ACTIVE", "campaign_id": "camp_1"}
                ]
            }
        if "/adset_1/ads?" in url:
            return {
                "data": [
                    {"id": "ad_1", "name": "Criativo 01", "status": "ACTIVE", "adset_id": "adset_1"}
                ]
            }
        if "/act_111/insights?" in url:
            return {
                "data": [
                    {
                        "ad_id": "ad_1",
                        "ad_name": "Criativo 01",
                        "spend": "120.00",
                        "impressions": "3000",
                        "clicks": "60",
                        "ctr": "2.0",
                        "cpc": "2.0",
                        "actions": [{"action_type": "offsite_conversion.fb_pixel_purchase", "value": "3"}],
                    }
                ]
            }
        raise AssertionError(f"URL inesperada: {url}")

    client = MetaAdsClient(api_version="v22.0", http_get=fake_http_get)
    bms = [
        {
            "id": 1,
            "name": "BM Oficial",
            "access_token": "EAA_REAL_SECRET",
            "allowed_account_ids": "111",
        }
    ]

    accounts_res = client.list_ad_accounts(bms)
    assert accounts_res["total"] == 1
    assert accounts_res["accounts"][0]["id"] == "act_111"

    pages_res = client.list_pages(bms)
    assert pages_res["total"] == 1
    assert pages_res["pages"][0]["instagram_business_account"]["id"] == "ig_10"

    campaigns_res = client.list_campaigns(bms, account_id="111", status="ACTIVE")
    assert campaigns_res["total"] == 1

    adsets_res = client.list_adsets(bms, campaign_id="camp_1")
    assert adsets_res["total"] == 1
    assert adsets_res["adsets"][0]["id"] == "adset_1"

    ads_res = client.list_ads(bms, adset_id="adset_1")
    assert ads_res["total"] == 1
    assert ads_res["ads"][0]["id"] == "ad_1"

    insights_res = client.get_insights(bms, object_id="act_111", level="ad", date_preset="last_7d")
    assert insights_res["level"] == "ad"
    assert insights_res["total"] == 1
    assert insights_res["insights"][0]["summary"]["cpa_purchase_brl"] == 40.0

    assert all("EAA_REAL_SECRET" not in url for url, _ in seen_calls)
    assert all(token == "EAA_REAL_SECRET" for _, token in seen_calls)


def test_mcp_server_uses_active_bm_from_repository() -> None:
    repo = InMemoryAdminRepository(TokenCipher("enc-secret-test"))
    repo.create_bm("BM Oficial", "EAA_TOKEN_123456")

    def fake_http_get(url: str, _token: str) -> dict[str, Any]:
        if "/me/adaccounts?" in url:
            return {"data": [{"id": "act_555", "name": "Conta Real"}]}
        if "/act_555/insights?" in url:
            return {"data": [{"ad_id": "ad_555", "ad_name": "Anuncio Real", "spend": "50.00", "clicks": "25", "cpc": "2.00"}]}
        return {"data": []}

    server = create_server(
        repo_getter=lambda: repo,
        meta_client=MetaAdsClient(http_get=fake_http_get),
    )

    acc_result = anyio.run(server.call_tool, "list_ad_accounts", {})
    assert acc_result.structured_content["source"] == "meta_api"

    ins_result = anyio.run(
        server.call_tool,
        "get_insights",
        {"object_id": "act_555", "level": "ad", "date_preset": "last_7d"},
    )
    assert ins_result.structured_content["insights"][0]["summary"]["cpc_brl"] == 2.0


def test_meta_client_cursor_pagination_effective_status_and_limits() -> None:
    seen_urls: list[str] = []

    def fake_http_get(url: str, _token: str) -> dict[str, Any]:
        seen_urls.append(url)
        if "/me/adaccounts?" in url:
            if "after=cursor_bm1" in url:
                return {
                    "data": [{"id": "act_102", "name": "Conta 2"}],
                }
            if "limit=1" in url and "after=" not in url:
                # BM1 ou BM2 dependendo da chamada
                if len([u for u in seen_urls if "/me/adaccounts?" in u]) == 1:
                    return {
                        "data": [
                            {"id": "act_999", "name": "Bloqueada"},
                            {"id": "act_101", "name": "Conta 1"},
                        ],
                        "paging": {"cursors": {"after": "cursor_bm1"}, "next": "https://graph/next1"},
                    }
                return {
                    "data": [{"id": "act_201", "name": "Conta BM2"}],
                }
        if "/me/accounts?" in url:
            if "after=pg_after" in url:
                return {"data": [{"id": "page_2", "name": "Page 2"}]}
            return {
                "data": [{"id": "page_1", "name": "Page 1"}],
                "paging": {"cursors": {"after": "pg_after"}, "next": "https://graph/pg_next"},
            }
        if "/act_101/campaigns?" in url:
            if "after=camp_c1" in url:
                return {"data": [{"id": "camp_2", "name": "Camp 2", "status": "ACTIVE"}]}
            return {
                "data": [{"id": "camp_1", "name": "Camp 1", "status": "ACTIVE"}],
                "paging": {"cursors": {"after": "camp_c1"}, "next": "https://graph/camp_next"},
            }
        if "/camp_1/adsets?" in url:
            return {
                "data": [{"id": "adset_1", "name": "Adset 1", "status": "PAUSED"}],
                "paging": {"cursors": {"after": "adset_c1"}, "next": "https://graph/adset_next"},
            }
        if "/adset_1/ads?" in url:
            return {
                "data": [{"id": "ad_1", "name": "Ad 1", "status": "ACTIVE"}],
                "paging": {"cursors": {"after": "ad_c1"}, "next": "https://graph/ad_next"},
            }
        if "/act_101/insights?" in url:
            return {
                "data": [{"ad_id": "ad_1", "spend": "10.00", "clicks": "5"}],
                "paging": {"cursors": {"after": "ins_c1"}, "next": "https://graph/ins_next"},
            }
        raise AssertionError(f"URL inesperada: {url}")

    client = MetaAdsClient(http_get=fake_http_get)
    bms = [
        {"id": 1, "name": "BM1", "access_token": "tok1", "allowed_account_ids": "act_101,act_102"},
        {"id": 2, "name": "BM2", "access_token": "tok2", "allowed_account_ids": ""},
    ]

    # Paginação de contas através de múltiplas BMs
    acc_p1 = client.list_ad_accounts(bms, limit=1)
    assert [a["id"] for a in acc_p1["accounts"]] == ["act_101"]
    assert acc_p1["limit"] == 1
    assert acc_p1["has_more"] is True
    assert acc_p1["next_cursor"] is not None

    acc_p2 = client.list_ad_accounts(bms, limit=1, cursor=acc_p1["next_cursor"])
    assert [a["id"] for a in acc_p2["accounts"]] == ["act_102"]
    assert acc_p2["has_more"] is True
    assert acc_p2["next_cursor"] is not None

    acc_p3 = client.list_ad_accounts(bms, limit=1, cursor=acc_p2["next_cursor"])
    assert [a["id"] for a in acc_p3["accounts"]] == ["act_201"]
    assert acc_p3["has_more"] is False
    assert acc_p3["next_cursor"] is None

    # Paginação de páginas
    pg_p1 = client.list_pages([bms[0]], limit=1)
    assert pg_p1["has_more"] is True
    pg_p2 = client.list_pages([bms[0]], limit=1, cursor=pg_p1["next_cursor"])
    assert [p["id"] for p in pg_p2["pages"]] == ["page_2"]
    assert pg_p2["has_more"] is False

    # Campanhas com effective_status na origem e cursor
    c_p1 = client.list_campaigns([bms[0]], account_id="act_101", status="ACTIVE", limit=1)
    assert c_p1["has_more"] is True
    assert c_p1["next_cursor"] == "camp_c1"
    c_p2 = client.list_campaigns(
        [bms[0]], account_id="act_101", status="ACTIVE", limit=1, cursor=c_p1["next_cursor"]
    )
    assert [c["id"] for c in c_p2["campaigns"]] == ["camp_2"]
    assert c_p2["has_more"] is False
    assert any("effective_status=%5B%22ACTIVE%22%5D" in u for u in seen_urls if "/campaigns?" in u)

    # Conjuntos, anúncios e insights com cursor e effective_status
    adset_res = client.list_adsets([bms[0]], campaign_id="camp_1", status="PAUSED", limit=5)
    assert adset_res["next_cursor"] == "adset_c1"
    assert adset_res["has_more"] is True
    assert any("effective_status=%5B%22PAUSED%22%5D" in u for u in seen_urls if "/adsets?" in u)

    ad_res = client.list_ads([bms[0]], adset_id="adset_1", status="ACTIVE", limit=5)
    assert ad_res["next_cursor"] == "ad_c1"
    assert ad_res["has_more"] is True
    assert any("effective_status=%5B%22ACTIVE%22%5D" in u for u in seen_urls if "/ads?" in u)

    ins_res = client.get_insights([bms[0]], object_id="act_101", limit=5)
    assert ins_res["next_cursor"] == "ins_c1"
    assert ins_res["has_more"] is True

    # Validação de limites e cursor inválido
    with pytest.raises(ValueError, match="limit"):
        client.list_campaigns([bms[0]], account_id="act_101", limit=101)
    with pytest.raises(ValueError, match="limit"):
        client.list_ad_accounts(bms, limit=0)
    with pytest.raises(ValueError, match="Cursor"):
        client.list_ad_accounts(bms, cursor="cursor-invalido-%%%")


def test_meta_client_list_ad_videos_cursor_pagination_and_limit() -> None:
    def fake_http_get(url: str, _token: str) -> dict[str, Any]:
        if "/act_101/advideos?" in url:
            if "after=vid_c1" in url:
                return {"data": [{"id": "vid_2", "title": "Video 2"}]}
            return {
                "data": [{"id": "vid_1", "title": "Video 1"}],
                "paging": {"cursors": {"after": "vid_c1"}, "next": "https://graph/vid_next"},
            }
        raise AssertionError(f"URL inesperada: {url}")

    client = MetaAdsClient(http_get=fake_http_get)
    bms = [{"id": 1, "name": "BM1", "access_token": "tok1", "allowed_account_ids": "act_101"}]

    p1 = client.list_ad_videos(bms, account_id="101", limit=1)
    assert [v["id"] for v in p1["videos"]] == ["vid_1"]
    assert p1["has_more"] is True
    assert p1["next_cursor"] == "vid_c1"

    p2 = client.list_ad_videos(bms, account_id="act_101", limit=1, cursor=p1["next_cursor"])
    assert [v["id"] for v in p2["videos"]] == ["vid_2"]
    assert p2["has_more"] is False
    assert p2["next_cursor"] is None

    with pytest.raises(ValueError, match="limit"):
        client.list_ad_videos(bms, account_id="act_101", limit=101)


def test_meta_client_list_businesses_and_ab_tests_pagination() -> None:
    def fake_http_get(url: str, _token: str) -> dict[str, Any]:
        if "/me/businesses?" in url:
            if "after=biz_c1" in url:
                return {"data": [{"id": "biz_2", "name": "BM Secundária"}]}
            return {
                "data": [{"id": "biz_1", "name": "BM Principal"}],
                "paging": {"cursors": {"after": "biz_c1"}, "next": "https://graph/biz_next"},
            }
        if "/biz_1/ad_studies?" in url:
            if "after=ab_c1" in url:
                return {"data": [{"id": "study_2", "name": "Teste B"}]}
            return {
                "data": [{"id": "study_1", "name": "Teste A"}],
                "paging": {"cursors": {"after": "ab_c1"}, "next": "https://graph/ab_next"},
            }
        raise AssertionError(f"URL inesperada: {url}")

    client = MetaAdsClient(http_get=fake_http_get)
    bms = [{"id": 1, "name": "BM1", "access_token": "tok1", "allowed_account_ids": ""}]

    b1 = client.list_businesses(bms, limit=1)
    assert [b["id"] for b in b1["businesses"]] == ["biz_1"]
    assert b1["has_more"] is True
    b2 = client.list_businesses(bms, limit=1, cursor=b1["next_cursor"])
    assert [b["id"] for b in b2["businesses"]] == ["biz_2"]
    assert b2["has_more"] is False

    s1 = client.list_ab_tests(bms, business_id="biz_1", limit=1)
    assert [s["id"] for s in s1["studies"]] == ["study_1"]
    assert s1["has_more"] is True
    assert s1["next_cursor"] == "ab_c1"
    s2 = client.list_ab_tests(bms, business_id="biz_1", limit=1, cursor=s1["next_cursor"])
    assert [s["id"] for s in s2["studies"]] == ["study_2"]
    assert s2["has_more"] is False

    with pytest.raises(ValueError, match="limit"):
        client.list_businesses(bms, limit=101)
    with pytest.raises(ValueError, match="limit"):
        client.list_ab_tests(bms, business_id="biz_1", limit=101)


def test_search_ad_library_filters_days_active_and_validation() -> None:
    from urllib.parse import parse_qs, urlparse
    from meta_ads_mcp import service

    captured_urls: list[str] = []

    def fake_http_get(url: str, _token: str) -> dict:
        captured_urls.append(url)
        if "after=adlib_c1" in url:
            return {
                "data": [
                    {
                        "id": "ad_2",
                        "page_id": "pg_2",
                        "page_name": "Marca B",
                        "ad_delivery_start_time": "2026-10-01T10:00:00+0000",
                        "ad_delivery_stop_time": "2026-10-11T10:00:00+0000",
                        "ad_creative_bodies": ["Copy B"],
                    }
                ]
            }
        return {
            "data": [
                {
                    "id": "ad_1",
                    "page_id": "pg_1",
                    "page_name": "Marca A",
                    "ad_delivery_start_time": "2026-11-01T12:00:00+0000",
                    "ad_creative_bodies": ["Copy A"],
                    "ad_creative_link_titles": ["Headline A"],
                    "publisher_platforms": ["facebook", "instagram"],
                    "ad_snapshot_url": "https://www.facebook.com/ads/archive/render_ad/?id=ad_1",
                }
            ],
            "paging": {"cursors": {"after": "adlib_c1"}, "next": "https://graph/next"},
        }

    client = MetaAdsClient(http_get=fake_http_get)
    bms = [{"id": 1, "name": "BM1", "access_token": "tok1", "allowed_account_ids": ""}]

    res1 = client.search_ad_library(
        bms,
        search_terms="marketing digital",
        ad_reached_countries=["br"],
        media_type="video",
        publisher_platforms=["instagram", "facebook"],
        search_type="keyword_exact_phrase",
        languages=["PT"],
        ad_delivery_date_min="2026-10-01",
        limit=10,
    )
    assert res1["source"] == "meta_ad_library_api"
    assert res1["total"] == 1
    assert res1["has_more"] is True
    assert res1["next_cursor"] == "adlib_c1"
    assert isinstance(res1["ads"][0]["days_active"], int)
    assert res1["ads"][0]["days_active"] >= 0

    qs = parse_qs(urlparse(captured_urls[0]).query)
    assert qs["ad_reached_countries"] == ['["BR"]']
    assert qs["media_type"] == ["VIDEO"]
    assert qs["publisher_platforms"] == ['["INSTAGRAM", "FACEBOOK"]']
    assert qs["search_type"] == ["KEYWORD_EXACT_PHRASE"]
    assert qs["languages"] == ['["pt"]']
    assert qs["ad_delivery_date_min"] == ["2026-10-01"]

    res2 = client.search_ad_library(
        bms,
        search_page_ids=["123456"],
        cursor=res1["next_cursor"],
    )
    assert res2["ads"][0]["id"] == "ad_2"
    assert res2["ads"][0]["days_active"] == 10
    assert res2["has_more"] is False

    # Validações de entrada
    with pytest.raises(ValueError, match="search_terms ou search_page_ids"):
        client.search_ad_library(bms)
    with pytest.raises(ValueError, match="no máximo 10"):
        client.search_ad_library(bms, search_page_ids=[str(i) for i in range(11)])
    with pytest.raises(ValueError, match="media_type inválido"):
        client.search_ad_library(bms, search_terms="curso", media_type="AUDIO")
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        client.search_ad_library(bms, search_terms="curso", ad_delivery_date_min="01/10/2026")

    # Modo mock no service
    mock_res = service.search_ad_library(search_terms="curso", repo=None)
    assert mock_res["source"] == "mock"
    assert mock_res["ads"] == []

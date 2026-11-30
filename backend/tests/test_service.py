"""Testes unitários para a camada de serviço mockada de Meta Ads."""

from __future__ import annotations

from datetime import datetime, timezone
import logging

import pytest

from meta_ads_mcp.mock_data import MOCK_AD_ACCOUNTS, MOCK_CAMPAIGNS, MOCK_INSIGHTS
from meta_ads_mcp.service import (
    BrasiliaFormatter,
    get_campaign_insights,
    list_ad_accounts,
    list_campaigns,
)


def test_list_ad_accounts_returns_expected_accounts_and_logs_only_stderr(
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = list_ad_accounts()

    assert result["total"] == len(MOCK_AD_ACCOUNTS)
    assert len(result["accounts"]) == 2
    assert {acc["id"] for acc in result["accounts"]} == {"act_1001", "act_1002"}

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "[MOCK] list_ad_accounts" in captured.err


def test_list_campaigns_without_filter() -> None:
    result = list_campaigns("act_1001")

    assert result["account_id"] == "act_1001"
    assert result["total"] == 3
    assert [c["id"] for c in result["campaigns"]] == [
        "camp_2001",
        "camp_2002",
        "camp_2003",
    ]


def test_list_campaigns_with_active_and_lowercase_paused_filter() -> None:
    active_result = list_campaigns("act_1001", status="ACTIVE")
    assert active_result["total"] == 2
    assert all(c["status"] == "ACTIVE" for c in active_result["campaigns"])

    paused_result = list_campaigns("act_1001", status="paused")
    assert paused_result["total"] == 1
    assert paused_result["campaigns"][0]["id"] == "camp_2003"
    assert paused_result["campaigns"][0]["status"] == "PAUSED"


def test_list_campaigns_invalid_account_raises_value_error() -> None:
    with pytest.raises(ValueError, match="Conta de anúncio inválida"):
        list_campaigns("act_9999")


def test_list_campaigns_invalid_status_raises_value_error() -> None:
    with pytest.raises(ValueError, match="Status inválido"):
        list_campaigns("act_1001", status="ARCHIVED")


@pytest.mark.parametrize("preset", ["today", "last_7d", "last_30d"])
def test_get_campaign_insights_valid_presets(preset: str) -> None:
    result = get_campaign_insights("camp_2001", date_preset=preset)

    assert result["campaign_id"] == "camp_2001"
    assert result["campaign_name"] == "Vendas - Catalogo Dinamico"
    assert result["date_preset"] == preset
    assert result["metrics"] == MOCK_INSIGHTS["camp_2001"][preset]


def test_get_campaign_insights_default_preset_is_last_7d() -> None:
    result = get_campaign_insights("camp_2004")

    assert result["date_preset"] == "last_7d"
    assert result["metrics"]["conversions"] == 268


def test_get_campaign_insights_invalid_campaign_raises_value_error() -> None:
    with pytest.raises(ValueError, match="Campanha inválida"):
        get_campaign_insights("camp_9999")


def test_get_campaign_insights_invalid_preset_raises_value_error() -> None:
    with pytest.raises(ValueError, match="Período inválido"):
        get_campaign_insights("camp_2001", date_preset="last_year")


def test_returned_data_does_not_mutate_mock_constants() -> None:
    accounts_res = list_ad_accounts()
    accounts_res["accounts"][0]["name"] = "Alterado"
    assert MOCK_AD_ACCOUNTS[0]["name"] != "Alterado"

    campaigns_res = list_campaigns("act_1001")
    campaigns_res["campaigns"][0]["daily_budget_brl"] = 99999.0
    assert MOCK_CAMPAIGNS[0]["daily_budget_brl"] != 99999.0

    insights_res = get_campaign_insights("camp_2001", "today")
    insights_res["metrics"]["spend_brl"] = -1.0
    assert MOCK_INSIGHTS["camp_2001"]["today"]["spend_brl"] != -1.0


def test_brasilia_formatter_converts_utc_to_brt() -> None:
    record = logging.LogRecord(
        name="meta_ads_mcp",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="evento",
        args=(),
        exc_info=None,
    )
    record.created = datetime(2026, 11, 28, 17, 0, 0, tzinfo=timezone.utc).timestamp()

    assert BrasiliaFormatter().formatTime(record) == "28/11/2026 14:00:00 BRT"


def test_list_ad_accounts_logs_brasilia_timestamp_to_stderr(
    capsys: pytest.CaptureFixture[str],
) -> None:
    list_ad_accounts()

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "BRT]" in captured.err
    assert "[MOCK] list_ad_accounts" in captured.err


def test_mock_service_pagination_cursor_and_limit_validation() -> None:
    p1 = list_campaigns("act_1001", limit=2)
    assert [c["id"] for c in p1["campaigns"]] == ["camp_2001", "camp_2002"]
    assert p1["limit"] == 2
    assert p1["has_more"] is True
    assert p1["next_cursor"] == "2"

    p2 = list_campaigns("act_1001", limit=2, cursor=p1["next_cursor"])
    assert [c["id"] for c in p2["campaigns"]] == ["camp_2003"]
    assert p2["has_more"] is False
    assert p2["next_cursor"] is None

    acc_p1 = list_ad_accounts(limit=1)
    assert len(acc_p1["accounts"]) == 1
    assert acc_p1["has_more"] is True
    acc_p2 = list_ad_accounts(limit=1, cursor=acc_p1["next_cursor"])
    assert len(acc_p2["accounts"]) == 1
    assert acc_p2["has_more"] is False

    with pytest.raises(ValueError, match="limit"):
        list_campaigns("act_1001", limit=101)
    with pytest.raises(ValueError, match="Cursor"):
        list_campaigns("act_1001", cursor="abc")

"""Dados simulados (mock) para testar o servidor MCP de Meta Ads."""

from __future__ import annotations

from typing import Any

VALID_CAMPAIGN_STATUSES: tuple[str, ...] = ("ACTIVE", "PAUSED")
VALID_DATE_PRESETS: tuple[str, ...] = ("today", "last_7d", "last_30d")

MOCK_AD_ACCOUNTS: list[dict[str, Any]] = [
    {
        "id": "act_1001",
        "name": "Loja Principal - E-commerce BR",
        "currency": "BRL",
        "status": "ACTIVE",
        "timezone": "America/Sao_Paulo",
    },
    {
        "id": "act_1002",
        "name": "Infoprodutos & Leads",
        "currency": "BRL",
        "status": "ACTIVE",
        "timezone": "America/Sao_Paulo",
    },
]

MOCK_CAMPAIGNS: list[dict[str, Any]] = [
    {
        "id": "camp_2001",
        "account_id": "act_1001",
        "name": "Vendas - Catalogo Dinamico",
        "status": "ACTIVE",
        "objective": "OUTCOME_SALES",
        "daily_budget_brl": 250.0,
    },
    {
        "id": "camp_2002",
        "account_id": "act_1001",
        "name": "Remarketing Carrinho 7d",
        "status": "ACTIVE",
        "objective": "OUTCOME_SALES",
        "daily_budget_brl": 120.0,
    },
    {
        "id": "camp_2003",
        "account_id": "act_1001",
        "name": "Trafego Blog Verao",
        "status": "PAUSED",
        "objective": "OUTCOME_TRAFFIC",
        "daily_budget_brl": 60.0,
    },
    {
        "id": "camp_2004",
        "account_id": "act_1002",
        "name": "Captacao Leads Webinar",
        "status": "ACTIVE",
        "objective": "OUTCOME_LEADS",
        "daily_budget_brl": 180.0,
    },
]

MOCK_INSIGHTS: dict[str, dict[str, dict[str, Any]]] = {
    "camp_2001": {
        "today": {
            "spend_brl": 142.50,
            "impressions": 6840,
            "clicks": 164,
            "ctr_percent": 2.40,
            "cpc_brl": 0.87,
            "conversions": 9,
            "roas": 4.15,
        },
        "last_7d": {
            "spend_brl": 1680.00,
            "impressions": 79200,
            "clicks": 1980,
            "ctr_percent": 2.50,
            "cpc_brl": 0.85,
            "conversions": 98,
            "roas": 4.38,
        },
        "last_30d": {
            "spend_brl": 7120.40,
            "impressions": 334500,
            "clicks": 8028,
            "ctr_percent": 2.40,
            "cpc_brl": 0.89,
            "conversions": 412,
            "roas": 4.21,
        },
    },
    "camp_2002": {
        "today": {
            "spend_brl": 78.20,
            "impressions": 2950,
            "clicks": 95,
            "ctr_percent": 3.22,
            "cpc_brl": 0.82,
            "conversions": 7,
            "roas": 5.60,
        },
        "last_7d": {
            "spend_brl": 810.00,
            "impressions": 31200,
            "clicks": 1030,
            "ctr_percent": 3.30,
            "cpc_brl": 0.79,
            "conversions": 64,
            "roas": 5.42,
        },
        "last_30d": {
            "spend_brl": 3420.00,
            "impressions": 132000,
            "clicks": 4224,
            "ctr_percent": 3.20,
            "cpc_brl": 0.81,
            "conversions": 265,
            "roas": 5.30,
        },
    },
    "camp_2003": {
        "today": {
            "spend_brl": 0.0,
            "impressions": 0,
            "clicks": 0,
            "ctr_percent": 0.0,
            "cpc_brl": 0.0,
            "conversions": 0,
            "roas": 0.0,
        },
        "last_7d": {
            "spend_brl": 180.00,
            "impressions": 14200,
            "clicks": 355,
            "ctr_percent": 2.50,
            "cpc_brl": 0.51,
            "conversions": 3,
            "roas": 1.15,
        },
        "last_30d": {
            "spend_brl": 1120.00,
            "impressions": 89000,
            "clicks": 2136,
            "ctr_percent": 2.40,
            "cpc_brl": 0.52,
            "conversions": 18,
            "roas": 1.28,
        },
    },
    "camp_2004": {
        "today": {
            "spend_brl": 115.40,
            "impressions": 5100,
            "clicks": 132,
            "ctr_percent": 2.59,
            "cpc_brl": 0.87,
            "conversions": 24,
            "roas": 3.10,
        },
        "last_7d": {
            "spend_brl": 1245.00,
            "impressions": 54600,
            "clicks": 1474,
            "ctr_percent": 2.70,
            "cpc_brl": 0.84,
            "conversions": 268,
            "roas": 3.25,
        },
        "last_30d": {
            "spend_brl": 5180.00,
            "impressions": 228000,
            "clicks": 5928,
            "ctr_percent": 2.60,
            "cpc_brl": 0.87,
            "conversions": 1095,
            "roas": 3.18,
        },
    },
}

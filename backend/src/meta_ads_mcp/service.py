"""Camada de serviço para consultas e ações do Meta Ads (API real via BMs ativas ou mock)."""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import logging
import sys
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from meta_ads_mcp.meta_client import MetaAdsClient
from meta_ads_mcp.meta_http import DEFAULT_META_LIMIT, validate_pagination_limit
from meta_ads_mcp.meta_write_client import MetaAdsWriteClient
from meta_ads_mcp.mock_data import (
    MOCK_AD_ACCOUNTS,
    MOCK_CAMPAIGNS,
    MOCK_INSIGHTS,
    VALID_CAMPAIGN_STATUSES,
    VALID_DATE_PRESETS,
)

if TYPE_CHECKING:
    from meta_ads_mcp.db import AdminRepository


def _get_brasilia_tz() -> timezone | ZoneInfo:
    """Retorna o fuso horário de Brasília (America/Sao_Paulo), com fallback fixo UTC-3."""
    try:
        return ZoneInfo("America/Sao_Paulo")
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=-3), name="BRT")


BRASILIA_TZ = _get_brasilia_tz()


class BrasiliaFormatter(logging.Formatter):
    """Formatter de log que exibe data e hora sempre no horário de Brasília (BRT)."""

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        dt = datetime.fromtimestamp(record.created, tz=BRASILIA_TZ)
        return dt.strftime(datefmt or "%d/%m/%Y %H:%M:%S BRT")


class _DynamicStderrHandler(logging.StreamHandler):
    """Handler de log que sempre escreve no sys.stderr atual (seguro para MCP stdio)."""

    def __init__(self) -> None:
        super().__init__(sys.stderr)

    @property
    def stream(self) -> Any:  # type: ignore[override]
        return sys.stderr

    @stream.setter
    def stream(self, _value: Any) -> None:
        pass


def configure_logging(level: int = logging.INFO) -> logging.Logger:
    """Configura e retorna o logger do pacote gravando exclusivamente em stderr."""
    pkg_logger = logging.getLogger("meta_ads_mcp")
    pkg_logger.setLevel(level)
    pkg_logger.propagate = False

    formatter = BrasiliaFormatter("[%(asctime)s] %(levelname)s %(name)s: %(message)s")
    existing = next(
        (h for h in pkg_logger.handlers if isinstance(h, _DynamicStderrHandler)),
        None,
    )
    if existing is None:
        handler = _DynamicStderrHandler()
        handler.setFormatter(formatter)
        pkg_logger.addHandler(handler)
    elif not isinstance(existing.formatter, BrasiliaFormatter):
        existing.setFormatter(formatter)

    return pkg_logger


logger = configure_logging()


def _resolve_active_bms(repo: AdminRepository | None) -> list[dict[str, Any]] | None:
    if repo is None:
        return None
    active_bms = repo.get_active_bms_with_tokens()
    if not active_bms:
        raise ValueError(
            "Nenhuma BM ativa encontrada no painel administrativo. "
            "Cadastre ou ative uma BM antes de consultar dados reais."
        )
    return active_bms


def _require_write_bms(repo: AdminRepository | None) -> list[dict[str, Any]]:
    active_bms = _resolve_active_bms(repo)
    if active_bms is None:
        raise ValueError(
            "Ações de escrita exigem uma BM ativa conectada via PostgreSQL."
        )
    return active_bms


def _paginate_mock_items(
    items: list[dict[str, Any]],
    *,
    limit: int,
    cursor: str | None,
) -> tuple[list[dict[str, Any]], int, str | None, bool]:
    """Aplica paginação por cursor baseado em offset no modo mock."""
    validated_limit = validate_pagination_limit(limit)
    offset = 0
    if cursor is not None and cursor.strip():
        try:
            offset = int(cursor.strip())
        except ValueError as exc:
            raise ValueError("Cursor de paginação inválido.") from exc
        if offset < 0:
            raise ValueError("Cursor de paginação inválido.")

    page_items = items[offset : offset + validated_limit]
    next_offset = offset + len(page_items)
    has_more = next_offset < len(items)
    next_cursor = str(next_offset) if has_more else None
    return page_items, validated_limit, next_cursor, has_more


def list_ad_accounts(
    *,
    limit: int = DEFAULT_META_LIMIT,
    cursor: str | None = None,
    repo: AdminRepository | None = None,
    meta_client: MetaAdsClient | None = None,
) -> dict[str, Any]:
    """Lista contas de anúncio via Meta API (se houver BM ativa) ou mock."""
    active_bms = _resolve_active_bms(repo)
    if active_bms is not None:
        result = (meta_client or MetaAdsClient()).list_ad_accounts(
            active_bms, limit=limit, cursor=cursor
        )
        logger.info(
            "[META API] list_ad_accounts -> %d contas encontradas em %d BM(s)",
            result["total"],
            len(active_bms),
        )
        return result

    all_accounts = copy.deepcopy(MOCK_AD_ACCOUNTS)
    accounts, validated_limit, next_cursor, has_more = _paginate_mock_items(
        all_accounts, limit=limit, cursor=cursor
    )
    logger.info("[MOCK] list_ad_accounts -> %d contas encontradas", len(accounts))
    return {
        "accounts": accounts,
        "total": len(accounts),
        "limit": validated_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


def list_pages(
    *,
    limit: int = DEFAULT_META_LIMIT,
    cursor: str | None = None,
    repo: AdminRepository | None = None,
    meta_client: MetaAdsClient | None = None,
) -> dict[str, Any]:
    """Lista Páginas do Facebook e contas do Instagram vinculadas às BMs ativas."""
    active_bms = _resolve_active_bms(repo)
    if active_bms is not None:
        result = (meta_client or MetaAdsClient()).list_pages(
            active_bms, limit=limit, cursor=cursor
        )
        logger.info("[META API] list_pages -> %d páginas encontradas", result["total"])
        return result
    pages, validated_limit, next_cursor, has_more = _paginate_mock_items(
        [], limit=limit, cursor=cursor
    )
    logger.info("[MOCK] list_pages -> 0 páginas")
    return {
        "pages": pages,
        "total": 0,
        "limit": validated_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


def list_ad_videos(
    account_id: str,
    *,
    limit: int = DEFAULT_META_LIMIT,
    cursor: str | None = None,
    repo: AdminRepository | None = None,
    meta_client: MetaAdsClient | None = None,
) -> dict[str, Any]:
    """Lista vídeos já enviados na biblioteca da conta de anúncios."""
    active_bms = _resolve_active_bms(repo)
    if active_bms is not None:
        result = (meta_client or MetaAdsClient()).list_ad_videos(
            active_bms,
            account_id=account_id,
            limit=limit,
            cursor=cursor,
        )
        logger.info(
            "[META API] list_ad_videos(account_id=%s, bm=%s) -> %d vídeos",
            result["account_id"],
            result.get("bm_name"),
            result["total"],
        )
        return result

    videos, validated_limit, next_cursor, has_more = _paginate_mock_items(
        [], limit=limit, cursor=cursor
    )
    return {
        "account_id": account_id,
        "videos": videos,
        "total": 0,
        "limit": validated_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


def list_businesses(
    *,
    limit: int = DEFAULT_META_LIMIT,
    cursor: str | None = None,
    repo: AdminRepository | None = None,
    meta_client: MetaAdsClient | None = None,
) -> dict[str, Any]:
    """Lista Business Managers acessíveis pelos tokens configurados."""
    active_bms = _resolve_active_bms(repo)
    if active_bms is not None:
        result = (meta_client or MetaAdsClient()).list_businesses(
            active_bms, limit=limit, cursor=cursor
        )
        logger.info("[META API] list_businesses -> %d BMs", result["total"])
        return result

    businesses, validated_limit, next_cursor, has_more = _paginate_mock_items(
        [], limit=limit, cursor=cursor
    )
    return {
        "businesses": businesses,
        "total": 0,
        "limit": validated_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


def list_ab_tests(
    business_id: str,
    *,
    limit: int = DEFAULT_META_LIMIT,
    cursor: str | None = None,
    repo: AdminRepository | None = None,
    meta_client: MetaAdsClient | None = None,
) -> dict[str, Any]:
    """Lista Experimentos A/B (Ad Studies) de um Business Manager."""
    active_bms = _resolve_active_bms(repo)
    if active_bms is not None:
        result = (meta_client or MetaAdsClient()).list_ab_tests(
            active_bms,
            business_id=business_id,
            limit=limit,
            cursor=cursor,
        )
        logger.info(
            "[META API] list_ab_tests(business_id=%s, bm=%s) -> %d estudos",
            result["business_id"],
            result.get("bm_name"),
            result["total"],
        )
        return result

    studies, validated_limit, next_cursor, has_more = _paginate_mock_items(
        [], limit=limit, cursor=cursor
    )
    return {
        "business_id": business_id,
        "studies": studies,
        "total": 0,
        "limit": validated_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


def search_ad_library(
    *,
    search_terms: str | None = None,
    search_page_ids: list[str] | None = None,
    ad_reached_countries: list[str] | None = None,
    ad_type: str = "ALL",
    ad_active_status: str = "ACTIVE",
    media_type: str = "ALL",
    publisher_platforms: list[str] | None = None,
    search_type: str = "KEYWORD_UNORDERED",
    languages: list[str] | None = None,
    ad_delivery_date_min: str | None = None,
    ad_delivery_date_max: str | None = None,
    limit: int = DEFAULT_META_LIMIT,
    cursor: str | None = None,
    repo: AdminRepository | None = None,
    meta_client: MetaAdsClient | None = None,
) -> dict[str, Any]:
    """Busca anúncios públicos na Biblioteca de Anúncios da Meta (`ads_archive`)."""
    active_bms = _resolve_active_bms(repo)
    if active_bms is not None:
        result = (meta_client or MetaAdsClient()).search_ad_library(
            active_bms,
            search_terms=search_terms,
            search_page_ids=search_page_ids,
            ad_reached_countries=ad_reached_countries,
            ad_type=ad_type,
            ad_active_status=ad_active_status,
            media_type=media_type,
            publisher_platforms=publisher_platforms,
            search_type=search_type,
            languages=languages,
            ad_delivery_date_min=ad_delivery_date_min,
            ad_delivery_date_max=ad_delivery_date_max,
            limit=limit,
            cursor=cursor,
        )
        logger.info(
            "[META AD LIBRARY] search_ad_library(terms=%r, pages=%r, bm=%s) -> %d anúncios",
            search_terms,
            search_page_ids,
            result.get("bm_name"),
            result["total"],
        )
        return result

    if (search_terms is None or not search_terms.strip()) and not search_page_ids:
        raise ValueError(
            "Informe search_terms ou search_page_ids para buscar na Biblioteca de Anúncios."
        )
    ads, validated_limit, next_cursor, has_more = _paginate_mock_items(
        [], limit=limit, cursor=cursor
    )
    return {
        "source": "mock",
        "ads": ads,
        "total": 0,
        "limit": validated_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


def list_campaigns(
    account_id: str,
    status: str | None = None,
    *,
    limit: int = DEFAULT_META_LIMIT,
    cursor: str | None = None,
    repo: AdminRepository | None = None,
    meta_client: MetaAdsClient | None = None,
) -> dict[str, Any]:
    """Lista campanhas de uma conta via Meta API ou mock."""
    active_bms = _resolve_active_bms(repo)
    if active_bms is not None:
        result = (meta_client or MetaAdsClient()).list_campaigns(
            active_bms,
            account_id=account_id,
            status=status,
            limit=limit,
            cursor=cursor,
        )
        logger.info(
            "[META API] list_campaigns(account_id=%s, status=%s, bm=%s) -> %d campanhas",
            result["account_id"],
            status,
            result.get("bm_name"),
            result["total"],
        )
        return result

    known_account_ids = {acc["id"] for acc in MOCK_AD_ACCOUNTS}
    if account_id not in known_account_ids:
        raise ValueError(
            f"Conta de anúncio inválida '{account_id}'. "
            f"Contas disponíveis: {sorted(known_account_ids)}"
        )

    normalized_status: str | None = None
    if status is not None:
        normalized_status = status.strip().upper()
        if normalized_status not in VALID_CAMPAIGN_STATUSES:
            raise ValueError(
                f"Status inválido '{status}'. "
                f"Valores aceitos: {', '.join(VALID_CAMPAIGN_STATUSES)}"
            )

    filtered_campaigns = [
        copy.deepcopy(campaign)
        for campaign in MOCK_CAMPAIGNS
        if campaign["account_id"] == account_id
        and (normalized_status is None or campaign["status"] == normalized_status)
    ]
    campaigns, validated_limit, next_cursor, has_more = _paginate_mock_items(
        filtered_campaigns, limit=limit, cursor=cursor
    )
    logger.info(
        "[MOCK] list_campaigns(account_id=%s, status=%s) -> %d campanhas",
        account_id,
        normalized_status,
        len(campaigns),
    )
    return {
        "account_id": account_id,
        "campaigns": campaigns,
        "total": len(campaigns),
        "limit": validated_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


def list_adsets(
    account_id: str | None = None,
    campaign_id: str | None = None,
    status: str | None = None,
    *,
    limit: int = DEFAULT_META_LIMIT,
    cursor: str | None = None,
    repo: AdminRepository | None = None,
    meta_client: MetaAdsClient | None = None,
) -> dict[str, Any]:
    """Lista conjuntos de anúncios (ad sets) de uma conta ou campanha."""
    active_bms = _resolve_active_bms(repo)
    if active_bms is not None:
        result = (meta_client or MetaAdsClient()).list_adsets(
            active_bms,
            account_id=account_id,
            campaign_id=campaign_id,
            status=status,
            limit=limit,
            cursor=cursor,
        )
        logger.info(
            "[META API] list_adsets(account_id=%s, campaign_id=%s, bm=%s) -> %d conjuntos",
            result.get("account_id"),
            result.get("campaign_id"),
            result.get("bm_name"),
            result["total"],
        )
        return result
    adsets, validated_limit, next_cursor, has_more = _paginate_mock_items(
        [], limit=limit, cursor=cursor
    )
    return {
        "account_id": account_id,
        "campaign_id": campaign_id,
        "adsets": adsets,
        "total": 0,
        "limit": validated_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


def list_ads(
    account_id: str | None = None,
    campaign_id: str | None = None,
    adset_id: str | None = None,
    status: str | None = None,
    *,
    limit: int = DEFAULT_META_LIMIT,
    cursor: str | None = None,
    repo: AdminRepository | None = None,
    meta_client: MetaAdsClient | None = None,
) -> dict[str, Any]:
    """Lista anúncios de uma conta, campanha ou conjunto via Meta API ou mock."""
    active_bms = _resolve_active_bms(repo)
    if active_bms is not None:
        result = (meta_client or MetaAdsClient()).list_ads(
            active_bms,
            account_id=account_id,
            campaign_id=campaign_id,
            adset_id=adset_id,
            status=status,
            limit=limit,
            cursor=cursor,
        )
        logger.info(
            "[META API] list_ads(account_id=%s, campaign_id=%s, adset_id=%s, bm=%s) -> %d anúncios",
            result.get("account_id"),
            result.get("campaign_id"),
            result.get("adset_id"),
            result.get("bm_name"),
            result["total"],
        )
        return result

    if not account_id and not campaign_id and not adset_id:
        raise ValueError(
            "Informe account_id, campaign_id ou adset_id para listar os anúncios."
        )

    normalized_status: str | None = None
    if status is not None:
        normalized_status = status.strip().upper()
        if normalized_status not in VALID_CAMPAIGN_STATUSES:
            raise ValueError(
                f"Status inválido '{status}'. "
                f"Valores aceitos: {', '.join(VALID_CAMPAIGN_STATUSES)}"
            )

    all_mock_ads = [
        {
            "id": f"ad_{camp['id']}",
            "name": f"Anúncio - {camp['name']}",
            "campaign_id": camp["id"],
            "account_id": camp["account_id"],
            "status": camp["status"],
        }
        for camp in MOCK_CAMPAIGNS
        if (account_id is None or camp["account_id"] == account_id)
        and (campaign_id is None or camp["id"] == campaign_id)
        and (normalized_status is None or camp["status"] == normalized_status)
    ]
    mock_ads, validated_limit, next_cursor, has_more = _paginate_mock_items(
        all_mock_ads, limit=limit, cursor=cursor
    )
    return {
        "account_id": account_id,
        "campaign_id": campaign_id,
        "adset_id": adset_id,
        "ads": mock_ads,
        "total": len(mock_ads),
        "limit": validated_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


def get_campaign_insights(
    campaign_id: str,
    date_preset: str = "last_7d",
    *,
    repo: AdminRepository | None = None,
    meta_client: MetaAdsClient | None = None,
) -> dict[str, Any]:
    """Retorna métricas de desempenho de uma campanha via Meta API ou mock."""
    active_bms = _resolve_active_bms(repo)
    if active_bms is not None:
        result = (meta_client or MetaAdsClient()).get_campaign_insights(
            active_bms, campaign_id=campaign_id, date_preset=date_preset
        )
        logger.info(
            "[META API] get_campaign_insights(campaign_id=%s, date_preset=%s, bm=%s)",
            campaign_id,
            result["date_preset"],
            result.get("bm_name"),
        )
        return result

    campaign = next(
        (item for item in MOCK_CAMPAIGNS if item["id"] == campaign_id), None
    )
    if campaign is None:
        known_campaign_ids = sorted(item["id"] for item in MOCK_CAMPAIGNS)
        raise ValueError(
            f"Campanha inválida '{campaign_id}'. "
            f"Campanhas disponíveis: {known_campaign_ids}"
        )

    normalized_preset = date_preset.strip().lower()
    if normalized_preset not in VALID_DATE_PRESETS:
        raise ValueError(
            f"Período inválido '{date_preset}'. "
            f"Valores aceitos: {', '.join(VALID_DATE_PRESETS)}"
        )

    metrics = copy.deepcopy(MOCK_INSIGHTS[campaign_id][normalized_preset])
    logger.info(
        "[MOCK] get_campaign_insights(campaign_id=%s, date_preset=%s) -> spend_brl=%.2f",
        campaign_id,
        normalized_preset,
        metrics["spend_brl"],
    )
    return {
        "campaign_id": campaign_id,
        "campaign_name": campaign["name"],
        "date_preset": normalized_preset,
        "metrics": metrics,
    }


def get_insights(
    object_id: str,
    level: str = "ad",
    date_preset: str = "last_7d",
    time_increment: str | None = None,
    *,
    limit: int = DEFAULT_META_LIMIT,
    cursor: str | None = None,
    repo: AdminRepository | None = None,
    meta_client: MetaAdsClient | None = None,
) -> dict[str, Any]:
    """Retorna insights com CPC, CPA, CPL, CTR e ROAS para conta, campanha, conjunto ou anúncio."""
    active_bms = _resolve_active_bms(repo)
    if active_bms is not None:
        result = (meta_client or MetaAdsClient()).get_insights(
            active_bms,
            object_id=object_id,
            level=level,
            date_preset=date_preset,
            time_increment=time_increment,
            limit=limit,
            cursor=cursor,
        )
        logger.info(
            "[META API] get_insights(object_id=%s, level=%s, date_preset=%s, bm=%s) -> %d linhas",
            object_id,
            result["level"],
            result["date_preset"],
            result.get("bm_name"),
            result["total"],
        )
        return result

    insights, validated_limit, next_cursor, has_more = _paginate_mock_items(
        [], limit=limit, cursor=cursor
    )
    return {
        "object_id": object_id,
        "level": level,
        "date_preset": date_preset,
        "insights": insights,
        "total": 0,
        "limit": validated_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


def update_status(
    object_id: str,
    status: str,
    *,
    repo: AdminRepository | None = None,
    write_client: MetaAdsWriteClient | None = None,
) -> dict[str, Any]:
    bms = _require_write_bms(repo)
    result = (write_client or MetaAdsWriteClient()).update_status(
        bms, object_id=object_id, status=status
    )
    logger.info(
        "[META API WRITE] update_status(object_id=%s, status=%s, bm=%s)",
        object_id,
        result["status"],
        result.get("bm_name"),
    )
    return result


def update_budget(
    object_id: str,
    daily_budget_brl: float | None = None,
    lifetime_budget_brl: float | None = None,
    *,
    repo: AdminRepository | None = None,
    write_client: MetaAdsWriteClient | None = None,
) -> dict[str, Any]:
    bms = _require_write_bms(repo)
    result = (write_client or MetaAdsWriteClient()).update_budget(
        bms,
        object_id=object_id,
        daily_budget_brl=daily_budget_brl,
        lifetime_budget_brl=lifetime_budget_brl,
    )
    logger.info(
        "[META API WRITE] update_budget(object_id=%s, bm=%s)",
        object_id,
        result.get("bm_name"),
    )
    return result


def create_campaign(
    account_id: str,
    name: str,
    objective: str = "OUTCOME_SALES",
    status: str = "PAUSED",
    daily_budget_brl: float | None = None,
    lifetime_budget_brl: float | None = None,
    bid_strategy: str | None = None,
    special_ad_categories: list[str] | None = None,
    *,
    repo: AdminRepository | None = None,
    write_client: MetaAdsWriteClient | None = None,
) -> dict[str, Any]:
    bms = _require_write_bms(repo)
    result = (write_client or MetaAdsWriteClient()).create_campaign(
        bms,
        account_id=account_id,
        name=name,
        objective=objective,
        status=status,
        daily_budget_brl=daily_budget_brl,
        lifetime_budget_brl=lifetime_budget_brl,
        bid_strategy=bid_strategy,
        special_ad_categories=special_ad_categories,
    )
    logger.info(
        "[META API WRITE] create_campaign(account_id=%s, campaign_id=%s, status=%s, bm=%s)",
        result["account_id"],
        result.get("campaign_id"),
        result["status"],
        result.get("bm_name"),
    )
    return result


def create_adset(
    account_id: str,
    campaign_id: str,
    name: str,
    daily_budget_brl: float | None = None,
    lifetime_budget_brl: float | None = None,
    optimization_goal: str = "OFFSITE_CONVERSIONS",
    billing_event: str = "IMPRESSIONS",
    bid_strategy: str | None = None,
    bid_amount_brl: float | None = None,
    countries: list[str] | None = None,
    age_min: int = 18,
    age_max: int = 65,
    genders: list[int] | None = None,
    pixel_id: str | None = None,
    custom_event_type: str | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    publisher_platforms: list[str] | None = None,
    facebook_positions: list[str] | None = None,
    instagram_positions: list[str] | None = None,
    audience_network_positions: list[str] | None = None,
    messenger_positions: list[str] | None = None,
    device_platforms: list[str] | None = None,
    status: str = "PAUSED",
    *,
    repo: AdminRepository | None = None,
    write_client: MetaAdsWriteClient | None = None,
) -> dict[str, Any]:
    bms = _require_write_bms(repo)
    result = (write_client or MetaAdsWriteClient()).create_adset(
        bms,
        account_id=account_id,
        campaign_id=campaign_id,
        name=name,
        daily_budget_brl=daily_budget_brl,
        lifetime_budget_brl=lifetime_budget_brl,
        optimization_goal=optimization_goal,
        billing_event=billing_event,
        bid_strategy=bid_strategy,
        bid_amount_brl=bid_amount_brl,
        countries=countries,
        age_min=age_min,
        age_max=age_max,
        genders=genders,
        pixel_id=pixel_id,
        custom_event_type=custom_event_type,
        start_time=start_time,
        end_time=end_time,
        publisher_platforms=publisher_platforms,
        facebook_positions=facebook_positions,
        instagram_positions=instagram_positions,
        audience_network_positions=audience_network_positions,
        messenger_positions=messenger_positions,
        device_platforms=device_platforms,
        status=status,
    )
    logger.info(
        "[META API WRITE] create_adset(account_id=%s, adset_id=%s, status=%s, bm=%s)",
        result["account_id"],
        result.get("adset_id"),
        result["status"],
        result.get("bm_name"),
    )
    return result


def upload_ad_image(
    account_id: str,
    image_url: str | None = None,
    image_base64: str | None = None,
    filename: str = "creative.jpg",
    *,
    repo: AdminRepository | None = None,
    write_client: MetaAdsWriteClient | None = None,
) -> dict[str, Any]:
    bms = _require_write_bms(repo)
    result = (write_client or MetaAdsWriteClient()).upload_ad_image(
        bms,
        account_id=account_id,
        image_url=image_url,
        image_base64=image_base64,
        filename=filename,
    )
    logger.info(
        "[META API WRITE] upload_ad_image(account_id=%s, image_hash=%s, bm=%s)",
        result["account_id"],
        result.get("image_hash"),
        result.get("bm_name"),
    )
    return result


def upload_ad_video(
    account_id: str,
    video_url: str,
    title: str | None = None,
    description: str | None = None,
    *,
    repo: AdminRepository | None = None,
    write_client: MetaAdsWriteClient | None = None,
) -> dict[str, Any]:
    bms = _require_write_bms(repo)
    result = (write_client or MetaAdsWriteClient()).upload_ad_video(
        bms,
        account_id=account_id,
        video_url=video_url,
        title=title,
        description=description,
    )
    logger.info(
        "[META API WRITE] upload_ad_video(account_id=%s, video_id=%s, bm=%s)",
        result["account_id"],
        result.get("video_id"),
        result.get("bm_name"),
    )
    return result


def create_ad_creative(
    account_id: str,
    name: str,
    page_id: str,
    message: str,
    link_url: str,
    headline: str | None = None,
    description: str | None = None,
    call_to_action: str = "LEARN_MORE",
    image_hash: str | None = None,
    image_url: str | None = None,
    video_id: str | None = None,
    instagram_actor_id: str | None = None,
    *,
    repo: AdminRepository | None = None,
    write_client: MetaAdsWriteClient | None = None,
) -> dict[str, Any]:
    bms = _require_write_bms(repo)
    result = (write_client or MetaAdsWriteClient()).create_ad_creative(
        bms,
        account_id=account_id,
        name=name,
        page_id=page_id,
        message=message,
        link_url=link_url,
        headline=headline,
        description=description,
        call_to_action=call_to_action,
        image_hash=image_hash,
        image_url=image_url,
        video_id=video_id,
        instagram_actor_id=instagram_actor_id,
    )
    logger.info(
        "[META API WRITE] create_ad_creative(account_id=%s, creative_id=%s, bm=%s)",
        result["account_id"],
        result.get("creative_id"),
        result.get("bm_name"),
    )
    return result


def create_ad(
    account_id: str,
    adset_id: str,
    creative_id: str,
    name: str,
    status: str = "PAUSED",
    *,
    repo: AdminRepository | None = None,
    write_client: MetaAdsWriteClient | None = None,
) -> dict[str, Any]:
    bms = _require_write_bms(repo)
    result = (write_client or MetaAdsWriteClient()).create_ad(
        bms,
        account_id=account_id,
        adset_id=adset_id,
        creative_id=creative_id,
        name=name,
        status=status,
    )
    logger.info(
        "[META API WRITE] create_ad(account_id=%s, ad_id=%s, status=%s, bm=%s)",
        result["account_id"],
        result.get("ad_id"),
        result["status"],
        result.get("bm_name"),
    )
    return result


def create_ab_test(
    business_id: str,
    name: str,
    start_time: int | str,
    end_time: int | str,
    cells: list[dict[str, Any]],
    *,
    study_type: str = "SPLIT_TEST",
    description: str | None = None,
    repo: AdminRepository | None = None,
    write_client: MetaAdsWriteClient | None = None,
) -> dict[str, Any]:
    bms = _require_write_bms(repo)
    result = (write_client or MetaAdsWriteClient()).create_ab_test(
        bms,
        business_id=business_id,
        name=name,
        start_time=start_time,
        end_time=end_time,
        cells=cells,
        study_type=study_type,
        description=description,
    )
    logger.info(
        "[META API WRITE] create_ab_test(business_id=%s, study_id=%s, type=%s, bm=%s)",
        result["business_id"],
        result.get("study_id"),
        result["type"],
        result.get("bm_name"),
    )
    return result

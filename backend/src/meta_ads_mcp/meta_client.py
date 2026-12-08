"""Cliente HTTP de leitura e métricas para a Meta Marketing API (Graph API)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
import json
import re
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from meta_ads_mcp.meta_http import (
    DEFAULT_META_LIMIT,
    VALID_INSIGHT_LEVELS,
    VALID_INSIGHT_PRESETS,
    decode_multi_bm_cursor,
    default_http_get,
    encode_multi_bm_cursor,
    enrich_insight_row,
    extract_paging_info,
    normalize_account_id,
    parse_allowed_accounts,
    run_across_bms,
    validate_pagination_limit,
    validate_status,
)

VALID_AD_LIBRARY_TYPES: tuple[str, ...] = ("ALL", "POLITICAL_AND_ISSUE_ADS")
VALID_AD_LIBRARY_ACTIVE_STATUS: tuple[str, ...] = ("ACTIVE", "INACTIVE", "ALL")
VALID_AD_LIBRARY_MEDIA_TYPES: tuple[str, ...] = ("ALL", "IMAGE", "VIDEO", "MEME", "NONE")
VALID_AD_LIBRARY_SEARCH_TYPES: tuple[str, ...] = (
    "KEYWORD_UNORDERED",
    "KEYWORD_EXACT_PHRASE",
)
VALID_AD_LIBRARY_PLATFORMS: tuple[str, ...] = (
    "FACEBOOK",
    "INSTAGRAM",
    "AUDIENCE_NETWORK",
    "MESSENGER",
    "THREADS",
)
DEFAULT_AD_LIBRARY_FIELDS = (
    "id,page_id,page_name,ad_creation_time,ad_delivery_start_time,"
    "ad_delivery_stop_time,ad_creative_bodies,ad_creative_link_titles,"
    "ad_creative_link_descriptions,ad_creative_link_captions,"
    "publisher_platforms,languages,ad_snapshot_url"
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_ad_library_dt(value: Any) -> datetime | None:
    """Converte timestamp ISO da Ad Library em datetime com timezone."""
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if raw.endswith("+0000"):
        raw = f"{raw[:-5]}+00:00"
    elif raw.endswith("Z"):
        raw = f"{raw[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _compute_days_active(item: dict[str, Any]) -> int | None:
    """Calcula quantos dias o anúncio ficou ou está ativo na Biblioteca de Anúncios."""
    start_dt = _parse_ad_library_dt(item.get("ad_delivery_start_time"))
    if start_dt is None:
        return None
    stop_dt = _parse_ad_library_dt(item.get("ad_delivery_stop_time"))
    if stop_dt is None:
        try:
            tz = ZoneInfo("America/Sao_Paulo")
        except ZoneInfoNotFoundError:
            tz = timezone.utc
        stop_dt = datetime.now(tz)
    delta_days = (stop_dt.astimezone(timezone.utc) - start_dt.astimezone(timezone.utc)).days
    return max(0, delta_days)


def _validate_ad_library_enum(value: str, valid: tuple[str, ...], field_name: str) -> str:
    """Normaliza e valida parâmetros enumerados da Ad Library API."""
    normalized = value.strip().upper()
    if normalized not in valid:
        raise ValueError(f"{field_name} inválido. Valores aceitos: {', '.join(valid)}.")
    return normalized


class MetaAdsClient:
    """Cliente de leitura e insights para Meta Marketing API usando BMs ativas."""

    def __init__(
        self,
        api_version: str = "v22.0",
        timeout_seconds: float = 20.0,
        http_get: Callable[[str, str], dict[str, Any]] | None = None,
    ) -> None:
        self.api_version = api_version.strip() or "v22.0"
        self.timeout_seconds = timeout_seconds
        self._http_get = http_get or (
            lambda url, token: default_http_get(
                url, token, timeout_seconds=self.timeout_seconds
            )
        )

    def _graph_get(
        self, path: str, access_token: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        clean_path = path.lstrip("/")
        query = urlencode({k: v for k, v in params.items() if v is not None})
        url = f"https://graph.facebook.com/{self.api_version}/{clean_path}?{query}"
        return self._http_get(url, access_token)

    def _paginate_across_bms(
        self,
        bms: list[dict[str, Any]],
        *,
        limit: int,
        cursor: str | None,
        fetch_bm_page: Callable[
            [dict[str, Any], int, str | None], tuple[list[dict[str, Any]], str | None, bool]
        ],
    ) -> tuple[list[dict[str, Any]], int, str | None, bool]:
        """Pagina sequencialmente através de múltiplas BMs respeitando limit e cursor composto."""
        if not bms:
            raise ValueError("Nenhuma BM ativa encontrada no painel administrativo.")
        validated_limit = validate_pagination_limit(limit)
        start_bm_idx, start_after = decode_multi_bm_cursor(cursor)
        if cursor is not None and cursor.strip() and start_bm_idx >= len(bms):
            raise ValueError("Cursor de paginação inválido.")

        collected: list[dict[str, Any]] = []
        next_cursor: str | None = None
        has_more = False

        for bm_idx in range(start_bm_idx, len(bms)):
            bm = bms[bm_idx]
            after = start_after if bm_idx == start_bm_idx else None
            bm_next_after: str | None = None
            bm_has_more = False
            fetches = 0

            while len(collected) < validated_limit and fetches < 5:
                fetches += 1
                remaining = validated_limit - len(collected)
                page_items, bm_next_after, bm_has_more = fetch_bm_page(
                    bm, remaining, after
                )
                collected.extend(page_items[:remaining])
                if not bm_has_more or bm_next_after is None:
                    break
                after = bm_next_after

            if bm_has_more:
                has_more = True
                next_cursor = (
                    encode_multi_bm_cursor(bm_idx, bm_next_after)
                    if bm_next_after is not None
                    else None
                )
                break

            if bm_idx + 1 < len(bms) and len(collected) >= validated_limit:
                has_more = True
                next_cursor = encode_multi_bm_cursor(bm_idx + 1, None)
                break

        return collected, validated_limit, next_cursor, has_more

    def list_ad_accounts(
        self,
        bms: list[dict[str, Any]],
        *,
        limit: int = DEFAULT_META_LIMIT,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        def _fetch_bm(
            bm: dict[str, Any], remaining: int, after: str | None
        ) -> tuple[list[dict[str, Any]], str | None, bool]:
            params: dict[str, Any] = {
                "fields": "id,name,account_status,currency,timezone_name",
                "limit": remaining,
            }
            if after is not None:
                params["after"] = after
            data = self._graph_get("me/adaccounts", bm["access_token"], params)
            allowed = parse_allowed_accounts(bm.get("allowed_account_ids", ""))
            items: list[dict[str, Any]] = []
            for acc in data.get("data", []):
                acc_id = acc.get("id", "")
                if allowed and acc_id not in allowed:
                    continue
                items.append({**acc, "bm_id": bm["id"], "bm_name": bm["name"]})
            bm_next_after, bm_has_more = extract_paging_info(data)
            return items, bm_next_after, bm_has_more

        accounts, validated_limit, next_cursor, has_more = self._paginate_across_bms(
            bms, limit=limit, cursor=cursor, fetch_bm_page=_fetch_bm
        )
        return {
            "source": "meta_api",
            "accounts": accounts,
            "total": len(accounts),
            "limit": validated_limit,
            "next_cursor": next_cursor,
            "has_more": has_more,
        }

    def list_pages(
        self,
        bms: list[dict[str, Any]],
        *,
        limit: int = DEFAULT_META_LIMIT,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Lista Páginas do Facebook e contas do Instagram vinculadas às BMs ativas."""
        def _fetch_bm(
            bm: dict[str, Any], remaining: int, after: str | None
        ) -> tuple[list[dict[str, Any]], str | None, bool]:
            params: dict[str, Any] = {
                "fields": "id,name,instagram_business_account{id,username}",
                "limit": remaining,
            }
            if after is not None:
                params["after"] = after
            data = self._graph_get("me/accounts", bm["access_token"], params)
            items = [
                {**page, "bm_id": bm["id"], "bm_name": bm["name"]}
                for page in data.get("data", [])
            ]
            bm_next_after, bm_has_more = extract_paging_info(data)
            return items, bm_next_after, bm_has_more

        pages, validated_limit, next_cursor, has_more = self._paginate_across_bms(
            bms, limit=limit, cursor=cursor, fetch_bm_page=_fetch_bm
        )
        return {
            "source": "meta_api",
            "pages": pages,
            "total": len(pages),
            "limit": validated_limit,
            "next_cursor": next_cursor,
            "has_more": has_more,
        }

    def list_campaigns(
        self,
        bms: list[dict[str, Any]],
        account_id: str,
        status: str | None = None,
        *,
        limit: int = DEFAULT_META_LIMIT,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        normalized_account = normalize_account_id(account_id)
        normalized_status = validate_status(status)
        validated_limit = validate_pagination_limit(limit)
        cleaned_cursor = cursor.strip() if cursor is not None and cursor.strip() else None

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            params: dict[str, Any] = {
                "fields": "id,name,status,effective_status,objective,daily_budget,lifetime_budget",
                "limit": validated_limit,
            }
            if normalized_status is not None:
                params["effective_status"] = json.dumps([normalized_status])
            if cleaned_cursor is not None:
                params["after"] = cleaned_cursor

            data = self._graph_get(
                f"{normalized_account}/campaigns",
                bm["access_token"],
                params,
            )
            campaigns = data.get("data", [])
            if normalized_status is not None:
                campaigns = [
                    camp
                    for camp in campaigns
                    if str(camp.get("status", "")).upper() == normalized_status
                    or str(camp.get("effective_status", "")).upper() == normalized_status
                ]
            next_cursor, has_more = extract_paging_info(data)
            return {
                "source": "meta_api",
                "bm_name": bm["name"],
                "account_id": normalized_account,
                "campaigns": campaigns,
                "total": len(campaigns),
                "limit": validated_limit,
                "next_cursor": next_cursor,
                "has_more": has_more,
            }

        return run_across_bms(bms, normalized_account, _fetch)

    def list_adsets(
        self,
        bms: list[dict[str, Any]],
        account_id: str | None = None,
        campaign_id: str | None = None,
        status: str | None = None,
        *,
        limit: int = DEFAULT_META_LIMIT,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        normalized_account = (
            normalize_account_id(account_id)
            if account_id is not None and account_id.strip()
            else None
        )
        cleaned_campaign = (
            campaign_id.strip()
            if campaign_id is not None and campaign_id.strip()
            else None
        )
        if normalized_account is None and cleaned_campaign is None:
            raise ValueError("Informe account_id ou campaign_id para listar conjuntos.")

        normalized_status = validate_status(status)
        validated_limit = validate_pagination_limit(limit)
        cleaned_cursor = cursor.strip() if cursor is not None and cursor.strip() else None
        target_node = cleaned_campaign or normalized_account
        assert target_node is not None

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            params: dict[str, Any] = {
                "fields": (
                    "id,name,status,effective_status,campaign_id,"
                    "daily_budget,lifetime_budget,optimization_goal,billing_event,bid_strategy"
                ),
                "limit": validated_limit,
            }
            if normalized_status is not None:
                params["effective_status"] = json.dumps([normalized_status])
            if cleaned_cursor is not None:
                params["after"] = cleaned_cursor

            data = self._graph_get(
                f"{target_node}/adsets",
                bm["access_token"],
                params,
            )
            adsets = data.get("data", [])
            if normalized_status is not None:
                adsets = [
                    adset
                    for adset in adsets
                    if str(adset.get("status", "")).upper() == normalized_status
                    or str(adset.get("effective_status", "")).upper() == normalized_status
                ]
            next_cursor, has_more = extract_paging_info(data)
            return {
                "source": "meta_api",
                "bm_name": bm["name"],
                "account_id": normalized_account,
                "campaign_id": cleaned_campaign,
                "adsets": adsets,
                "total": len(adsets),
                "limit": validated_limit,
                "next_cursor": next_cursor,
                "has_more": has_more,
            }

        return run_across_bms(bms, normalized_account, _fetch)

    def list_ads(
        self,
        bms: list[dict[str, Any]],
        account_id: str | None = None,
        campaign_id: str | None = None,
        adset_id: str | None = None,
        status: str | None = None,
        *,
        limit: int = DEFAULT_META_LIMIT,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        normalized_account = (
            normalize_account_id(account_id)
            if account_id is not None and account_id.strip()
            else None
        )
        cleaned_campaign = (
            campaign_id.strip()
            if campaign_id is not None and campaign_id.strip()
            else None
        )
        cleaned_adset = (
            adset_id.strip()
            if adset_id is not None and adset_id.strip()
            else None
        )
        if (
            normalized_account is None
            and cleaned_campaign is None
            and cleaned_adset is None
        ):
            raise ValueError(
                "Informe account_id, campaign_id ou adset_id para listar os anúncios."
            )

        normalized_status = validate_status(status)
        validated_limit = validate_pagination_limit(limit)
        cleaned_cursor = cursor.strip() if cursor is not None and cursor.strip() else None
        target_node = cleaned_adset or cleaned_campaign or normalized_account
        assert target_node is not None

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            params: dict[str, Any] = {
                "fields": "id,name,status,effective_status,campaign_id,adset_id,created_time",
                "limit": validated_limit,
            }
            if normalized_status is not None:
                params["effective_status"] = json.dumps([normalized_status])
            if cleaned_cursor is not None:
                params["after"] = cleaned_cursor

            data = self._graph_get(
                f"{target_node}/ads",
                bm["access_token"],
                params,
            )
            ads = data.get("data", [])
            if normalized_status is not None:
                ads = [
                    ad
                    for ad in ads
                    if str(ad.get("status", "")).upper() == normalized_status
                    or str(ad.get("effective_status", "")).upper() == normalized_status
                ]
            next_cursor, has_more = extract_paging_info(data)
            return {
                "source": "meta_api",
                "bm_name": bm["name"],
                "account_id": normalized_account,
                "campaign_id": cleaned_campaign,
                "adset_id": cleaned_adset,
                "ads": ads,
                "total": len(ads),
                "limit": validated_limit,
                "next_cursor": next_cursor,
                "has_more": has_more,
            }

        return run_across_bms(bms, normalized_account, _fetch)

    def get_insights(
        self,
        bms: list[dict[str, Any]],
        object_id: str,
        level: str = "ad",
        date_preset: str = "last_7d",
        time_increment: str | None = None,
        *,
        limit: int = DEFAULT_META_LIMIT,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Consulta métricas com CPC, CPA, CPL, CTR e ROAS por conta, campanha, conjunto ou anúncio."""
        cleaned_object = object_id.strip()
        if not cleaned_object:
            raise ValueError("object_id não pode ser vazio.")

        normalized_level = level.strip().lower()
        if normalized_level not in VALID_INSIGHT_LEVELS:
            raise ValueError(
                f"Nível inválido '{level}'. Valores aceitos: {', '.join(VALID_INSIGHT_LEVELS)}"
            )

        normalized_preset = date_preset.strip().lower()
        if normalized_preset not in VALID_INSIGHT_PRESETS:
            raise ValueError(
                f"Período inválido '{date_preset}'. Valores aceitos: {', '.join(VALID_INSIGHT_PRESETS)}"
            )

        validated_limit = validate_pagination_limit(limit)
        cleaned_cursor = cursor.strip() if cursor is not None and cursor.strip() else None
        account_filter = (
            cleaned_object if cleaned_object.startswith("act_") else None
        )

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            params: dict[str, Any] = {
                "level": normalized_level,
                "date_preset": normalized_preset,
                "fields": (
                    "campaign_id,campaign_name,adset_id,adset_name,ad_id,ad_name,"
                    "impressions,reach,frequency,clicks,ctr,cpc,cpm,spend,"
                    "actions,action_values,cost_per_action_type,purchase_roas"
                ),
                "limit": validated_limit,
            }
            if time_increment is not None and time_increment.strip():
                params["time_increment"] = time_increment.strip()
            if cleaned_cursor is not None:
                params["after"] = cleaned_cursor

            data = self._graph_get(
                f"{cleaned_object}/insights",
                bm["access_token"],
                params,
            )
            rows = [enrich_insight_row(row) for row in data.get("data", [])]
            next_cursor, has_more = extract_paging_info(data)
            return {
                "source": "meta_api",
                "bm_name": bm["name"],
                "object_id": cleaned_object,
                "level": normalized_level,
                "date_preset": normalized_preset,
                "insights": rows,
                "total": len(rows),
                "limit": validated_limit,
                "next_cursor": next_cursor,
                "has_more": has_more,
            }

        return run_across_bms(bms, account_filter, _fetch)

    def get_campaign_insights(
        self,
        bms: list[dict[str, Any]],
        campaign_id: str,
        date_preset: str = "last_7d",
    ) -> dict[str, Any]:
        result = self.get_insights(
            bms,
            object_id=campaign_id,
            level="campaign",
            date_preset=date_preset,
            limit=1,
        )
        rows = result["insights"]
        return {
            "source": "meta_api",
            "bm_name": result["bm_name"],
            "campaign_id": result["object_id"],
            "date_preset": result["date_preset"],
            "metrics": rows[0] if rows else {},
        }

    def list_ad_videos(
        self,
        bms: list[dict[str, Any]],
        account_id: str,
        *,
        limit: int = DEFAULT_META_LIMIT,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Lista vídeos da biblioteca da conta de anúncios com paginação por cursor."""
        normalized_account = normalize_account_id(account_id)
        validated_limit = validate_pagination_limit(limit)
        cleaned_cursor = cursor.strip() if cursor is not None and cursor.strip() else None

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            params: dict[str, Any] = {
                "fields": "id,title,description,length,status,created_time,updated_time,picture,permalink_url,source",
                "limit": validated_limit,
            }
            if cleaned_cursor is not None:
                params["after"] = cleaned_cursor
            data = self._graph_get(
                f"{normalized_account}/advideos",
                bm["access_token"],
                params,
            )
            videos = data.get("data", [])
            next_cursor, has_more = extract_paging_info(data)
            return {
                "source": "meta_api",
                "bm_name": bm["name"],
                "account_id": normalized_account,
                "videos": videos,
                "total": len(videos),
                "limit": validated_limit,
                "next_cursor": next_cursor,
                "has_more": has_more,
            }

        return run_across_bms(bms, normalized_account, _fetch)

    def list_businesses(
        self,
        bms: list[dict[str, Any]],
        *,
        limit: int = DEFAULT_META_LIMIT,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Lista Business Managers acessíveis pelos tokens configurados com paginação por cursor."""
        def _fetch_bm(
            bm: dict[str, Any], remaining: int, after: str | None
        ) -> tuple[list[dict[str, Any]], str | None, bool]:
            params: dict[str, Any] = {
                "fields": "id,name,verification_status,created_time",
                "limit": remaining,
            }
            if after is not None:
                params["after"] = after
            data = self._graph_get("me/businesses", bm["access_token"], params)
            items = [
                {**biz, "bm_id": bm["id"], "bm_name": bm["name"]}
                for biz in data.get("data", [])
            ]
            bm_next_after, bm_has_more = extract_paging_info(data)
            return items, bm_next_after, bm_has_more

        businesses, validated_limit, next_cursor, has_more = self._paginate_across_bms(
            bms, limit=limit, cursor=cursor, fetch_bm_page=_fetch_bm
        )
        return {
            "source": "meta_api",
            "businesses": businesses,
            "total": len(businesses),
            "limit": validated_limit,
            "next_cursor": next_cursor,
            "has_more": has_more,
        }

    def list_ab_tests(
        self,
        bms: list[dict[str, Any]],
        business_id: str,
        *,
        limit: int = DEFAULT_META_LIMIT,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Lista Experimentos A/B (Ad Studies) de um Business Manager."""
        cleaned_business = business_id.strip()
        if not cleaned_business:
            raise ValueError("business_id não pode ser vazio.")
        validated_limit = validate_pagination_limit(limit)
        cleaned_cursor = cursor.strip() if cursor is not None and cursor.strip() else None

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            params: dict[str, Any] = {
                "fields": (
                    "id,name,description,type,start_time,end_time,"
                    "observation_end_time,created_time,updated_time,"
                    "cells{id,name,treatment_percentage,campaigns,adsets}"
                ),
                "limit": validated_limit,
            }
            if cleaned_cursor is not None:
                params["after"] = cleaned_cursor
            data = self._graph_get(
                f"{cleaned_business}/ad_studies",
                bm["access_token"],
                params,
            )
            studies = data.get("data", [])
            next_cursor, has_more = extract_paging_info(data)
            return {
                "source": "meta_api",
                "bm_name": bm["name"],
                "business_id": cleaned_business,
                "studies": studies,
                "total": len(studies),
                "limit": validated_limit,
                "next_cursor": next_cursor,
                "has_more": has_more,
            }

        return run_across_bms(bms, None, _fetch)

    def search_ad_library(
        self,
        bms: list[dict[str, Any]],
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
    ) -> dict[str, Any]:
        """Busca anúncios públicos na Biblioteca de Anúncios da Meta (`GET /ads_archive`)."""
        cleaned_terms = search_terms.strip() if search_terms is not None and search_terms.strip() else None
        cleaned_page_ids = [
            pid.strip() for pid in (search_page_ids or []) if isinstance(pid, str) and pid.strip()
        ]
        if len(cleaned_page_ids) > 10:
            raise ValueError("search_page_ids aceita no máximo 10 IDs de página por busca.")
        if cleaned_terms is None and not cleaned_page_ids:
            raise ValueError(
                "Informe search_terms ou search_page_ids para buscar na Biblioteca de Anúncios."
            )

        countries = [
            c.strip().upper()
            for c in (ad_reached_countries if ad_reached_countries is not None else ["BR"])
            if isinstance(c, str) and c.strip()
        ]
        if not countries:
            raise ValueError("ad_reached_countries deve conter ao menos um código de país (ex: ['BR']).")

        norm_ad_type = _validate_ad_library_enum(ad_type, VALID_AD_LIBRARY_TYPES, "ad_type")
        norm_status = _validate_ad_library_enum(
            ad_active_status, VALID_AD_LIBRARY_ACTIVE_STATUS, "ad_active_status"
        )
        norm_media = _validate_ad_library_enum(media_type, VALID_AD_LIBRARY_MEDIA_TYPES, "media_type")
        norm_search_type = _validate_ad_library_enum(
            search_type, VALID_AD_LIBRARY_SEARCH_TYPES, "search_type"
        )

        norm_platforms: list[str] | None = None
        if publisher_platforms is not None:
            norm_platforms = [
                _validate_ad_library_enum(p, VALID_AD_LIBRARY_PLATFORMS, "publisher_platforms")
                for p in publisher_platforms
                if isinstance(p, str) and p.strip()
            ]
            if not norm_platforms:
                norm_platforms = None

        norm_languages: list[str] | None = None
        if languages is not None:
            norm_languages = [
                lang.strip().lower()
                for lang in languages
                if isinstance(lang, str) and lang.strip()
            ]
            if not norm_languages:
                norm_languages = None

        for label, date_val in (
            ("ad_delivery_date_min", ad_delivery_date_min),
            ("ad_delivery_date_max", ad_delivery_date_max),
        ):
            if date_val is not None and not _ISO_DATE_RE.match(date_val.strip()):
                raise ValueError(f"{label} deve estar no formato YYYY-MM-DD.")

        validated_limit = validate_pagination_limit(limit)
        cleaned_cursor = cursor.strip() if cursor is not None and cursor.strip() else None

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            params: dict[str, Any] = {
                "ad_reached_countries": json.dumps(countries),
                "ad_type": norm_ad_type,
                "ad_active_status": norm_status,
                "media_type": norm_media,
                "search_type": norm_search_type,
                "fields": DEFAULT_AD_LIBRARY_FIELDS,
                "limit": validated_limit,
            }
            if cleaned_terms is not None:
                params["search_terms"] = cleaned_terms
            if cleaned_page_ids:
                params["search_page_ids"] = json.dumps(cleaned_page_ids)
            if norm_platforms is not None:
                params["publisher_platforms"] = json.dumps(norm_platforms)
            if norm_languages is not None:
                params["languages"] = json.dumps(norm_languages)
            if ad_delivery_date_min is not None:
                params["ad_delivery_date_min"] = ad_delivery_date_min.strip()
            if ad_delivery_date_max is not None:
                params["ad_delivery_date_max"] = ad_delivery_date_max.strip()
            if cleaned_cursor is not None:
                params["after"] = cleaned_cursor

            data = self._graph_get("ads_archive", bm["access_token"], params)
            raw_ads = data.get("data", [])
            enriched_ads: list[dict[str, Any]] = []
            for item in raw_ads:
                if not isinstance(item, dict):
                    continue
                enriched = dict(item)
                enriched["days_active"] = _compute_days_active(enriched)
                enriched_ads.append(enriched)

            next_cursor, has_more = extract_paging_info(data)
            return {
                "source": "meta_ad_library_api",
                "bm_name": bm["name"],
                "ads": enriched_ads,
                "total": len(enriched_ads),
                "limit": validated_limit,
                "next_cursor": next_cursor,
                "has_more": has_more,
            }

        return run_across_bms(bms, None, _fetch)

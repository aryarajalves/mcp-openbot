"""Helpers HTTP compartilhados, normalização e enriquecimento de métricas da Meta API."""

from __future__ import annotations

import base64
from collections.abc import Callable
from datetime import datetime, timezone
import ipaddress
import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

DEFAULT_META_LIMIT = 20
MAX_META_LIMIT = 100
VALID_AD_STATUSES: tuple[str, ...] = ("ACTIVE", "PAUSED", "ARCHIVED")
VALID_INSIGHT_PRESETS: tuple[str, ...] = (
    "today",
    "yesterday",
    "last_7d",
    "last_14d",
    "last_30d",
    "this_month",
    "last_month",
    "maximum",
)
VALID_INSIGHT_LEVELS: tuple[str, ...] = ("account", "campaign", "adset", "ad")
VALID_CAMPAIGN_OBJECTIVES: tuple[str, ...] = (
    "OUTCOME_SALES",
    "OUTCOME_LEADS",
    "OUTCOME_TRAFFIC",
    "OUTCOME_AWARENESS",
    "OUTCOME_ENGAGEMENT",
    "OUTCOME_APP_PROMOTION",
)
VALID_BID_STRATEGIES: tuple[str, ...] = (
    "LOWEST_COST_WITHOUT_CAP",
    "LOWEST_COST_WITH_BID_CAP",
    "COST_CAP",
    "LOWEST_COST_WITH_MIN_ROAS",
)
BID_STRATEGIES_REQUIRING_BID_AMOUNT: tuple[str, ...] = (
    "LOWEST_COST_WITH_BID_CAP",
    "COST_CAP",
)
VALID_PUBLISHER_PLATFORMS: tuple[str, ...] = (
    "facebook",
    "instagram",
    "audience_network",
    "messenger",
)
VALID_FACEBOOK_POSITIONS: tuple[str, ...] = (
    "feed",
    "right_hand_column",
    "marketplace",
    "video_feeds",
    "story",
    "search",
    "instream_video",
    "facebook_reels",
    "facebook_reels_overlay",
    "profile_feed",
    "notification",
)
VALID_INSTAGRAM_POSITIONS: tuple[str, ...] = (
    "stream",
    "story",
    "explore",
    "explore_home",
    "reels",
    "profile_feed",
    "ig_search",
    "profile_reels",
)
VALID_AUDIENCE_NETWORK_POSITIONS: tuple[str, ...] = (
    "classic",
    "rewarded_video",
)
VALID_MESSENGER_POSITIONS: tuple[str, ...] = (
    "messenger_home",
    "sponsored_messages",
    "story",
)
VALID_DEVICE_PLATFORMS: tuple[str, ...] = ("mobile", "desktop")
VALID_AB_TEST_TYPES: tuple[str, ...] = ("SPLIT_TEST", "SPLIT_TEST_V2")
VALID_AB_TEST_ENTITY_KEYS: tuple[str, ...] = ("campaigns", "adsets", "ads")

_PURCHASE_ACTION_TYPES = (
    "purchase",
    "omni_purchase",
    "offsite_conversion.fb_pixel_purchase",
)
_LEAD_ACTION_TYPES = (
    "lead",
    "onsite_conversion.lead_grouped",
    "offsite_conversion.fb_pixel_lead",
)


def normalize_account_id(account_id: str) -> str:
    """Garante o prefixo 'act_' em IDs de conta de anúncio."""
    cleaned = account_id.strip()
    if not cleaned:
        raise ValueError("account_id não pode ser vazio.")
    return cleaned if cleaned.startswith("act_") else f"act_{cleaned}"


def parse_allowed_accounts(raw: str) -> set[str]:
    """Converte lista separada por vírgula de contas permitidas em conjunto normalizado."""
    if not raw or not raw.strip():
        return set()
    return {
        normalize_account_id(part)
        for part in raw.split(",")
        if part.strip()
    }


def validate_status(status: str | None) -> str | None:
    """Valida e normaliza status de campanha/conjunto/anúncio."""
    if status is None or not status.strip():
        return None
    normalized = status.strip().upper()
    if normalized not in VALID_AD_STATUSES:
        raise ValueError(
            f"Status inválido '{status}'. Valores aceitos: {', '.join(VALID_AD_STATUSES)}"
        )
    return normalized


def validate_bid_strategy(bid_strategy: str | None) -> str | None:
    """Valida e normaliza estratégia de lance (bid_strategy)."""
    if bid_strategy is None or not bid_strategy.strip():
        return None
    normalized = bid_strategy.strip().upper()
    if normalized not in VALID_BID_STRATEGIES:
        raise ValueError(
            f"bid_strategy inválida '{bid_strategy}'. "
            f"Valores aceitos: {', '.join(VALID_BID_STRATEGIES)}"
        )
    return normalized


def validate_string_list(
    values: list[str] | None,
    *,
    allowed: tuple[str, ...],
    field_name: str,
) -> list[str] | None:
    """Valida lista de strings contra whitelist preservando ordem sem duplicatas."""
    if values is None:
        return None
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in values:
        item = str(raw).strip().lower()
        if not item:
            continue
        if item not in allowed:
            raise ValueError(
                f"Valor inválido '{raw}' em {field_name}. Valores aceitos: {', '.join(allowed)}"
            )
        if item not in seen:
            seen.add(item)
            cleaned.append(item)
    if not cleaned:
        raise ValueError(f"{field_name} não pode ser uma lista vazia.")
    return cleaned


def validate_public_http_url(url: str, *, label: str = "URL") -> str:
    """Valida URL http(s) pública bloqueando endereços locais/privados (Anti-SSRF)."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    hostname = (parsed.hostname or "").strip().lower()
    if parsed.scheme not in ("http", "https") or not parsed.netloc or not hostname:
        raise ValueError(f"{label} inválida. Use http:// ou https://.")

    if (
        hostname == "localhost"
        or hostname.endswith(".localhost")
        or hostname.endswith(".local")
        or hostname.endswith(".internal")
    ):
        raise ValueError(
            f"{label} inválida: endereços locais ou privados não são permitidos."
        )

    try:
        ip_obj = ipaddress.ip_address(hostname)
    except ValueError:
        ip_obj = None

    if ip_obj is not None and (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
    ):
        raise ValueError(
            f"{label} inválida: endereços locais ou privados não são permitidos."
        )
    return cleaned


def parse_unix_timestamp(value: int | str, *, field_name: str) -> int:
    """Converte timestamp UNIX inteiro ou data ISO-8601 para timestamp UNIX em segundos."""
    if isinstance(value, bool):
        raise ValueError(
            f"{field_name} inválido. Informe timestamp UNIX inteiro ou data ISO-8601."
        )
    if isinstance(value, int):
        if value <= 0:
            raise ValueError(
                f"{field_name} inválido. Informe timestamp UNIX inteiro ou data ISO-8601."
            )
        return value
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(
                f"{field_name} inválido. Informe timestamp UNIX inteiro ou data ISO-8601."
            )
        if cleaned.isdigit():
            ts = int(cleaned)
            if ts <= 0:
                raise ValueError(
                    f"{field_name} inválido. Informe timestamp UNIX inteiro ou data ISO-8601."
                )
            return ts
        try:
            dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(
                f"{field_name} inválido. Informe timestamp UNIX inteiro ou data ISO-8601."
            ) from exc
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ts = int(dt.timestamp())
        if ts <= 0:
            raise ValueError(
                f"{field_name} inválido. Informe timestamp UNIX inteiro ou data ISO-8601."
            )
        return ts
    raise ValueError(
        f"{field_name} inválido. Informe timestamp UNIX inteiro ou data ISO-8601."
    )


def validate_ab_test_cells(cells: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Valida e normaliza as células de um Experimento A/B (Ad Study)."""
    if not isinstance(cells, list) or len(cells) < 2 or len(cells) > 150:
        raise ValueError(
            "cells deve conter entre 2 e 150 células para o Experimento A/B."
        )

    normalized: list[dict[str, Any]] = []
    expected_entity_key: str | None = None
    total_pct = 0.0

    for idx, cell in enumerate(cells):
        if not isinstance(cell, dict):
            raise ValueError(f"Célula {idx + 1} deve ser um objeto JSON.")
        cell_name = str(cell.get("name") or "").strip()
        if not cell_name:
            raise ValueError(f"Célula {idx + 1} deve possuir 'name' não vazio.")

        pct_raw = cell.get("treatment_percentage")
        if isinstance(pct_raw, bool) or not isinstance(pct_raw, (int, float)):
            raise ValueError(
                f"Célula '{cell_name}': treatment_percentage deve ser um número entre 0 e 100."
            )
        pct = float(pct_raw)
        if pct <= 0 or pct > 100:
            raise ValueError(
                f"Célula '{cell_name}': treatment_percentage deve ser maior que 0 e <= 100."
            )
        total_pct += pct

        present_keys = [
            key
            for key in VALID_AB_TEST_ENTITY_KEYS
            if cell.get(key) is not None
        ]
        if len(present_keys) != 1:
            raise ValueError(
                f"Célula '{cell_name}': informe exatamente uma lista dentre 'campaigns', 'adsets' ou 'ads'."
            )
        entity_key = present_keys[0]
        if expected_entity_key is None:
            expected_entity_key = entity_key
        elif entity_key != expected_entity_key:
            raise ValueError(
                "Todas as células do Experimento A/B devem usar o mesmo tipo de entidade (campaigns, adsets ou ads)."
            )

        raw_ids = cell[entity_key]
        if not isinstance(raw_ids, list) or not raw_ids or len(raw_ids) > 100:
            raise ValueError(
                f"Célula '{cell_name}': '{entity_key}' deve conter entre 1 e 100 IDs."
            )
        clean_ids: list[str] = []
        seen_ids: set[str] = set()
        for raw_id in raw_ids:
            cleaned_id = str(raw_id).strip()
            if not cleaned_id:
                raise ValueError(
                    f"Célula '{cell_name}': IDs em '{entity_key}' não podem ser vazios."
                )
            if cleaned_id not in seen_ids:
                seen_ids.add(cleaned_id)
                clean_ids.append(cleaned_id)

        normalized.append(
            {
                "name": cell_name,
                "treatment_percentage": int(pct) if pct.is_integer() else pct,
                entity_key: clean_ids,
            }
        )

    if total_pct > 100.0 + 1e-6:
        raise ValueError(
            "A soma de treatment_percentage entre as células não pode ultrapassar 100."
        )
    return normalized


def validate_pagination_limit(limit: int) -> int:
    """Valida o limite por página das tools MCP garantindo teto máximo de 100."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > MAX_META_LIMIT:
        raise ValueError(
            f"Parâmetro 'limit' deve ser um inteiro entre 1 e {MAX_META_LIMIT}."
        )
    return limit


def extract_paging_info(data: dict[str, Any]) -> tuple[str | None, bool]:
    """Extrai (next_cursor, has_more) do bloco paging da Meta Graph API."""
    paging = data.get("paging")
    if not isinstance(paging, dict):
        return None, False
    has_more = bool(paging.get("next"))
    cursors = paging.get("cursors")
    after = cursors.get("after") if isinstance(cursors, dict) else None
    if has_more and isinstance(after, str) and after.strip():
        return after.strip(), True
    return None, has_more


def encode_multi_bm_cursor(bm_index: int, after: str | None) -> str:
    """Codifica o estado de cursor composto (índice da BM + cursor da Graph API)."""
    payload = json.dumps(
        {"bm_index": bm_index, "after": after},
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_multi_bm_cursor(cursor: str | None) -> tuple[int, str | None]:
    """Decodifica um cursor composto de listagem multi-BM."""
    if cursor is None or not cursor.strip():
        return 0, None
    token = cursor.strip()
    padding = "=" * (-len(token) % 4)
    try:
        raw = base64.urlsafe_b64decode((token + padding).encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise ValueError("Cursor de paginação inválido.") from exc
    if not isinstance(data, dict):
        raise ValueError("Cursor de paginação inválido.")
    bm_index = data.get("bm_index")
    after = data.get("after")
    if (
        isinstance(bm_index, bool)
        or not isinstance(bm_index, int)
        or bm_index < 0
        or (after is not None and not isinstance(after, str))
    ):
        raise ValueError("Cursor de paginação inválido.")
    cleaned_after = after.strip() if isinstance(after, str) and after.strip() else None
    return bm_index, cleaned_after


def brl_to_cents(amount_brl: float) -> int:
    """Converte orçamento em reais (BRL) para centavos exigidos pela Meta API."""
    if amount_brl <= 0:
        raise ValueError("O orçamento deve ser maior que zero.")
    return int(round(amount_brl * 100))


def _parse_meta_http_error(exc: HTTPError) -> ValueError:
    raw_err = exc.read().decode("utf-8", errors="replace")
    try:
        err_json = json.loads(raw_err)
        meta_err = err_json.get("error", {})
        msg = meta_err.get("error_user_msg") or meta_err.get("message") or raw_err
        code = meta_err.get("code")
        subcode = meta_err.get("error_subcode")
        detail = f"Meta API erro HTTP {exc.code}"
        if code is not None:
            detail += f" (código {code}"
            if subcode is not None:
                detail += f"/{subcode}"
            detail += ")"
        return ValueError(f"{detail}: {msg}")
    except json.JSONDecodeError:
        return ValueError(f"Meta API erro HTTP {exc.code}: {raw_err}")


def default_http_get(
    url: str, access_token: str, timeout_seconds: float = 20.0
) -> dict[str, Any]:
    """Executa GET autenticado via Bearer header na Meta Graph API."""
    req = Request(
        url,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        },
        method="GET",
    )
    try:
        with urlopen(req, timeout=timeout_seconds) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            if isinstance(payload, dict):
                return payload
            raise ValueError("Resposta inesperada da Meta Marketing API.")
    except HTTPError as exc:
        raise _parse_meta_http_error(exc) from exc
    except URLError as exc:
        raise ValueError(
            f"Falha de rede ao consultar Meta Marketing API: {exc.reason}"
        ) from exc


def default_http_post(
    url: str,
    access_token: str,
    form_data: dict[str, Any],
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    """Executa POST form-urlencoded autenticado via Bearer header na Meta Graph API."""
    serialized: dict[str, str] = {}
    for key, value in form_data.items():
        if value is None:
            continue
        if isinstance(value, (dict, list)):
            serialized[key] = json.dumps(value, ensure_ascii=False)
        elif isinstance(value, bool):
            serialized[key] = "true" if value else "false"
        else:
            serialized[key] = str(value)

    encoded_body = urlencode(serialized).encode("utf-8")
    req = Request(
        url,
        data=encoded_body,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=timeout_seconds) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            if isinstance(payload, dict):
                return payload
            raise ValueError("Resposta inesperada da Meta Marketing API.")
    except HTTPError as exc:
        raise _parse_meta_http_error(exc) from exc
    except URLError as exc:
        raise ValueError(
            f"Falha de rede ao enviar dados para Meta Marketing API: {exc.reason}"
        ) from exc


def default_http_delete(
    url: str, access_token: str, timeout_seconds: float = 20.0
) -> dict[str, Any]:
    """Executa DELETE autenticado via Bearer header na Meta Graph API."""
    req = Request(
        url,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        },
        method="DELETE",
    )
    try:
        with urlopen(req, timeout=timeout_seconds) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            if isinstance(payload, dict):
                return payload
            raise ValueError("Resposta inesperada da Meta Marketing API.")
    except HTTPError as exc:
        raise _parse_meta_http_error(exc) from exc
    except URLError as exc:
        raise ValueError(
            f"Falha de rede ao remover recurso na Meta Marketing API: {exc.reason}"
        ) from exc


def default_fetch_url_bytes(
    url: str, max_bytes: int = 15_000_000, timeout_seconds: float = 20.0
) -> bytes:
    """Baixa bytes de uma imagem pública HTTP/HTTPS validando esquema e tamanho máximo."""
    cleaned_url = validate_public_http_url(url, label="URL da imagem")

    req = Request(cleaned_url, method="GET")
    try:
        with urlopen(req, timeout=timeout_seconds) as resp:
            data = resp.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise ValueError("Imagem excede o tamanho máximo permitido (15 MB).")
            if not data:
                raise ValueError("Imagem vazia retornada pela URL informada.")
            return data
    except URLError as exc:
        raise ValueError(f"Não foi possível baixar a imagem: {exc.reason}") from exc


def candidate_bms_for_account(
    bms: list[dict[str, Any]], normalized_account_id: str | None
) -> list[dict[str, Any]]:
    """Filtra BMs ativas elegíveis para acessar uma conta específica."""
    if not bms:
        raise ValueError("Nenhuma BM ativa encontrada no painel administrativo.")
    if normalized_account_id is None:
        return bms
    eligible = [
        bm
        for bm in bms
        if not parse_allowed_accounts(bm.get("allowed_account_ids", ""))
        or normalized_account_id
        in parse_allowed_accounts(bm.get("allowed_account_ids", ""))
    ]
    if not eligible:
        raise ValueError(
            f"A conta '{normalized_account_id}' não está autorizada em nenhuma BM ativa."
        )
    return eligible


def run_across_bms(
    bms: list[dict[str, Any]],
    normalized_account_id: str | None,
    action: Callable[[dict[str, Any]], dict[str, Any]],
) -> dict[str, Any]:
    """Executa uma operação tentando as BMs elegíveis em ordem até obter sucesso."""
    candidates = candidate_bms_for_account(bms, normalized_account_id)
    last_error: ValueError | None = None
    for bm in candidates:
        try:
            return action(bm)
        except ValueError as exc:
            last_error = exc
    assert last_error is not None
    raise last_error


def _to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> int | None:
    num = _to_float(value)
    return int(round(num)) if num is not None else None


def _pick_metric_by_priority(
    items: Any, priority_types: tuple[str, ...]
) -> float | None:
    if not isinstance(items, list):
        return None
    by_type: dict[str, float] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        action_type = str(item.get("action_type") or "")
        val = _to_float(item.get("value"))
        if action_type and val is not None:
            by_type[action_type] = val
    for target_type in priority_types:
        if target_type in by_type:
            return by_type[target_type]
    return None


def enrich_insight_row(row: dict[str, Any]) -> dict[str, Any]:
    """Adiciona bloco 'summary' com spend, CTR, CPC, CPM, compras, CPA, leads, CPL e ROAS."""
    spend = _to_float(row.get("spend")) or 0.0
    impressions = _to_int(row.get("impressions")) or 0
    clicks = _to_int(row.get("clicks")) or 0
    ctr = _to_float(row.get("ctr"))
    cpc = _to_float(row.get("cpc"))
    cpm = _to_float(row.get("cpm"))

    purchases_raw = _pick_metric_by_priority(
        row.get("actions"), _PURCHASE_ACTION_TYPES
    )
    purchases = int(round(purchases_raw)) if purchases_raw is not None else 0
    leads_raw = _pick_metric_by_priority(row.get("actions"), _LEAD_ACTION_TYPES)
    leads = int(round(leads_raw)) if leads_raw is not None else 0

    cpa_purchase = _pick_metric_by_priority(
        row.get("cost_per_action_type"), _PURCHASE_ACTION_TYPES
    )
    if cpa_purchase is None and purchases > 0:
        cpa_purchase = round(spend / purchases, 2)

    cpl_lead = _pick_metric_by_priority(
        row.get("cost_per_action_type"), _LEAD_ACTION_TYPES
    )
    if cpl_lead is None and leads > 0:
        cpl_lead = round(spend / leads, 2)

    roas = _pick_metric_by_priority(
        row.get("purchase_roas"),
        ("omni_purchase", "purchase", "offsite_conversion.fb_pixel_purchase"),
    )
    if roas is None and isinstance(row.get("purchase_roas"), list) and row["purchase_roas"]:
        first_roas = row["purchase_roas"][0]
        if isinstance(first_roas, dict):
            roas = _to_float(first_roas.get("value"))

    return {
        **row,
        "summary": {
            "spend_brl": round(spend, 2),
            "impressions": impressions,
            "clicks": clicks,
            "ctr_percent": round(ctr, 2) if ctr is not None else None,
            "cpc_brl": round(cpc, 2) if cpc is not None else None,
            "cpm_brl": round(cpm, 2) if cpm is not None else None,
            "purchases": purchases,
            "cpa_purchase_brl": round(cpa_purchase, 2) if cpa_purchase is not None else None,
            "leads": leads,
            "cpl_lead_brl": round(cpl_lead, 2) if cpl_lead is not None else None,
            "roas": round(roas, 2) if roas is not None else None,
        },
    }

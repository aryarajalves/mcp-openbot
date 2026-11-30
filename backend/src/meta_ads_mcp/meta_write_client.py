"""Cliente HTTP de escrita e criação de campanhas, conjuntos, criativos e anúncios."""

from __future__ import annotations

import base64
from collections.abc import Callable
from typing import Any

from meta_ads_mcp.meta_http import (
    BID_STRATEGIES_REQUIRING_BID_AMOUNT,
    VALID_AB_TEST_TYPES,
    VALID_AUDIENCE_NETWORK_POSITIONS,
    VALID_CAMPAIGN_OBJECTIVES,
    VALID_DEVICE_PLATFORMS,
    VALID_FACEBOOK_POSITIONS,
    VALID_INSTAGRAM_POSITIONS,
    VALID_MESSENGER_POSITIONS,
    VALID_PUBLISHER_PLATFORMS,
    brl_to_cents,
    default_fetch_url_bytes,
    default_http_post,
    normalize_account_id,
    parse_unix_timestamp,
    run_across_bms,
    validate_ab_test_cells,
    validate_bid_strategy,
    validate_public_http_url,
    validate_status,
    validate_string_list,
)


class MetaAdsWriteClient:
    """Cliente de escrita na Meta Marketing API usando BMs ativas."""

    def __init__(
        self,
        api_version: str = "v22.0",
        timeout_seconds: float = 30.0,
        http_post: Callable[[str, str, dict[str, Any]], dict[str, Any]] | None = None,
        fetch_url_bytes: Callable[[str], bytes] | None = None,
    ) -> None:
        self.api_version = api_version.strip() or "v22.0"
        self.timeout_seconds = timeout_seconds
        self._http_post = http_post or (
            lambda url, token, data: default_http_post(
                url, token, data, timeout_seconds=self.timeout_seconds
            )
        )
        self._fetch_url_bytes = fetch_url_bytes or default_fetch_url_bytes

    def _graph_post(
        self, path: str, access_token: str, form_data: dict[str, Any]
    ) -> dict[str, Any]:
        clean_path = path.lstrip("/")
        url = f"https://graph.facebook.com/{self.api_version}/{clean_path}"
        return self._http_post(url, access_token, form_data)

    def update_status(
        self, bms: list[dict[str, Any]], object_id: str, status: str
    ) -> dict[str, Any]:
        cleaned_id = object_id.strip()
        if not cleaned_id:
            raise ValueError("object_id não pode ser vazio.")
        normalized_status = validate_status(status)
        if normalized_status is None:
            raise ValueError("status não pode ser vazio.")

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            res = self._graph_post(
                cleaned_id,
                bm["access_token"],
                {"status": normalized_status},
            )
            return {
                "source": "meta_api",
                "bm_name": bm["name"],
                "object_id": cleaned_id,
                "status": normalized_status,
                "success": bool(res.get("success", True)),
            }

        return run_across_bms(bms, None, _post)

    def update_budget(
        self,
        bms: list[dict[str, Any]],
        object_id: str,
        daily_budget_brl: float | None = None,
        lifetime_budget_brl: float | None = None,
    ) -> dict[str, Any]:
        cleaned_id = object_id.strip()
        if not cleaned_id:
            raise ValueError("object_id não pode ser vazio.")
        if (daily_budget_brl is None) == (lifetime_budget_brl is None):
            raise ValueError(
                "Informe exatamente um orçamento: daily_budget_brl ou lifetime_budget_brl."
            )

        payload: dict[str, Any] = {}
        if daily_budget_brl is not None:
            payload["daily_budget"] = brl_to_cents(daily_budget_brl)
        if lifetime_budget_brl is not None:
            payload["lifetime_budget"] = brl_to_cents(lifetime_budget_brl)

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            res = self._graph_post(cleaned_id, bm["access_token"], payload)
            return {
                "source": "meta_api",
                "bm_name": bm["name"],
                "object_id": cleaned_id,
                **payload,
                "success": bool(res.get("success", True)),
            }

        return run_across_bms(bms, None, _post)

    def _apply_placements_to_targeting(
        self,
        targeting: dict[str, Any],
        *,
        publisher_platforms: list[str] | None = None,
        facebook_positions: list[str] | None = None,
        instagram_positions: list[str] | None = None,
        audience_network_positions: list[str] | None = None,
        messenger_positions: list[str] | None = None,
        device_platforms: list[str] | None = None,
    ) -> None:
        """Valida e aplica posicionamentos manuais no objeto targeting da Meta API."""
        platforms = validate_string_list(
            publisher_platforms,
            allowed=VALID_PUBLISHER_PLATFORMS,
            field_name="publisher_platforms",
        )
        position_map: dict[str, list[str] | None] = {
            "facebook": validate_string_list(
                facebook_positions,
                allowed=VALID_FACEBOOK_POSITIONS,
                field_name="facebook_positions",
            ),
            "instagram": validate_string_list(
                instagram_positions,
                allowed=VALID_INSTAGRAM_POSITIONS,
                field_name="instagram_positions",
            ),
            "audience_network": validate_string_list(
                audience_network_positions,
                allowed=VALID_AUDIENCE_NETWORK_POSITIONS,
                field_name="audience_network_positions",
            ),
            "messenger": validate_string_list(
                messenger_positions,
                allowed=VALID_MESSENGER_POSITIONS,
                field_name="messenger_positions",
            ),
        }
        devices = validate_string_list(
            device_platforms,
            allowed=VALID_DEVICE_PLATFORMS,
            field_name="device_platforms",
        )

        selected_with_positions = [
            plat for plat, pos in position_map.items() if pos is not None
        ]
        if platforms is None and selected_with_positions:
            platforms = selected_with_positions
        elif platforms is not None:
            for plat in selected_with_positions:
                if plat not in platforms:
                    raise ValueError(
                        f"Posições de '{plat}' informadas, mas '{plat}' não está em publisher_platforms."
                    )

        if platforms is not None:
            targeting["publisher_platforms"] = platforms
        for plat, field_key in (
            ("facebook", "facebook_positions"),
            ("instagram", "instagram_positions"),
            ("audience_network", "audience_network_positions"),
            ("messenger", "messenger_positions"),
        ):
            if position_map[plat] is not None:
                targeting[field_key] = position_map[plat]
        if devices is not None:
            targeting["device_platforms"] = devices

    def create_campaign(
        self,
        bms: list[dict[str, Any]],
        account_id: str,
        name: str,
        objective: str = "OUTCOME_SALES",
        status: str = "PAUSED",
        daily_budget_brl: float | None = None,
        lifetime_budget_brl: float | None = None,
        bid_strategy: str | None = None,
        special_ad_categories: list[str] | None = None,
    ) -> dict[str, Any]:
        normalized_account = normalize_account_id(account_id)
        cleaned_name = name.strip()
        if not cleaned_name:
            raise ValueError("name da campanha não pode ser vazio.")
        if daily_budget_brl is not None and lifetime_budget_brl is not None:
            raise ValueError(
                "Informe apenas um orçamento na campanha: daily_budget_brl ou lifetime_budget_brl."
            )

        normalized_objective = objective.strip().upper()
        if normalized_objective not in VALID_CAMPAIGN_OBJECTIVES:
            raise ValueError(
                f"Objetivo inválido '{objective}'. Valores aceitos: {', '.join(VALID_CAMPAIGN_OBJECTIVES)}"
            )
        normalized_status = validate_status(status) or "PAUSED"
        normalized_bid_strategy = validate_bid_strategy(bid_strategy)
        has_cbo_budget = (
            daily_budget_brl is not None or lifetime_budget_brl is not None
        )
        if has_cbo_budget and normalized_bid_strategy is None:
            normalized_bid_strategy = "LOWEST_COST_WITHOUT_CAP"

        form_data: dict[str, Any] = {
            "name": cleaned_name,
            "objective": normalized_objective,
            "status": normalized_status,
            "special_ad_categories": special_ad_categories or [],
        }
        if daily_budget_brl is not None:
            form_data["daily_budget"] = brl_to_cents(daily_budget_brl)
        if lifetime_budget_brl is not None:
            form_data["lifetime_budget"] = brl_to_cents(lifetime_budget_brl)
        if normalized_bid_strategy is not None:
            form_data["bid_strategy"] = normalized_bid_strategy

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            res = self._graph_post(
                f"{normalized_account}/campaigns", bm["access_token"], form_data
            )
            return {
                "source": "meta_api",
                "bm_name": bm["name"],
                "account_id": normalized_account,
                "campaign_id": res.get("id"),
                "name": cleaned_name,
                "objective": normalized_objective,
                "status": normalized_status,
                "bid_strategy": normalized_bid_strategy,
            }

        return run_across_bms(bms, normalized_account, _post)

    def create_adset(
        self,
        bms: list[dict[str, Any]],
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
    ) -> dict[str, Any]:
        normalized_account = normalize_account_id(account_id)
        cleaned_campaign = campaign_id.strip()
        cleaned_name = name.strip()
        if not cleaned_campaign:
            raise ValueError("campaign_id não pode ser vazio.")
        if not cleaned_name:
            raise ValueError("name do conjunto não pode ser vazio.")
        if daily_budget_brl is not None and lifetime_budget_brl is not None:
            raise ValueError(
                "Informe apenas um orçamento no conjunto: daily_budget_brl ou lifetime_budget_brl."
            )
        normalized_status = validate_status(status) or "PAUSED"
        normalized_bid_strategy = validate_bid_strategy(bid_strategy)
        has_adset_budget = (
            daily_budget_brl is not None or lifetime_budget_brl is not None
        )
        if normalized_bid_strategy is None:
            if bid_amount_brl is not None:
                normalized_bid_strategy = "LOWEST_COST_WITH_BID_CAP"
            elif has_adset_budget:
                normalized_bid_strategy = "LOWEST_COST_WITHOUT_CAP"

        if (
            normalized_bid_strategy in BID_STRATEGIES_REQUIRING_BID_AMOUNT
            and bid_amount_brl is None
        ):
            raise ValueError(
                "A estratégia de lance selecionada exige informar bid_amount_brl."
            )

        target_countries = [
            c.strip().upper() for c in (countries or ["BR"]) if c.strip()
        ]
        targeting: dict[str, Any] = {
            "geo_locations": {"countries": target_countries},
            "age_min": age_min,
            "age_max": age_max,
        }
        if genders:
            targeting["genders"] = genders
        self._apply_placements_to_targeting(
            targeting,
            publisher_platforms=publisher_platforms,
            facebook_positions=facebook_positions,
            instagram_positions=instagram_positions,
            audience_network_positions=audience_network_positions,
            messenger_positions=messenger_positions,
            device_platforms=device_platforms,
        )

        form_data: dict[str, Any] = {
            "name": cleaned_name,
            "campaign_id": cleaned_campaign,
            "optimization_goal": optimization_goal.strip().upper(),
            "billing_event": billing_event.strip().upper(),
            "targeting": targeting,
            "status": normalized_status,
        }
        if normalized_bid_strategy is not None:
            form_data["bid_strategy"] = normalized_bid_strategy
        if bid_amount_brl is not None:
            form_data["bid_amount"] = brl_to_cents(bid_amount_brl)
        if daily_budget_brl is not None:
            form_data["daily_budget"] = brl_to_cents(daily_budget_brl)
        if lifetime_budget_brl is not None:
            form_data["lifetime_budget"] = brl_to_cents(lifetime_budget_brl)
        if start_time and start_time.strip():
            form_data["start_time"] = start_time.strip()
        if end_time and end_time.strip():
            form_data["end_time"] = end_time.strip()

        if pixel_id and pixel_id.strip():
            promoted: dict[str, Any] = {"pixel_id": pixel_id.strip()}
            if custom_event_type and custom_event_type.strip():
                promoted["custom_event_type"] = custom_event_type.strip().upper()
            form_data["promoted_object"] = promoted

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            res = self._graph_post(
                f"{normalized_account}/adsets", bm["access_token"], form_data
            )
            return {
                "source": "meta_api",
                "bm_name": bm["name"],
                "account_id": normalized_account,
                "adset_id": res.get("id"),
                "campaign_id": cleaned_campaign,
                "name": cleaned_name,
                "status": normalized_status,
                "bid_strategy": normalized_bid_strategy,
                "bid_amount": form_data.get("bid_amount"),
                "targeting": targeting,
            }

        return run_across_bms(bms, normalized_account, _post)

    def upload_ad_image(
        self,
        bms: list[dict[str, Any]],
        account_id: str,
        image_url: str | None = None,
        image_base64: str | None = None,
        filename: str = "creative.jpg",
    ) -> dict[str, Any]:
        normalized_account = normalize_account_id(account_id)
        has_url = bool(image_url and image_url.strip())
        has_b64 = bool(image_base64 and image_base64.strip())
        if not has_url and not has_b64:
            raise ValueError("Informe image_url ou image_base64 para enviar a imagem.")

        if has_b64:
            raw_b64 = image_base64.strip()  # type: ignore[union-attr]
            if "," in raw_b64 and raw_b64.lower().startswith("data:"):
                raw_b64 = raw_b64.split(",", 1)[1]
            b64_payload = raw_b64
        else:
            img_bytes = self._fetch_url_bytes(image_url.strip())  # type: ignore[union-attr]
            b64_payload = base64.b64encode(img_bytes).decode("ascii")

        clean_name = filename.strip() or "creative.jpg"

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            res = self._graph_post(
                f"{normalized_account}/adimages",
                bm["access_token"],
                {"bytes": b64_payload, "name": clean_name},
            )
            images_map = res.get("images", {})
            first_info = next(iter(images_map.values()), {}) if isinstance(images_map, dict) else {}
            return {
                "source": "meta_api",
                "bm_name": bm["name"],
                "account_id": normalized_account,
                "name": clean_name,
                "image_hash": first_info.get("hash"),
                "url": first_info.get("url"),
            }

        return run_across_bms(bms, normalized_account, _post)

    def upload_ad_video(
        self,
        bms: list[dict[str, Any]],
        account_id: str,
        video_url: str,
        title: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        """Envia um vídeo via URL pública HTTP/HTTPS para a biblioteca da conta de anúncios."""
        normalized_account = normalize_account_id(account_id)
        cleaned_url = validate_public_http_url(video_url, label="URL do vídeo")
        cleaned_title = title.strip() if title and title.strip() else None
        cleaned_description = (
            description.strip() if description and description.strip() else None
        )

        form_data: dict[str, Any] = {"file_url": cleaned_url}
        if cleaned_title is not None:
            form_data["title"] = cleaned_title
        if cleaned_description is not None:
            form_data["description"] = cleaned_description

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            res = self._graph_post(
                f"{normalized_account}/advideos",
                bm["access_token"],
                form_data,
            )
            return {
                "source": "meta_api",
                "bm_name": bm["name"],
                "account_id": normalized_account,
                "video_id": res.get("id"),
                "title": cleaned_title,
                "file_url": cleaned_url,
            }

        return run_across_bms(bms, normalized_account, _post)

    def create_ad_creative(
        self,
        bms: list[dict[str, Any]],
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
    ) -> dict[str, Any]:
        normalized_account = normalize_account_id(account_id)
        cleaned_name = name.strip()
        cleaned_page = page_id.strip()
        cleaned_link = validate_public_http_url(link_url, label="link_url")
        cleaned_video_id = video_id.strip() if video_id and video_id.strip() else None
        cleaned_image_hash = (
            image_hash.strip() if image_hash and image_hash.strip() else None
        )
        cleaned_image_url = (
            validate_public_http_url(image_url, label="URL da imagem")
            if image_url and image_url.strip()
            else None
        )

        if not cleaned_name:
            raise ValueError("name do criativo não pode ser vazio.")
        if not cleaned_page:
            raise ValueError("page_id é obrigatório para criar o criativo.")

        cta_payload = {
            "type": call_to_action.strip().upper() or "LEARN_MORE",
            "value": {"link": cleaned_link},
        }
        story_spec: dict[str, Any] = {"page_id": cleaned_page}
        if cleaned_video_id is not None:
            if cleaned_image_hash is None and cleaned_image_url is None:
                raise ValueError(
                    "Para criar criativo de vídeo, informe também image_hash ou image_url como thumbnail (exigido pela Meta API)."
                )
            video_data: dict[str, Any] = {
                "video_id": cleaned_video_id,
                "message": message,
                "call_to_action": cta_payload,
            }
            if headline and headline.strip():
                video_data["title"] = headline.strip()
            if description and description.strip():
                video_data["link_description"] = description.strip()
            if cleaned_image_hash is not None:
                video_data["image_hash"] = cleaned_image_hash
            elif cleaned_image_url is not None:
                video_data["image_url"] = cleaned_image_url
            story_spec["video_data"] = video_data
        else:
            if cleaned_image_hash is None and cleaned_image_url is None:
                raise ValueError("Informe image_hash ou image_url para o criativo.")
            link_data: dict[str, Any] = {
                "message": message,
                "link": cleaned_link,
                "call_to_action": cta_payload,
            }
            if headline and headline.strip():
                link_data["name"] = headline.strip()
            if description and description.strip():
                link_data["description"] = description.strip()
            if cleaned_image_hash is not None:
                link_data["image_hash"] = cleaned_image_hash
            elif cleaned_image_url is not None:
                link_data["picture"] = cleaned_image_url
            story_spec["link_data"] = link_data

        if instagram_actor_id and instagram_actor_id.strip():
            story_spec["instagram_actor_id"] = instagram_actor_id.strip()

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            res = self._graph_post(
                f"{normalized_account}/adcreatives",
                bm["access_token"],
                {"name": cleaned_name, "object_story_spec": story_spec},
            )
            return {
                "source": "meta_api",
                "bm_name": bm["name"],
                "account_id": normalized_account,
                "creative_id": res.get("id"),
                "name": cleaned_name,
                "creative_type": "video" if cleaned_video_id is not None else "image",
                "video_id": cleaned_video_id,
            }

        return run_across_bms(bms, normalized_account, _post)

    def create_ad(
        self,
        bms: list[dict[str, Any]],
        account_id: str,
        adset_id: str,
        creative_id: str,
        name: str,
        status: str = "PAUSED",
    ) -> dict[str, Any]:
        normalized_account = normalize_account_id(account_id)
        cleaned_adset = adset_id.strip()
        cleaned_creative = creative_id.strip()
        cleaned_name = name.strip()
        if not cleaned_adset:
            raise ValueError("adset_id não pode ser vazio.")
        if not cleaned_creative:
            raise ValueError("creative_id não pode ser vazio.")
        if not cleaned_name:
            raise ValueError("name do anúncio não pode ser vazio.")
        normalized_status = validate_status(status) or "PAUSED"

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            res = self._graph_post(
                f"{normalized_account}/ads",
                bm["access_token"],
                {
                    "name": cleaned_name,
                    "adset_id": cleaned_adset,
                    "creative": {"creative_id": cleaned_creative},
                    "status": normalized_status,
                },
            )
            return {
                "source": "meta_api",
                "bm_name": bm["name"],
                "account_id": normalized_account,
                "ad_id": res.get("id"),
                "adset_id": cleaned_adset,
                "creative_id": cleaned_creative,
                "name": cleaned_name,
                "status": normalized_status,
            }

        return run_across_bms(bms, normalized_account, _post)

    def create_ab_test(
        self,
        bms: list[dict[str, Any]],
        business_id: str,
        name: str,
        start_time: int | str,
        end_time: int | str,
        cells: list[dict[str, Any]],
        *,
        study_type: str = "SPLIT_TEST",
        description: str | None = None,
    ) -> dict[str, Any]:
        """Cria um Experimento A/B oficial (Ad Study) com divisão aleatória de público."""
        cleaned_business = business_id.strip()
        cleaned_name = name.strip()
        if not cleaned_business:
            raise ValueError("business_id não pode ser vazio.")
        if not cleaned_name:
            raise ValueError("name do experimento A/B não pode ser vazio.")

        normalized_type = study_type.strip().upper()
        if normalized_type not in VALID_AB_TEST_TYPES:
            raise ValueError(
                f"type inválido '{study_type}'. Valores aceitos: {', '.join(VALID_AB_TEST_TYPES)}"
            )

        start_ts = parse_unix_timestamp(start_time, field_name="start_time")
        end_ts = parse_unix_timestamp(end_time, field_name="end_time")
        if end_ts <= start_ts:
            raise ValueError("end_time deve ser posterior a start_time.")

        normalized_cells = validate_ab_test_cells(cells)
        form_data: dict[str, Any] = {
            "name": cleaned_name,
            "type": normalized_type,
            "start_time": start_ts,
            "end_time": end_ts,
            "cells": normalized_cells,
        }
        if description is not None and description.strip():
            form_data["description"] = description.strip()

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            res = self._graph_post(
                f"{cleaned_business}/ad_studies",
                bm["access_token"],
                form_data,
            )
            return {
                "source": "meta_api",
                "bm_name": bm["name"],
                "business_id": cleaned_business,
                "study_id": res.get("id"),
                "name": cleaned_name,
                "type": normalized_type,
                "start_time": start_ts,
                "end_time": end_ts,
                "cells": normalized_cells,
            }

        return run_across_bms(bms, None, _post)

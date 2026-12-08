"""Operações de publicação (Imagem, Reel, Trial Reel, Carrossel e Story) no Instagram."""

from __future__ import annotations

import logging
from typing import Any

from meta_ads_mcp.instagram_constants import (
    VALID_IG_STORY_MEDIA_TYPES,
    VALID_IG_TRIAL_GRADUATION_STRATEGIES,
)
from meta_ads_mcp.meta_http import run_across_bms, validate_public_http_url

logger = logging.getLogger("meta_ads_mcp")


class InstagramPublishingMixin:
    """Mixin com métodos de publicação de conteúdo na Instagram Graph API."""

    def publish_instagram_image(
        self,
        bms: list[dict[str, Any]],
        ig_user_id: str,
        image_url: str,
        *,
        caption: str | None = None,
        alt_text: str | None = None,
    ) -> dict[str, Any]:
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")  # type: ignore[attr-defined]
        cleaned_url = validate_public_http_url(image_url, label="URL da imagem")

        form_data: dict[str, Any] = {"image_url": cleaned_url}
        if caption is not None and caption.strip():
            form_data["caption"] = caption.strip()
        if alt_text is not None and alt_text.strip():
            form_data["alt_text"] = alt_text.strip()

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            container = self._graph_post(  # type: ignore[attr-defined]
                f"{cleaned_ig}/media", bm["access_token"], form_data
            )
            creation_id = self._clean_id(str(container.get("id") or ""), "creation_id")  # type: ignore[attr-defined]
            media_id = self._wait_and_publish(bm, cleaned_ig, creation_id)  # type: ignore[attr-defined]
            return {
                "source": "instagram_graph_api",
                "bm_name": bm["name"],
                "ig_user_id": cleaned_ig,
                "media_id": media_id,
                "creation_id": creation_id,
                "media_type": "IMAGE",
            }

        return run_across_bms(bms, None, _post)

    def publish_instagram_reel(
        self,
        bms: list[dict[str, Any]],
        ig_user_id: str,
        video_url: str,
        *,
        caption: str | None = None,
        share_to_feed: bool = True,
        cover_url: str | None = None,
        thumb_offset: int | None = None,
        trial_graduation_strategy: str | None = None,
    ) -> dict[str, Any]:
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")  # type: ignore[attr-defined]
        cleaned_video = validate_public_http_url(video_url, label="URL do vídeo")
        cleaned_cover = (
            validate_public_http_url(cover_url, label="URL da capa")
            if cover_url is not None and cover_url.strip()
            else None
        )
        if thumb_offset is not None and (isinstance(thumb_offset, bool) or thumb_offset < 0):
            raise ValueError("thumb_offset deve ser um inteiro >= 0 (em milissegundos).")

        normalized_strategy: str | None = None
        if trial_graduation_strategy is not None:
            normalized_strategy = trial_graduation_strategy.strip().upper()
            if normalized_strategy not in VALID_IG_TRIAL_GRADUATION_STRATEGIES:
                raise ValueError(
                    "graduation_strategy inválida. Valores aceitos: "
                    f"{', '.join(VALID_IG_TRIAL_GRADUATION_STRATEGIES)}."
                )

        form_data: dict[str, Any] = {
            "media_type": "REELS",
            "video_url": cleaned_video,
            "share_to_feed": share_to_feed,
        }
        if caption is not None and caption.strip():
            form_data["caption"] = caption.strip()
        if cleaned_cover is not None:
            form_data["cover_url"] = cleaned_cover
        if thumb_offset is not None:
            form_data["thumb_offset"] = thumb_offset
        if normalized_strategy is not None:
            form_data["trial_params"] = {"graduation_strategy": normalized_strategy}

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            try:
                container = self._graph_post(  # type: ignore[attr-defined]
                    f"{cleaned_ig}/media", bm["access_token"], form_data
                )
                creation_id = self._clean_id(str(container.get("id") or ""), "creation_id")  # type: ignore[attr-defined]
                media_id = self._wait_and_publish(bm, cleaned_ig, creation_id)  # type: ignore[attr-defined]
            except Exception as exc:
                if normalized_strategy is not None:
                    logger.error(
                        "Falha ao publicar Trial Reel (ig_user_id=%s, bm=%s, strategy=%s): %s",
                        cleaned_ig,
                        bm.get("name"),
                        normalized_strategy,
                        exc,
                    )
                    raise ValueError(
                        f"Erro ao publicar Trial Reel (estratégia {normalized_strategy}): {exc}"
                    ) from exc
                raise

            result: dict[str, Any] = {
                "source": "instagram_graph_api",
                "bm_name": bm["name"],
                "ig_user_id": cleaned_ig,
                "media_id": media_id,
                "creation_id": creation_id,
                "media_type": "REELS",
                "share_to_feed": share_to_feed,
            }
            if normalized_strategy is not None:
                result["is_trial"] = True
                result["graduation_strategy"] = normalized_strategy
            return result

        return run_across_bms(bms, None, _post)

    def publish_instagram_trial_reel(
        self,
        bms: list[dict[str, Any]],
        ig_user_id: str,
        video_url: str,
        *,
        graduation_strategy: str = "MANUAL",
        caption: str | None = None,
        share_to_feed: bool = False,
        cover_url: str | None = None,
        thumb_offset: int | None = None,
    ) -> dict[str, Any]:
        """Publica um Reel em modo Trial (teste exclusivo para não seguidores)."""
        return self.publish_instagram_reel(
            bms,
            ig_user_id=ig_user_id,
            video_url=video_url,
            caption=caption,
            share_to_feed=share_to_feed,
            cover_url=cover_url,
            thumb_offset=thumb_offset,
            trial_graduation_strategy=graduation_strategy,
        )

    def publish_instagram_carousel(
        self,
        bms: list[dict[str, Any]],
        ig_user_id: str,
        items: list[dict[str, Any]],
        *,
        caption: str | None = None,
    ) -> dict[str, Any]:
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")  # type: ignore[attr-defined]
        if not isinstance(items, list) or len(items) < 2 or len(items) > 10:
            raise ValueError("Carrossel deve conter entre 2 e 10 itens.")

        normalized_items: list[dict[str, str]] = []
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                raise ValueError(f"Item {idx + 1} do carrossel deve ser um objeto JSON.")
            m_type = str(item.get("media_type") or "").strip().upper()
            if m_type not in VALID_IG_STORY_MEDIA_TYPES:
                raise ValueError(
                    f"Item {idx + 1}: media_type inválido '{m_type}'. Use 'IMAGE' ou 'VIDEO'."
                )
            raw_url = str(item.get("url") or "").strip()
            label = "URL do vídeo" if m_type == "VIDEO" else "URL da imagem"
            clean_url = validate_public_http_url(raw_url, label=label)
            normalized_items.append({"media_type": m_type, "url": clean_url})

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            child_ids: list[str] = []
            for item in normalized_items:
                child_payload: dict[str, Any] = {"is_carousel_item": True}
                if item["media_type"] == "VIDEO":
                    child_payload["media_type"] = "VIDEO"
                    child_payload["video_url"] = item["url"]
                else:
                    child_payload["image_url"] = item["url"]

                child_res = self._graph_post(  # type: ignore[attr-defined]
                    f"{cleaned_ig}/media", bm["access_token"], child_payload
                )
                child_id = self._clean_id(str(child_res.get("id") or ""), "child_id")  # type: ignore[attr-defined]
                if item["media_type"] == "VIDEO":
                    self._wait_container_finished(bm["access_token"], child_id)  # type: ignore[attr-defined]
                child_ids.append(child_id)

            parent_payload: dict[str, Any] = {
                "media_type": "CAROUSEL",
                "children": ",".join(child_ids),
            }
            if caption is not None and caption.strip():
                parent_payload["caption"] = caption.strip()

            parent_res = self._graph_post(  # type: ignore[attr-defined]
                f"{cleaned_ig}/media", bm["access_token"], parent_payload
            )
            creation_id = self._clean_id(  # type: ignore[attr-defined]
                str(parent_res.get("id") or ""), "creation_id"
            )
            media_id = self._wait_and_publish(bm, cleaned_ig, creation_id)  # type: ignore[attr-defined]
            return {
                "source": "instagram_graph_api",
                "bm_name": bm["name"],
                "ig_user_id": cleaned_ig,
                "media_id": media_id,
                "creation_id": creation_id,
                "children_ids": child_ids,
                "media_type": "CAROUSEL",
            }

        return run_across_bms(bms, None, _post)

    def publish_instagram_story(
        self,
        bms: list[dict[str, Any]],
        ig_user_id: str,
        media_url: str,
        *,
        media_type: str = "IMAGE",
    ) -> dict[str, Any]:
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")  # type: ignore[attr-defined]
        normalized_type = media_type.strip().upper()
        if normalized_type not in VALID_IG_STORY_MEDIA_TYPES:
            raise ValueError(
                f"media_type inválido '{media_type}'. Use 'IMAGE' ou 'VIDEO'."
            )
        label = "URL do vídeo" if normalized_type == "VIDEO" else "URL da imagem"
        cleaned_url = validate_public_http_url(media_url, label=label)

        form_data: dict[str, Any] = {"media_type": "STORIES"}
        if normalized_type == "VIDEO":
            form_data["video_url"] = cleaned_url
        else:
            form_data["image_url"] = cleaned_url

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            container = self._graph_post(  # type: ignore[attr-defined]
                f"{cleaned_ig}/media", bm["access_token"], form_data
            )
            creation_id = self._clean_id(str(container.get("id") or ""), "creation_id")  # type: ignore[attr-defined]
            media_id = self._wait_and_publish(bm, cleaned_ig, creation_id)  # type: ignore[attr-defined]
            return {
                "source": "instagram_graph_api",
                "bm_name": bm["name"],
                "ig_user_id": cleaned_ig,
                "media_id": media_id,
                "creation_id": creation_id,
                "media_type": "STORIES",
                "asset_type": normalized_type,
            }

        return run_across_bms(bms, None, _post)

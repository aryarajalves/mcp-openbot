"""Operações de métricas (insights) e moderação de comentários no Instagram."""

from __future__ import annotations

from typing import Any

from meta_ads_mcp.instagram_constants import (
    VALID_IG_ACCOUNT_INSIGHT_METRICS,
    VALID_IG_ACCOUNT_PERIODS,
    VALID_IG_COMMENT_ACTIONS,
    VALID_IG_MEDIA_INSIGHT_METRICS,
    extract_insight_map as _extract_insight_map,
)
from meta_ads_mcp.meta_http import (
    DEFAULT_META_LIMIT,
    extract_paging_info,
    parse_unix_timestamp,
    run_across_bms,
    validate_pagination_limit,
    validate_string_list,
)


class InstagramInsightsCommentsMixin:
    """Mixin com métodos de métricas e comentários da Instagram Graph API."""

    def get_media_insights(
        self,
        bms: list[dict[str, Any]],
        media_id: str,
        *,
        metrics: list[str] | None = None,
    ) -> dict[str, Any]:
        cleaned_media = self._clean_id(media_id, "media_id")  # type: ignore[attr-defined]
        selected_metrics = (
            validate_string_list(
                metrics,
                allowed=VALID_IG_MEDIA_INSIGHT_METRICS,
                field_name="metrics",
            )
            or ["reach", "views", "likes", "comments", "shares", "saved"]
        )

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            data = self._graph_get(  # type: ignore[attr-defined]
                f"{cleaned_media}/insights",
                bm["access_token"],
                {"metric": ",".join(selected_metrics)},
            )
            return {
                "source": "instagram_graph_api",
                "bm_name": bm["name"],
                "media_id": cleaned_media,
                "metrics": _extract_insight_map(data),
                "raw": data.get("data", []),
            }

        return run_across_bms(bms, None, _fetch)

    def get_account_insights(
        self,
        bms: list[dict[str, Any]],
        ig_user_id: str,
        *,
        period: str = "day",
        metrics: list[str] | None = None,
        since: int | str | None = None,
        until: int | str | None = None,
    ) -> dict[str, Any]:
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")  # type: ignore[attr-defined]
        normalized_period = period.strip().lower()
        if normalized_period not in VALID_IG_ACCOUNT_PERIODS:
            raise ValueError(
                f"period inválido '{period}'. Valores aceitos: {', '.join(VALID_IG_ACCOUNT_PERIODS)}"
            )
        selected_metrics = (
            validate_string_list(
                metrics,
                allowed=VALID_IG_ACCOUNT_INSIGHT_METRICS,
                field_name="metrics",
            )
            or ["reach", "views", "profile_views", "accounts_engaged"]
        )
        since_ts = parse_unix_timestamp(since, field_name="since") if since is not None else None
        until_ts = parse_unix_timestamp(until, field_name="until") if until is not None else None

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            params: dict[str, Any] = {
                "metric": ",".join(selected_metrics),
                "period": normalized_period,
            }
            if since_ts is not None:
                params["since"] = since_ts
            if until_ts is not None:
                params["until"] = until_ts
            data = self._graph_get(f"{cleaned_ig}/insights", bm["access_token"], params)  # type: ignore[attr-defined]
            return {
                "source": "instagram_graph_api",
                "bm_name": bm["name"],
                "ig_user_id": cleaned_ig,
                "period": normalized_period,
                "metrics": _extract_insight_map(data),
                "raw": data.get("data", []),
            }

        return run_across_bms(bms, None, _fetch)

    def list_media_comments(
        self,
        bms: list[dict[str, Any]],
        media_id: str,
        *,
        limit: int = DEFAULT_META_LIMIT,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        cleaned_media = self._clean_id(media_id, "media_id")  # type: ignore[attr-defined]
        validated_limit = validate_pagination_limit(limit)
        cleaned_cursor = cursor.strip() if cursor is not None and cursor.strip() else None

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            params: dict[str, Any] = {
                "fields": "id,text,username,timestamp,like_count,hidden",
                "limit": validated_limit,
            }
            if cleaned_cursor is not None:
                params["after"] = cleaned_cursor
            data = self._graph_get(  # type: ignore[attr-defined]
                f"{cleaned_media}/comments", bm["access_token"], params
            )
            comments = data.get("data", [])
            next_cursor, has_more = extract_paging_info(data)
            return {
                "source": "instagram_graph_api",
                "bm_name": bm["name"],
                "media_id": cleaned_media,
                "comments": comments,
                "total": len(comments),
                "limit": validated_limit,
                "next_cursor": next_cursor,
                "has_more": has_more,
            }

        return run_across_bms(bms, None, _fetch)

    def reply_instagram_comment(
        self,
        bms: list[dict[str, Any]],
        comment_id: str,
        message: str,
    ) -> dict[str, Any]:
        cleaned_comment = self._clean_id(comment_id, "comment_id")  # type: ignore[attr-defined]
        cleaned_msg = message.strip()
        if not cleaned_msg:
            raise ValueError("message da resposta não pode ser vazia.")
        if len(cleaned_msg) > 2200:
            raise ValueError("message da resposta excede o limite de 2200 caracteres.")

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            res = self._graph_post(  # type: ignore[attr-defined]
                f"{cleaned_comment}/replies",
                bm["access_token"],
                {"message": cleaned_msg},
            )
            return {
                "source": "instagram_graph_api",
                "bm_name": bm["name"],
                "comment_id": cleaned_comment,
                "reply_id": res.get("id"),
                "message": cleaned_msg,
            }

        return run_across_bms(bms, None, _post)

    def moderate_instagram_comment(
        self,
        bms: list[dict[str, Any]],
        comment_id: str,
        action: str,
    ) -> dict[str, Any]:
        cleaned_comment = self._clean_id(comment_id, "comment_id")  # type: ignore[attr-defined]
        normalized_action = action.strip().lower()
        if normalized_action not in VALID_IG_COMMENT_ACTIONS:
            raise ValueError(
                f"action inválida '{action}'. Valores aceitos: {', '.join(VALID_IG_COMMENT_ACTIONS)}"
            )

        def _run(bm: dict[str, Any]) -> dict[str, Any]:
            if normalized_action == "delete":
                res = self._graph_delete(cleaned_comment, bm["access_token"])  # type: ignore[attr-defined]
            else:
                hide_flag = normalized_action == "hide"
                res = self._graph_post(  # type: ignore[attr-defined]
                    cleaned_comment, bm["access_token"], {"hide": hide_flag}
                )
            return {
                "source": "instagram_graph_api",
                "bm_name": bm["name"],
                "comment_id": cleaned_comment,
                "action": normalized_action,
                "success": bool(res.get("success", True)),
            }

        return run_across_bms(bms, None, _run)

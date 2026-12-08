"""Operações de listagem, ranking e busca de mídias/comentários no Instagram."""

from __future__ import annotations

from typing import Any

from meta_ads_mcp.instagram_constants import (
    INSIGHT_RANK_METRICS as _INSIGHT_RANK_METRICS,
    VALID_IG_MEDIA_TYPES,
    VALID_IG_RANK_SORT_BY,
    extract_insight_map as _extract_insight_map,
)
from meta_ads_mcp.meta_http import (
    DEFAULT_META_LIMIT,
    extract_paging_info,
    parse_unix_timestamp,
    run_across_bms,
    validate_pagination_limit,
)


class InstagramMediaMixin:
    """Mixin com métodos de listagem, ranking e busca de mídias/comentários."""

    def list_instagram_media(
        self,
        bms: list[dict[str, Any]],
        ig_user_id: str,
        *,
        media_type: str | None = None,
        limit: int = DEFAULT_META_LIMIT,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")  # type: ignore[attr-defined]
        validated_limit = validate_pagination_limit(limit)
        cleaned_cursor = cursor.strip() if cursor is not None and cursor.strip() else None
        normalized_type: str | None = None
        if media_type is not None and media_type.strip():
            normalized_type = media_type.strip().upper()
            if normalized_type not in VALID_IG_MEDIA_TYPES:
                raise ValueError(
                    f"media_type inválido '{media_type}'. Valores aceitos: {', '.join(VALID_IG_MEDIA_TYPES)}"
                )

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            params: dict[str, Any] = {
                "fields": (
                    "id,caption,media_type,media_product_type,media_url,"
                    "thumbnail_url,permalink,timestamp,like_count,comments_count"
                ),
                "limit": validated_limit,
            }
            if cleaned_cursor is not None:
                params["after"] = cleaned_cursor
            data = self._graph_get(f"{cleaned_ig}/media", bm["access_token"], params)  # type: ignore[attr-defined]
            items = data.get("data", [])
            if normalized_type is not None:
                items = [
                    m
                    for m in items
                    if str(m.get("media_type") or "").upper() == normalized_type
                    or str(m.get("media_product_type") or "").upper() == normalized_type
                ]
            next_cursor, has_more = extract_paging_info(data)
            return {
                "source": "instagram_graph_api",
                "bm_name": bm["name"],
                "ig_user_id": cleaned_ig,
                "media": items,
                "total": len(items),
                "limit": validated_limit,
                "next_cursor": next_cursor,
                "has_more": has_more,
            }

        return run_across_bms(bms, None, _fetch)

    def list_instagram_stories(
        self,
        bms: list[dict[str, Any]],
        ig_user_id: str,
        *,
        limit: int = DEFAULT_META_LIMIT,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")  # type: ignore[attr-defined]
        validated_limit = validate_pagination_limit(limit)
        cleaned_cursor = cursor.strip() if cursor is not None and cursor.strip() else None

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            params: dict[str, Any] = {
                "fields": "id,caption,media_type,media_url,thumbnail_url,permalink,timestamp",
                "limit": validated_limit,
            }
            if cleaned_cursor is not None:
                params["after"] = cleaned_cursor
            data = self._graph_get(f"{cleaned_ig}/stories", bm["access_token"], params)  # type: ignore[attr-defined]
            stories = data.get("data", [])
            next_cursor, has_more = extract_paging_info(data)
            return {
                "source": "instagram_graph_api",
                "bm_name": bm["name"],
                "ig_user_id": cleaned_ig,
                "stories": stories,
                "total": len(stories),
                "limit": validated_limit,
                "next_cursor": next_cursor,
                "has_more": has_more,
            }

        return run_across_bms(bms, None, _fetch)

    def rank_instagram_media(
        self,
        bms: list[dict[str, Any]],
        ig_user_id: str,
        *,
        sort_by: str = "likes",
        top_n: int = 10,
        media_type: str | None = None,
        scan_limit: int = 50,
        since: int | str | None = None,
        until: int | str | None = None,
    ) -> dict[str, Any]:
        """Ranqueia Top N mídias por curtidas, comentários, compartilhamentos, salvamentos, alcance ou views."""
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")  # type: ignore[attr-defined]
        normalized_sort = sort_by.strip().lower()
        if normalized_sort not in VALID_IG_RANK_SORT_BY:
            raise ValueError(
                f"sort_by inválido '{sort_by}'. Valores aceitos: {', '.join(VALID_IG_RANK_SORT_BY)}"
            )
        if isinstance(top_n, bool) or top_n < 1 or top_n > 50:
            raise ValueError("top_n deve ser um inteiro entre 1 e 50.")

        needs_insights = normalized_sort in _INSIGHT_RANK_METRICS
        max_scan = 50 if needs_insights else 100
        if isinstance(scan_limit, bool) or scan_limit < 1 or scan_limit > max_scan:
            raise ValueError(
                f"scan_limit deve ser um inteiro entre 1 e {max_scan} para sort_by='{normalized_sort}'."
            )

        normalized_type: str | None = None
        if media_type is not None and media_type.strip():
            normalized_type = media_type.strip().upper()
            if normalized_type not in VALID_IG_MEDIA_TYPES:
                raise ValueError(
                    f"media_type inválido '{media_type}'. Valores aceitos: {', '.join(VALID_IG_MEDIA_TYPES)}"
                )

        since_ts = parse_unix_timestamp(since, field_name="since") if since is not None else None
        until_ts = parse_unix_timestamp(until, field_name="until") if until is not None else None

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            data = self._graph_get(  # type: ignore[attr-defined]
                f"{cleaned_ig}/media",
                bm["access_token"],
                {
                    "fields": (
                        "id,caption,media_type,media_product_type,"
                        "permalink,timestamp,like_count,comments_count"
                    ),
                    "limit": scan_limit,
                },
            )
            candidates: list[dict[str, Any]] = []
            for item in data.get("data", []):
                if normalized_type is not None:
                    item_type = str(item.get("media_type") or "").upper()
                    prod_type = str(item.get("media_product_type") or "").upper()
                    if item_type != normalized_type and prod_type != normalized_type:
                        continue
                ts_raw = item.get("timestamp")
                if (since_ts is not None or until_ts is not None) and ts_raw:
                    item_ts = parse_unix_timestamp(str(ts_raw), field_name="timestamp")
                    if since_ts is not None and item_ts < since_ts:
                        continue
                    if until_ts is not None and item_ts > until_ts:
                        continue
                candidates.append(item)

            scored: list[dict[str, Any]] = []
            for item in candidates:
                if normalized_sort == "likes":
                    score = int(item.get("like_count") or 0)
                elif normalized_sort == "comments":
                    score = int(item.get("comments_count") or 0)
                else:
                    metric_name = _INSIGHT_RANK_METRICS[normalized_sort]
                    try:
                        ins_data = self._graph_get(  # type: ignore[attr-defined]
                            f"{item['id']}/insights",
                            bm["access_token"],
                            {"metric": metric_name},
                        )
                        ins_map = _extract_insight_map(ins_data)
                        score = int(ins_map.get(metric_name) or 0)
                    except ValueError:
                        score = 0
                scored.append({**item, "metric_name": normalized_sort, "metric_value": score})

            scored.sort(
                key=lambda x: (
                    int(x["metric_value"]),
                    str(x.get("timestamp") or ""),
                    str(x.get("id") or ""),
                ),
                reverse=True,
            )
            ranked = scored[:top_n]
            return {
                "source": "instagram_graph_api",
                "bm_name": bm["name"],
                "ig_user_id": cleaned_ig,
                "sort_by": normalized_sort,
                "scanned_count": len(candidates),
                "items": ranked,
                "total": len(ranked),
            }

        return run_across_bms(bms, None, _fetch)

    def search_instagram_comments(
        self,
        bms: list[dict[str, Any]],
        ig_user_id: str,
        query: str,
        *,
        media_id: str | None = None,
        scan_posts: int = 20,
        comments_per_post: int = 50,
        case_sensitive: bool = False,
    ) -> dict[str, Any]:
        """Busca comentários contendo um termo específico em um post ou nos últimos N posts."""
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")  # type: ignore[attr-defined]
        cleaned_query = query.strip()
        if not cleaned_query:
            raise ValueError("query de busca não pode ser vazia.")
        if isinstance(scan_posts, bool) or scan_posts < 1 or scan_posts > 50:
            raise ValueError("scan_posts deve ser um inteiro entre 1 e 50.")
        if (
            isinstance(comments_per_post, bool)
            or comments_per_post < 1
            or comments_per_post > 100
        ):
            raise ValueError("comments_per_post deve ser um inteiro entre 1 e 100.")

        needle = cleaned_query if case_sensitive else cleaned_query.lower()

        def _matches(text: Any) -> bool:
            raw_text = str(text or "")
            haystack = raw_text if case_sensitive else raw_text.lower()
            return needle in haystack

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            if media_id is not None and media_id.strip():
                cleaned_media = media_id.strip()
                data = self._graph_get(  # type: ignore[attr-defined]
                    f"{cleaned_media}/comments",
                    bm["access_token"],
                    {
                        "fields": "id,text,username,timestamp,like_count",
                        "limit": comments_per_post,
                    },
                )
                matched_comments = [
                    c for c in data.get("data", []) if _matches(c.get("text"))
                ]
                return {
                    "source": "instagram_graph_api",
                    "bm_name": bm["name"],
                    "ig_user_id": cleaned_ig,
                    "media_id": cleaned_media,
                    "query": cleaned_query,
                    "matches": (
                        [{"media_id": cleaned_media, "comments": matched_comments}]
                        if matched_comments
                        else []
                    ),
                    "total_matches": len(matched_comments),
                    "scanned_posts": 1,
                }

            data = self._graph_get(  # type: ignore[attr-defined]
                f"{cleaned_ig}/media",
                bm["access_token"],
                {
                    "fields": (
                        f"id,caption,media_type,media_product_type,permalink,timestamp,"
                        f"comments.limit({comments_per_post}){{id,text,username,timestamp,like_count}}"
                    ),
                    "limit": scan_posts,
                },
            )
            posts = data.get("data", [])
            matches: list[dict[str, Any]] = []
            total_matches = 0
            for post in posts:
                comments_block = post.get("comments", {})
                comment_list = (
                    comments_block.get("data", [])
                    if isinstance(comments_block, dict)
                    else []
                )
                hit_comments = [c for c in comment_list if _matches(c.get("text"))]
                if hit_comments:
                    total_matches += len(hit_comments)
                    matches.append(
                        {
                            "media_id": post.get("id"),
                            "media_type": post.get("media_type"),
                            "permalink": post.get("permalink"),
                            "caption": post.get("caption"),
                            "timestamp": post.get("timestamp"),
                            "comments": hit_comments,
                        }
                    )
            return {
                "source": "instagram_graph_api",
                "bm_name": bm["name"],
                "ig_user_id": cleaned_ig,
                "query": cleaned_query,
                "matches": matches,
                "total_matches": total_matches,
                "scanned_posts": len(posts),
            }

        return run_across_bms(bms, None, _fetch)

"""Cliente HTTP para Instagram Graph API (contas, listagem, ranking, busca, publicação e moderação)."""

from __future__ import annotations

from collections.abc import Callable
import logging
import time
from typing import Any
from urllib.parse import urlencode

from meta_ads_mcp.instagram_constants import (
    INSIGHT_RANK_METRICS as _INSIGHT_RANK_METRICS,
    VALID_IG_ACCOUNT_INSIGHT_METRICS,
    VALID_IG_ACCOUNT_PERIODS,
    VALID_IG_COMMENT_ACTIONS,
    VALID_IG_MEDIA_INSIGHT_METRICS,
    VALID_IG_MEDIA_TYPES,
    VALID_IG_RANK_SORT_BY,
    VALID_IG_STORY_MEDIA_TYPES,
    VALID_IG_TRIAL_GRADUATION_STRATEGIES,
    extract_insight_map as _extract_insight_map,
)
from meta_ads_mcp.meta_http import (
    DEFAULT_META_LIMIT,
    decode_multi_bm_cursor,
    default_http_delete,
    default_http_get,
    default_http_post,
    encode_multi_bm_cursor,
    extract_paging_info,
    parse_unix_timestamp,
    run_across_bms,
    validate_pagination_limit,
    validate_public_http_url,
    validate_string_list,
)

logger = logging.getLogger("meta_ads_mcp")


class InstagramClient:
    """Cliente da Instagram Graph API usando os tokens das BMs ativas."""

    def __init__(
        self,
        api_version: str = "v22.0",
        timeout_seconds: float = 25.0,
        poll_interval_seconds: float = 2.0,
        max_poll_attempts: int = 15,
        http_get: Callable[[str, str], dict[str, Any]] | None = None,
        http_post: Callable[[str, str, dict[str, Any]], dict[str, Any]] | None = None,
        http_delete: Callable[[str, str], dict[str, Any]] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.api_version = api_version.strip() or "v22.0"
        self.timeout_seconds = timeout_seconds
        self.poll_interval_seconds = poll_interval_seconds
        self.max_poll_attempts = max_poll_attempts
        self._http_get = http_get or (
            lambda url, token: default_http_get(
                url, token, timeout_seconds=self.timeout_seconds
            )
        )
        self._http_post = http_post or (
            lambda url, token, data: default_http_post(
                url, token, data, timeout_seconds=self.timeout_seconds
            )
        )
        self._http_delete = http_delete or (
            lambda url, token: default_http_delete(
                url, token, timeout_seconds=self.timeout_seconds
            )
        )
        self._sleep = sleep_fn or time.sleep

    def _graph_get(
        self, path: str, access_token: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        clean_path = path.lstrip("/")
        query = urlencode({k: v for k, v in (params or {}).items() if v is not None})
        url = f"https://graph.facebook.com/{self.api_version}/{clean_path}"
        if query:
            url = f"{url}?{query}"
        return self._http_get(url, access_token)

    def _graph_post(
        self, path: str, access_token: str, form_data: dict[str, Any]
    ) -> dict[str, Any]:
        clean_path = path.lstrip("/")
        url = f"https://graph.facebook.com/{self.api_version}/{clean_path}"
        return self._http_post(url, access_token, form_data)

    def _graph_delete(self, path: str, access_token: str) -> dict[str, Any]:
        clean_path = path.lstrip("/")
        url = f"https://graph.facebook.com/{self.api_version}/{clean_path}"
        return self._http_delete(url, access_token)

    @staticmethod
    def _clean_id(value: str, field_name: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(f"{field_name} não pode ser vazio.")
        return cleaned

    def _wait_container_finished(
        self, access_token: str, container_id: str
    ) -> None:
        """Aguarda até o container de mídia atingir status FINISHED."""
        for attempt in range(self.max_poll_attempts):
            status_data = self._graph_get(
                container_id,
                access_token,
                {"fields": "status_code,status"},
            )
            status_code = str(status_data.get("status_code") or "").upper()
            if status_code in ("FINISHED", "PUBLISHED", ""):
                return
            if status_code in ("ERROR", "EXPIRED"):
                detail = status_data.get("status") or status_code
                raise ValueError(
                    f"Falha no processamento do container '{container_id}': {detail}"
                )
            if attempt < self.max_poll_attempts - 1 and self.poll_interval_seconds > 0:
                self._sleep(self.poll_interval_seconds)

        raise ValueError(
            f"Tempo limite excedido aguardando processamento do container '{container_id}'."
        )

    def _wait_and_publish(
        self, bm: dict[str, Any], ig_user_id: str, creation_id: str
    ) -> str:
        self._wait_container_finished(bm["access_token"], creation_id)
        published = self._graph_post(
            f"{ig_user_id}/media_publish",
            bm["access_token"],
            {"creation_id": creation_id},
        )
        media_id = str(published.get("id") or "").strip()
        if not media_id:
            raise ValueError("Meta API não retornou o ID da publicação criada.")
        return media_id

    # --- 1. Conta & Perfil ---

    def list_instagram_accounts(
        self,
        bms: list[dict[str, Any]],
        *,
        limit: int = DEFAULT_META_LIMIT,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Lista contas profissionais do Instagram vinculadas às Páginas das BMs ativas."""
        if not bms:
            raise ValueError("Nenhuma BM ativa encontrada no painel administrativo.")
        validated_limit = validate_pagination_limit(limit)
        start_bm_idx, start_after = decode_multi_bm_cursor(cursor)
        if cursor is not None and cursor.strip() and start_bm_idx >= len(bms):
            raise ValueError("Cursor de paginação inválido.")

        accounts: list[dict[str, Any]] = []
        next_cursor: str | None = None
        has_more = False

        for bm_idx in range(start_bm_idx, len(bms)):
            bm = bms[bm_idx]
            after = start_after if bm_idx == start_bm_idx else None
            bm_next_after: str | None = None
            bm_has_more = False
            fetches = 0

            while len(accounts) < validated_limit and fetches < 5:
                fetches += 1
                remaining = validated_limit - len(accounts)
                params: dict[str, Any] = {
                    "fields": (
                        "id,name,instagram_business_account"
                        "{id,username,name,followers_count,follows_count,media_count,profile_picture_url}"
                    ),
                    "limit": remaining,
                }
                if after is not None:
                    params["after"] = after
                data = self._graph_get("me/accounts", bm["access_token"], params)
                for page in data.get("data", []):
                    ig = page.get("instagram_business_account")
                    if not isinstance(ig, dict) or not ig.get("id"):
                        continue
                    accounts.append(
                        {
                            **ig,
                            "page_id": page.get("id"),
                            "page_name": page.get("name"),
                            "bm_id": bm["id"],
                            "bm_name": bm["name"],
                        }
                    )
                    if len(accounts) >= validated_limit:
                        break
                bm_next_after, bm_has_more = extract_paging_info(data)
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
            if bm_idx + 1 < len(bms) and len(accounts) >= validated_limit:
                has_more = True
                next_cursor = encode_multi_bm_cursor(bm_idx + 1, None)
                break

        return {
            "source": "instagram_graph_api",
            "accounts": accounts,
            "total": len(accounts),
            "limit": validated_limit,
            "next_cursor": next_cursor,
            "has_more": has_more,
        }

    def get_instagram_profile(
        self, bms: list[dict[str, Any]], ig_user_id: str
    ) -> dict[str, Any]:
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            profile = self._graph_get(
                cleaned_ig,
                bm["access_token"],
                {
                    "fields": (
                        "id,username,name,biography,website,"
                        "followers_count,follows_count,media_count,profile_picture_url"
                    )
                },
            )
            return {
                "source": "instagram_graph_api",
                "bm_name": bm["name"],
                "profile": profile,
            }

        return run_across_bms(bms, None, _fetch)

    def get_publishing_limit(
        self, bms: list[dict[str, Any]], ig_user_id: str
    ) -> dict[str, Any]:
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            data = self._graph_get(
                f"{cleaned_ig}/content_publishing_limit",
                bm["access_token"],
                {"fields": "config,quota_usage"},
            )
            items = data.get("data", [])
            quota = items[0] if isinstance(items, list) and items else data
            return {
                "source": "instagram_graph_api",
                "bm_name": bm["name"],
                "ig_user_id": cleaned_ig,
                "publishing_limit": quota,
            }

        return run_across_bms(bms, None, _fetch)

    # --- 2. Listagem, Ranking & Busca ---

    def list_instagram_media(
        self,
        bms: list[dict[str, Any]],
        ig_user_id: str,
        *,
        media_type: str | None = None,
        limit: int = DEFAULT_META_LIMIT,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")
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
            data = self._graph_get(f"{cleaned_ig}/media", bm["access_token"], params)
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
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")
        validated_limit = validate_pagination_limit(limit)
        cleaned_cursor = cursor.strip() if cursor is not None and cursor.strip() else None

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            params: dict[str, Any] = {
                "fields": "id,caption,media_type,media_url,thumbnail_url,permalink,timestamp",
                "limit": validated_limit,
            }
            if cleaned_cursor is not None:
                params["after"] = cleaned_cursor
            data = self._graph_get(f"{cleaned_ig}/stories", bm["access_token"], params)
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
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")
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
            data = self._graph_get(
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
                        ins_data = self._graph_get(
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
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")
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
                data = self._graph_get(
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

            data = self._graph_get(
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

    # --- 3. Publicação (2 etapas automáticas) ---

    def publish_instagram_image(
        self,
        bms: list[dict[str, Any]],
        ig_user_id: str,
        image_url: str,
        *,
        caption: str | None = None,
        alt_text: str | None = None,
    ) -> dict[str, Any]:
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")
        cleaned_url = validate_public_http_url(image_url, label="URL da imagem")

        form_data: dict[str, Any] = {"image_url": cleaned_url}
        if caption is not None and caption.strip():
            form_data["caption"] = caption.strip()
        if alt_text is not None and alt_text.strip():
            form_data["alt_text"] = alt_text.strip()

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            container = self._graph_post(
                f"{cleaned_ig}/media", bm["access_token"], form_data
            )
            creation_id = self._clean_id(str(container.get("id") or ""), "creation_id")
            media_id = self._wait_and_publish(bm, cleaned_ig, creation_id)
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
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")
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
                container = self._graph_post(
                    f"{cleaned_ig}/media", bm["access_token"], form_data
                )
                creation_id = self._clean_id(str(container.get("id") or ""), "creation_id")
                media_id = self._wait_and_publish(bm, cleaned_ig, creation_id)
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
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")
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

                child_res = self._graph_post(
                    f"{cleaned_ig}/media", bm["access_token"], child_payload
                )
                child_id = self._clean_id(str(child_res.get("id") or ""), "child_id")
                if item["media_type"] == "VIDEO":
                    self._wait_container_finished(bm["access_token"], child_id)
                child_ids.append(child_id)

            parent_payload: dict[str, Any] = {
                "media_type": "CAROUSEL",
                "children": ",".join(child_ids),
            }
            if caption is not None and caption.strip():
                parent_payload["caption"] = caption.strip()

            parent_res = self._graph_post(
                f"{cleaned_ig}/media", bm["access_token"], parent_payload
            )
            creation_id = self._clean_id(
                str(parent_res.get("id") or ""), "creation_id"
            )
            media_id = self._wait_and_publish(bm, cleaned_ig, creation_id)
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
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")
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
            container = self._graph_post(
                f"{cleaned_ig}/media", bm["access_token"], form_data
            )
            creation_id = self._clean_id(str(container.get("id") or ""), "creation_id")
            media_id = self._wait_and_publish(bm, cleaned_ig, creation_id)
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

    # --- 4. Métricas & Comentários ---

    def get_media_insights(
        self,
        bms: list[dict[str, Any]],
        media_id: str,
        *,
        metrics: list[str] | None = None,
    ) -> dict[str, Any]:
        cleaned_media = self._clean_id(media_id, "media_id")
        selected_metrics = (
            validate_string_list(
                metrics,
                allowed=VALID_IG_MEDIA_INSIGHT_METRICS,
                field_name="metrics",
            )
            or ["reach", "views", "likes", "comments", "shares", "saved"]
        )

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            data = self._graph_get(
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
        cleaned_ig = self._clean_id(ig_user_id, "ig_user_id")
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
            data = self._graph_get(f"{cleaned_ig}/insights", bm["access_token"], params)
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
        cleaned_media = self._clean_id(media_id, "media_id")
        validated_limit = validate_pagination_limit(limit)
        cleaned_cursor = cursor.strip() if cursor is not None and cursor.strip() else None

        def _fetch(bm: dict[str, Any]) -> dict[str, Any]:
            params: dict[str, Any] = {
                "fields": "id,text,username,timestamp,like_count,hidden",
                "limit": validated_limit,
            }
            if cleaned_cursor is not None:
                params["after"] = cleaned_cursor
            data = self._graph_get(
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
        cleaned_comment = self._clean_id(comment_id, "comment_id")
        cleaned_msg = message.strip()
        if not cleaned_msg:
            raise ValueError("message da resposta não pode ser vazia.")
        if len(cleaned_msg) > 2200:
            raise ValueError("message da resposta excede o limite de 2200 caracteres.")

        def _post(bm: dict[str, Any]) -> dict[str, Any]:
            res = self._graph_post(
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
        cleaned_comment = self._clean_id(comment_id, "comment_id")
        normalized_action = action.strip().lower()
        if normalized_action not in VALID_IG_COMMENT_ACTIONS:
            raise ValueError(
                f"action inválida '{action}'. Valores aceitos: {', '.join(VALID_IG_COMMENT_ACTIONS)}"
            )

        def _run(bm: dict[str, Any]) -> dict[str, Any]:
            if normalized_action == "delete":
                res = self._graph_delete(cleaned_comment, bm["access_token"])
            else:
                hide_flag = normalized_action == "hide"
                res = self._graph_post(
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

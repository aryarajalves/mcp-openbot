"""Base HTTP, polling e operações de conta/perfil para Instagram Graph API."""

from __future__ import annotations

from collections.abc import Callable
import time
from typing import Any
from urllib.parse import urlencode

from meta_ads_mcp.meta_http import (
    DEFAULT_META_LIMIT,
    decode_multi_bm_cursor,
    default_http_delete,
    default_http_get,
    default_http_post,
    encode_multi_bm_cursor,
    extract_paging_info,
    run_across_bms,
    validate_pagination_limit,
)


class InstagramClientBase:
    """Base HTTP e métodos de conta/perfil da Instagram Graph API."""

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

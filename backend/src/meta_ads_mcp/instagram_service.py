"""Camada de serviço para as 16 tools do MCP de Instagram."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from meta_ads_mcp import service
from meta_ads_mcp.instagram_client import InstagramClient
from meta_ads_mcp.meta_http import DEFAULT_META_LIMIT, validate_pagination_limit

if TYPE_CHECKING:
    from meta_ads_mcp.db import AdminRepository


def list_instagram_accounts(
    *,
    limit: int = DEFAULT_META_LIMIT,
    cursor: str | None = None,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    active_bms = service._resolve_active_bms(repo)
    if active_bms is not None:
        result = (instagram_client or InstagramClient()).list_instagram_accounts(
            active_bms, limit=limit, cursor=cursor
        )
        service.logger.info(
            "[IG API] list_instagram_accounts -> %d contas", result["total"]
        )
        return result

    accounts, validated_limit, next_cursor, has_more = service._paginate_mock_items(
        [], limit=limit, cursor=cursor
    )
    return {
        "accounts": accounts,
        "total": 0,
        "limit": validated_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


def get_instagram_profile(
    ig_user_id: str,
    *,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    active_bms = service._resolve_active_bms(repo)
    if active_bms is not None:
        return (instagram_client or InstagramClient()).get_instagram_profile(
            active_bms, ig_user_id=ig_user_id
        )
    return {"ig_user_id": ig_user_id, "profile": {}}


def get_publishing_limit(
    ig_user_id: str,
    *,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    active_bms = service._resolve_active_bms(repo)
    if active_bms is not None:
        return (instagram_client or InstagramClient()).get_publishing_limit(
            active_bms, ig_user_id=ig_user_id
        )
    return {"ig_user_id": ig_user_id, "publishing_limit": {}}


def list_instagram_media(
    ig_user_id: str,
    *,
    media_type: str | None = None,
    limit: int = DEFAULT_META_LIMIT,
    cursor: str | None = None,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    active_bms = service._resolve_active_bms(repo)
    if active_bms is not None:
        result = (instagram_client or InstagramClient()).list_instagram_media(
            active_bms,
            ig_user_id=ig_user_id,
            media_type=media_type,
            limit=limit,
            cursor=cursor,
        )
        service.logger.info(
            "[IG API] list_instagram_media(ig=%s, type=%s) -> %d mídias",
            ig_user_id,
            media_type,
            result["total"],
        )
        return result

    media, validated_limit, next_cursor, has_more = service._paginate_mock_items(
        [], limit=limit, cursor=cursor
    )
    return {
        "ig_user_id": ig_user_id,
        "media": media,
        "total": 0,
        "limit": validated_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


def list_instagram_stories(
    ig_user_id: str,
    *,
    limit: int = DEFAULT_META_LIMIT,
    cursor: str | None = None,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    active_bms = service._resolve_active_bms(repo)
    if active_bms is not None:
        return (instagram_client or InstagramClient()).list_instagram_stories(
            active_bms, ig_user_id=ig_user_id, limit=limit, cursor=cursor
        )

    stories, validated_limit, next_cursor, has_more = service._paginate_mock_items(
        [], limit=limit, cursor=cursor
    )
    return {
        "ig_user_id": ig_user_id,
        "stories": stories,
        "total": 0,
        "limit": validated_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


def rank_instagram_media(
    ig_user_id: str,
    *,
    sort_by: str = "likes",
    top_n: int = 10,
    media_type: str | None = None,
    scan_limit: int = 50,
    since: int | str | None = None,
    until: int | str | None = None,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    active_bms = service._resolve_active_bms(repo)
    if active_bms is not None:
        return (instagram_client or InstagramClient()).rank_instagram_media(
            active_bms,
            ig_user_id=ig_user_id,
            sort_by=sort_by,
            top_n=top_n,
            media_type=media_type,
            scan_limit=scan_limit,
            since=since,
            until=until,
        )
    return {
        "ig_user_id": ig_user_id,
        "sort_by": sort_by,
        "scanned_count": 0,
        "items": [],
        "total": 0,
    }


def search_instagram_comments(
    ig_user_id: str,
    query: str,
    *,
    media_id: str | None = None,
    scan_posts: int = 20,
    comments_per_post: int = 50,
    case_sensitive: bool = False,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    active_bms = service._resolve_active_bms(repo)
    if active_bms is not None:
        return (instagram_client or InstagramClient()).search_instagram_comments(
            active_bms,
            ig_user_id=ig_user_id,
            query=query,
            media_id=media_id,
            scan_posts=scan_posts,
            comments_per_post=comments_per_post,
            case_sensitive=case_sensitive,
        )
    return {
        "ig_user_id": ig_user_id,
        "query": query,
        "matches": [],
        "total_matches": 0,
        "scanned_posts": 0,
    }


def publish_instagram_image(
    ig_user_id: str,
    image_url: str,
    *,
    caption: str | None = None,
    alt_text: str | None = None,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    bms = service._require_write_bms(repo)
    return (instagram_client or InstagramClient()).publish_instagram_image(
        bms,
        ig_user_id=ig_user_id,
        image_url=image_url,
        caption=caption,
        alt_text=alt_text,
    )


def publish_instagram_reel(
    ig_user_id: str,
    video_url: str,
    *,
    caption: str | None = None,
    share_to_feed: bool = True,
    cover_url: str | None = None,
    thumb_offset: int | None = None,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    bms = service._require_write_bms(repo)
    return (instagram_client or InstagramClient()).publish_instagram_reel(
        bms,
        ig_user_id=ig_user_id,
        video_url=video_url,
        caption=caption,
        share_to_feed=share_to_feed,
        cover_url=cover_url,
        thumb_offset=thumb_offset,
    )


def publish_instagram_trial_reel(
    ig_user_id: str,
    video_url: str,
    *,
    graduation_strategy: str = "MANUAL",
    caption: str | None = None,
    share_to_feed: bool = False,
    cover_url: str | None = None,
    thumb_offset: int | None = None,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    bms = service._require_write_bms(repo)
    return (instagram_client or InstagramClient()).publish_instagram_trial_reel(
        bms,
        ig_user_id=ig_user_id,
        video_url=video_url,
        graduation_strategy=graduation_strategy,
        caption=caption,
        share_to_feed=share_to_feed,
        cover_url=cover_url,
        thumb_offset=thumb_offset,
    )


def publish_instagram_carousel(
    ig_user_id: str,
    items: list[dict[str, Any]],
    *,
    caption: str | None = None,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    bms = service._require_write_bms(repo)
    return (instagram_client or InstagramClient()).publish_instagram_carousel(
        bms, ig_user_id=ig_user_id, items=items, caption=caption
    )


def publish_instagram_story(
    ig_user_id: str,
    media_url: str,
    *,
    media_type: str = "IMAGE",
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    bms = service._require_write_bms(repo)
    return (instagram_client or InstagramClient()).publish_instagram_story(
        bms, ig_user_id=ig_user_id, media_url=media_url, media_type=media_type
    )


def get_media_insights(
    media_id: str,
    *,
    metrics: list[str] | None = None,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    active_bms = service._resolve_active_bms(repo)
    if active_bms is not None:
        return (instagram_client or InstagramClient()).get_media_insights(
            active_bms, media_id=media_id, metrics=metrics
        )
    return {"media_id": media_id, "metrics": {}, "raw": []}


def get_account_insights(
    ig_user_id: str,
    *,
    period: str = "day",
    metrics: list[str] | None = None,
    since: int | str | None = None,
    until: int | str | None = None,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    active_bms = service._resolve_active_bms(repo)
    if active_bms is not None:
        return (instagram_client or InstagramClient()).get_account_insights(
            active_bms,
            ig_user_id=ig_user_id,
            period=period,
            metrics=metrics,
            since=since,
            until=until,
        )
    return {"ig_user_id": ig_user_id, "period": period, "metrics": {}, "raw": []}


def list_media_comments(
    media_id: str,
    *,
    limit: int = DEFAULT_META_LIMIT,
    cursor: str | None = None,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    active_bms = service._resolve_active_bms(repo)
    if active_bms is not None:
        return (instagram_client or InstagramClient()).list_media_comments(
            active_bms, media_id=media_id, limit=limit, cursor=cursor
        )

    validate_pagination_limit(limit)
    comments, validated_limit, next_cursor, has_more = service._paginate_mock_items(
        [], limit=limit, cursor=cursor
    )
    return {
        "media_id": media_id,
        "comments": comments,
        "total": 0,
        "limit": validated_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


def reply_instagram_comment(
    comment_id: str,
    message: str,
    *,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    bms = service._require_write_bms(repo)
    return (instagram_client or InstagramClient()).reply_instagram_comment(
        bms, comment_id=comment_id, message=message
    )


def moderate_instagram_comment(
    comment_id: str,
    action: str,
    *,
    repo: AdminRepository | None = None,
    instagram_client: InstagramClient | None = None,
) -> dict[str, Any]:
    bms = service._require_write_bms(repo)
    return (instagram_client or InstagramClient()).moderate_instagram_comment(
        bms, comment_id=comment_id, action=action
    )

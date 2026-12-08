"""Constantes, whitelists e helpers de resposta para a Instagram Graph API."""

from __future__ import annotations

from typing import Any

VALID_IG_MEDIA_TYPES: tuple[str, ...] = ("REELS", "VIDEO", "IMAGE", "CAROUSEL_ALBUM")
VALID_IG_STORY_MEDIA_TYPES: tuple[str, ...] = ("IMAGE", "VIDEO")
VALID_IG_TRIAL_GRADUATION_STRATEGIES: tuple[str, ...] = ("MANUAL", "SS_PERFORMANCE")
VALID_IG_RANK_SORT_BY: tuple[str, ...] = (
    "likes",
    "comments",
    "shares",
    "saved",
    "reach",
    "views",
)
INSIGHT_RANK_METRICS: dict[str, str] = {
    "shares": "shares",
    "saved": "saved",
    "reach": "reach",
    "views": "views",
}
VALID_IG_MEDIA_INSIGHT_METRICS: tuple[str, ...] = (
    "reach",
    "views",
    "likes",
    "comments",
    "shares",
    "saved",
    "total_interactions",
    "plays",
    "ig_reels_avg_watch_time",
    "ig_reels_video_view_total_time",
    "replies",
    "exits",
    "taps_forward",
    "taps_back",
)
VALID_IG_ACCOUNT_INSIGHT_METRICS: tuple[str, ...] = (
    "reach",
    "views",
    "profile_views",
    "accounts_engaged",
    "total_interactions",
    "likes",
    "comments",
    "shares",
    "saves",
    "follower_count",
)
VALID_IG_ACCOUNT_PERIODS: tuple[str, ...] = ("day", "week", "days_28", "lifetime")
VALID_IG_COMMENT_ACTIONS: tuple[str, ...] = ("hide", "unhide", "delete")


def extract_insight_map(data: dict[str, Any]) -> dict[str, Any]:
    """Converte resposta padrão `/insights` da Graph API em mapa `{metric_name: value}`."""
    result: dict[str, Any] = {}
    for entry in data.get("data", []):
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        values = entry.get("values")
        if isinstance(values, list) and values:
            first_val = values[0]
            if isinstance(first_val, dict) and "value" in first_val:
                result[name] = first_val["value"]
        elif "total_value" in entry and isinstance(entry["total_value"], dict):
            result[name] = entry["total_value"].get("value")
    return result

"""Cliente HTTP modular para Instagram Graph API (barrel package)."""

from __future__ import annotations

from meta_ads_mcp.instagram_client.base import InstagramClientBase
from meta_ads_mcp.instagram_client.insights_comments import (
    InstagramInsightsCommentsMixin,
)
from meta_ads_mcp.instagram_client.media import InstagramMediaMixin
from meta_ads_mcp.instagram_client.publishing import InstagramPublishingMixin


class InstagramClient(
    InstagramMediaMixin,
    InstagramPublishingMixin,
    InstagramInsightsCommentsMixin,
    InstagramClientBase,
):
    """Cliente da Instagram Graph API usando os tokens das BMs ativas."""


__all__ = ["InstagramClient"]

"""AniBT 订阅地址生成。"""
from typing import Any, Optional

from .constants import DEFAULT_BASE_URL, GLOBAL_RSS_PATH, ANIME_RSS_PATH, PROVIDER


def build_rss_url(
    bgm_id: Optional[int] = None,
    group_slug: Optional[str] = None,
    base_url: str = DEFAULT_BASE_URL,
) -> str:
    """按 bgmId/groupSlug 生成订阅地址；bgmId 为空 = 全局源。"""
    base = (base_url or DEFAULT_BASE_URL).rstrip("/")
    if not bgm_id:
        return f"{base}{GLOBAL_RSS_PATH}"

    url = f"{base}{ANIME_RSS_PATH}?bgmId={int(bgm_id)}"
    if group_slug and group_slug.strip():
        url += f"&groupSlug={group_slug.strip()}"
    return url


def resolve_feed_url(feed: Any) -> str:
    """Feed 取订阅地址：已有 url 直接用；AniBT 且 url 为空时按字段拼接。"""
    url = getattr(feed, "url", None)
    if url:
        return url

    provider = getattr(feed, "provider", None) or "generic"
    if provider != PROVIDER:
        return url or ""

    return build_rss_url(
        bgm_id=getattr(feed, "anibt_bgm_id", None),
        group_slug=getattr(feed, "anibt_group_slug", None),
    )

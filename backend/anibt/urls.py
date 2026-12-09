"""AniBT 订阅地址生成。"""
from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit, urlencode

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


def build_anime_feed_url(base_url: str, bgm_id: int) -> str:
    """从 AniBT 源 RSS 地址派生「按番」的 anime 订阅地址。

    纯 BGMID 直通订阅补全用：拿用户监控的 AniBT 源地址（如
    https://anibt.net/rss/magnets.xml）换算出该番的订阅地址：
        https://anibt.net/rss/anime.xml?bgmId=627648

    规则：保留 scheme+host+目录前缀，把末尾的 magnets.xml / anime.xml
    换成 anime.xml；查询串只保留 bgmId。
    """
    raw = (base_url or "").strip() or DEFAULT_BASE_URL
    parts = urlsplit(raw)
    scheme = parts.scheme or "https"
    netloc = parts.netloc
    path = parts.path or ""
    lower = path.lower()

    if lower.endswith("magnets.xml"):
        path = path[: -len("magnets.xml")] + "anime.xml"
    elif lower.endswith("anime.xml"):
        path = path[: -len("anime.xml")] + "anime.xml"
    elif lower.endswith(".xml") and "/" in path:
        # 其他 rss 文件名：同目录下换成 anime.xml
        path = path[: path.rfind("/") + 1] + "anime.xml"
    else:
        path = path.rstrip("/") + ANIME_RSS_PATH

    query = urlencode({"bgmId": str(int(bgm_id))})
    return urlunsplit((scheme, netloc, path, query, ""))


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

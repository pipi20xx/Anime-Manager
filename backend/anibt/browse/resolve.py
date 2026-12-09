"""解析 AniBT 站点基址。

优先使用用户已配置的 AniBT 源主机（兼容镜像/自定义域名），
没有则回退到 anibt.DEFAULT_BASE_URL。
"""
import logging
from typing import Optional
from urllib.parse import urlsplit

from sqlmodel import select

from anibt.constants import DEFAULT_BASE_URL, PROVIDER
from database import db
from models import Feed

logger = logging.getLogger(__name__)


def _origin(url: Optional[str]) -> str:
    """取 scheme://host（丢弃路径与查询串）。"""
    try:
        parts = urlsplit((url or "").strip())
    except Exception:  # noqa: BLE001
        return ""
    if parts.scheme and parts.netloc:
        return f"{parts.scheme}://{parts.netloc}"
    return ""


async def resolve_base_url() -> str:
    """返回用于拼接 RSS 的基址（不带尾斜杠）。"""
    try:
        async with db.session_scope():
            feeds = await db.all(Feed, select(Feed))
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[anibt.browse] 读取订阅源失败，使用默认基址: {exc}")
        return DEFAULT_BASE_URL

    # 1) 明确标记为 AniBT 来源的源
    for feed in feeds:
        if getattr(feed, "provider", "generic") == PROVIDER and (getattr(feed, "url", "") or "").strip():
            origin = _origin(feed.url)
            if origin:
                return origin

    # 2) 地址形如 AniBT RSS 的源（镜像兜底）
    for feed in feeds:
        url = (getattr(feed, "url", "") or "").strip()
        lower = url.lower()
        if "/rss/anime.xml" in lower or "/rss/magnets.xml" in lower:
            origin = _origin(url)
            if origin:
                return origin

    return DEFAULT_BASE_URL

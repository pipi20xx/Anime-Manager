"""抓取 AniBT 番剧 RSS 并解析为结构化条目。

与「补全订阅」同一套：拼接 anime.xml?bgmId=&groupSlug=，用 AniBT 命名空间解析，
并传入季度目录保证集号回卷/年份与订阅一致。
"""
import logging
from typing import Any, Dict, List, Optional

import httpx

from anibt.parser import parse_entries
from anibt.season_catalog import lookup_by_bgm
from anibt.urls import build_rss_url
from config_manager import ConfigManager

from .resolve import resolve_base_url

logger = logging.getLogger(__name__)

# 单次响应上限（防御超大响应）
_MAX_BYTES = 10 * 1024 * 1024


async def _load_catalog(bgm_id: int) -> Dict[int, Dict[str, Any]]:
    """取该番的季度目录信息（episodes/year），用于集号回卷与 year 填充。

    sort−ep 归一已统一放到共享的 parse_entries（按 bgmId 读 BGM 章节），这里只提供目录。
    """
    try:
        info = await lookup_by_bgm(bgm_id)
        if info:
            return {bgm_id: info}
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[anibt.browse] 读取季度目录失败 bgmId={bgm_id}: {exc}")
    return {}


async def fetch_anime_entries(bgm_id: int, group_slug: Optional[str] = None) -> Dict[str, Any]:
    """抓取该番（可选单组）RSS，返回 {base_url, fetched_url, entries}。"""
    base_url = await resolve_base_url()
    url = build_rss_url(bgm_id=bgm_id, group_slug=group_slug, base_url=base_url)
    catalog = await _load_catalog(bgm_id)
    proxy = ConfigManager.get_proxy("anibt")

    async with httpx.AsyncClient(proxy=proxy, timeout=30.0, follow_redirects=True) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        content = resp.content

    if len(content) > _MAX_BYTES:
        raise ValueError("AniBT RSS 响应过大，已拒绝解析")

    entries = await parse_entries(content, catalog=catalog or None)
    return {"base_url": base_url, "fetched_url": url, "entries": entries}

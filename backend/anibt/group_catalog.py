"""AniBT 字幕组目录缓存。

数据来源：GET https://anibt.net/api/subtitle-groups
返回：{ok, data: [{slug, name, status, totalReleases, totalAnimes, ...}]}

用途：订阅源表单里「字幕组标识」下拉选项。
缓存策略：拉一次写表，默认 7 天过期；失败沿用旧缓存。
"""
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx
from sqlmodel import select

from config_manager import ConfigManager
from database import db
from models import AnibtGroupCache

logger = logging.getLogger(__name__)

GROUPS_API_URL = "https://anibt.net/api/subtitle-groups"
DEFAULT_TTL_SECONDS = 7 * 24 * 3600


def _rows_to_items(rows: List[AnibtGroupCache]) -> List[Dict[str, Any]]:
    items = [
        {
            "slug": r.slug,
            "name": r.name,
            "status": r.status,
            "total_releases": r.total_releases,
            "total_animes": r.total_animes,
        }
        for r in rows
    ]
    items.sort(key=lambda x: -(x.get("total_releases") or 0))
    return items


async def _cached_items() -> Optional[List[Dict[str, Any]]]:
    async with db.session_scope():
        rows = await db.all(AnibtGroupCache)
    return _rows_to_items(rows) if rows else None


async def ensure_groups(force: bool = False, max_age: int = DEFAULT_TTL_SECONDS) -> List[Dict[str, Any]]:
    """返回字幕组列表（按发布数倒序）。

    - 缓存存在且未过期 → 直接读库；
    - 过期/为空 → 拉取 API 并写库；
    - 任何失败 → 沿用旧缓存；无旧缓存时返回 []。
    """
    try:
        now = datetime.now()

        async with db.session_scope():
            rows = await db.all(AnibtGroupCache)
        if rows and not force:
            newest = max((r.fetched_at for r in rows if r.fetched_at), default=None)
            if newest is not None and (now - newest).total_seconds() < max_age:
                return _rows_to_items(rows)

        proxy = ConfigManager.get_proxy("anibt")
        async with httpx.AsyncClient(proxy=proxy, timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(GROUPS_API_URL)
            resp.raise_for_status()
            data = resp.json()

        groups = (data or {}).get("data") if isinstance(data, dict) else None
        if not isinstance(groups, list) or not groups:
            return _rows_to_items(rows) if rows else []

        async with db.session_scope():
            for g in groups:
                if not isinstance(g, dict):
                    continue
                slug = g.get("slug")
                if not slug:
                    continue
                row = await db.get(AnibtGroupCache, slug)
                if row is None:
                    row = AnibtGroupCache(slug=slug)
                row.name = g.get("name")
                row.status = g.get("status")
                row.total_releases = g.get("totalReleases")
                row.total_animes = g.get("totalAnimes")
                row.fetched_at = now
                await db.save(row, audit=False)

        logger.info(f"[anibt] 字幕组目录已更新：{len(groups)} 个组")
        return await _cached_items() or []
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[anibt] 字幕组目录拉取失败（沿用旧缓存）: {exc}")
        cached = await _cached_items()
        return cached or []

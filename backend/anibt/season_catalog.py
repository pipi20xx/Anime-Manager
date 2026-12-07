"""AniBT 季度目录缓存。

数据来源：GET https://anibt.net/api/seasons/anime
返回结构：data.byWeekday[].animes[]，每个条目含 bgmId 与 episodes（本季总集数）。

用途：AniBT RSS 条目带的是“发布组连续编号”（如跨季时 49-60），而本季实际是 1-12。
用本季总集数做自动回卷：组号 > 本季总集数时，本地集号 = ((组号-1) % 本季总集数) + 1。

缓存策略：拉一次写表，默认 12 小时过期；失败沿用旧缓存（返回空映射时调用方按原集号处理）。
"""
import logging
from datetime import datetime
from typing import Dict, Optional

import httpx
from sqlmodel import select

from database import db
from models import AnibtSeasonCache

logger = logging.getLogger(__name__)

SEASON_API_URL = "https://anibt.net/api/seasons/anime"
DEFAULT_TTL_SECONDS = 7 * 24 * 3600  # 7 天过期；季度目录基本不变，降低对站点的请求压力


async def _fetch_raw() -> Optional[dict]:
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        resp = await client.get(SEASON_API_URL)
        resp.raise_for_status()
        return resp.json()


def _extract_mapping(data: Optional[dict]) -> Dict[int, int]:
    """从季度 API 响应提取 {bgm_id: episodes}。"""
    if not isinstance(data, dict):
        return {}
    payload = data.get("data")
    if not isinstance(payload, dict):
        return {}
    mapping: Dict[int, int] = {}
    for day in (payload.get("byWeekday") or []):
        if not isinstance(day, dict):
            continue
        for anime in (day.get("animes") or []):
            if not isinstance(anime, dict):
                continue
            try:
                bgm = anime.get("bgmId")
                eps = anime.get("episodes")
                if bgm is None or not eps:
                    continue
                mapping[int(bgm)] = int(eps)
            except (TypeError, ValueError):
                continue
    return mapping


async def ensure_catalog(force: bool = False, max_age: int = DEFAULT_TTL_SECONDS) -> Dict[int, int]:
    """返回 {bgm_id: episodes}。

    - 缓存存在且未过期 → 直接读库；
    - 过期/为空 → 拉取季度 API 并写库；
    - 任何失败 → 返回 {}（调用方按原集号处理，不阻塞 RSS 主流程）。
    """
    try:
        now = datetime.now()

        async with db.session_scope():
            rows = await db.all(AnibtSeasonCache)
        if rows and not force:
            newest = max((r.fetched_at for r in rows if r.fetched_at), default=None)
            if newest is not None and (now - newest).total_seconds() < max_age:
                return {r.bgm_id: r.episodes for r in rows if r.episodes}

        data = await _fetch_raw()
        mapping = _extract_mapping(data)
        if not mapping:
            return {}

        async with db.session_scope():
            for bgm, eps in mapping.items():
                row = await db.get(AnibtSeasonCache, bgm)
                if row is None:
                    row = AnibtSeasonCache(bgm_id=bgm)
                row.episodes = eps
                row.fetched_at = now
                await db.save(row, audit=False)

        logger.info(f"[anibt] 季度目录已更新：{len(mapping)} 个条目")
        return mapping
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[anibt] 季度目录拉取失败（沿用原集号）: {exc}")
        return {}

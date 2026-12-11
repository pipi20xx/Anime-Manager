"""AniBT 季度目录缓存。

数据来源：GET https://anibt.net/api/seasons/anime
返回结构：data.byWeekday[].animes[]，每个条目含 bgmId、episodes（本季总集数）、
seasonYear、seasonLabel、premiereDate 等。

用途：
1. 集号自动回卷：AniBT RSS 条目带“发布组连续编号”（如跨季时 49-60），
   用本季总集数回卷：组号 > 本季总集数时，本地集号 = ((组号-1) % 本季总集数) + 1；
2. year 填充：AniBT 条目本身没有年份，重命名模板里的 {year} 用这里的 seasonYear。

缓存策略：拉一次写表，默认 7 天过期；失败沿用旧缓存（返回空映射时调用方按原样处理）。
"""
import logging
from datetime import datetime
from typing import Any, Dict, Optional

import httpx
from sqlmodel import select

from config_manager import ConfigManager
from database import db
from models import AnibtSeasonCache

logger = logging.getLogger(__name__)

SEASON_API_URL = "https://anibt.net/api/seasons/anime"
DEFAULT_TTL_SECONDS = 7 * 24 * 3600  # 7 天过期；季度目录基本不变，降低对站点的请求压力


async def _fetch_raw() -> Optional[dict]:
    proxy = ConfigManager.get_proxy("anibt")
    async with httpx.AsyncClient(proxy=proxy, timeout=20.0, follow_redirects=True) as client:
        resp = await client.get(SEASON_API_URL)
        resp.raise_for_status()
        return resp.json()


def _rows_to_catalog(rows) -> Dict[int, Dict[str, Any]]:
    catalog: Dict[int, Dict[str, Any]] = {}
    for r in rows:
        if r.episodes:
            catalog[r.bgm_id] = {
                "episodes": r.episodes,
                "year": r.year,
                "season_label": r.season_label,
                "title": r.title,
            }
    return catalog


def _extract_catalog(data: Optional[dict]) -> Dict[int, Dict[str, Any]]:
    """从季度 API 响应提取 {bgm_id: {episodes, year, season_label, title}}。"""
    if not isinstance(data, dict):
        return {}
    payload = data.get("data")
    if not isinstance(payload, dict):
        return {}
    catalog: Dict[int, Dict[str, Any]] = {}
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
                year = anime.get("seasonYear")
                title_obj = anime.get("title") or {}
                title = (
                    title_obj.get("chinese")
                    or title_obj.get("primary")
                    or title_obj.get("english")
                    or title_obj.get("japanese")
                )
                catalog[int(bgm)] = {
                    "episodes": int(eps),
                    "year": int(year) if year is not None else None,
                    "season_label": anime.get("seasonLabel"),
                    "title": title,
                }
            except (TypeError, ValueError):
                continue
    return catalog


async def ensure_catalog(force: bool = False, max_age: int = DEFAULT_TTL_SECONDS) -> Dict[int, Dict[str, Any]]:
    """返回 {bgm_id: {episodes, year, season_label, title}}。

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
                return _rows_to_catalog(rows)

        data = await _fetch_raw()
        catalog = _extract_catalog(data)
        if not catalog:
            return {}

        async with db.session_scope():
            for bgm, info in catalog.items():
                row = await db.get(AnibtSeasonCache, bgm)
                if row is None:
                    row = AnibtSeasonCache(bgm_id=bgm)
                row.episodes = info.get("episodes")
                row.year = info.get("year")
                row.season_label = info.get("season_label")
                row.title = info.get("title")
                row.fetched_at = now
                await db.save(row, audit=False)

        logger.info(f"[anibt] 季度目录已更新：{len(catalog)} 个条目")
        return catalog
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[anibt] 季度目录拉取失败（沿用原集号）: {exc}")
        return {}


async def lookup_by_bgm(bgm_id: int, max_age: int = DEFAULT_TTL_SECONDS) -> Optional[Dict[str, Any]]:
    """按 bgmId 查询一部番的 episodes/year，三级策略：

    1. 本地 AniBT 季度目录缓存（未过期直接读）；
    2. AniBT 定向查询 GET /api/seasons/anime?bgmId=（成功则写缓存）；
    3. 项目内 BGM 统一 API（BangumiProvider，自带缓存）兜底：
       取 total_episodes 与 release_date 的年份，不写 AniBT 缓存。

    用于旧番/跨季番补齐集号回卷与 year；失败返回 None（按原集号处理）。
    """
    now = datetime.now()

    # 1. 本地缓存
    try:
        async with db.session_scope():
            row = await db.get(AnibtSeasonCache, bgm_id)
        if (
            row is not None
            and row.episodes
            and row.fetched_at is not None
            and (now - row.fetched_at).total_seconds() < max_age
        ):
            return {
                "episodes": row.episodes,
                "year": row.year,
                "season_label": row.season_label,
                "title": row.title,
            }
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[anibt] 读季度缓存失败 bgmId={bgm_id}: {exc}")

    # 2. AniBT 定向查询
    try:
        proxy = ConfigManager.get_proxy("anibt")
        async with httpx.AsyncClient(proxy=proxy, timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(SEASON_API_URL, params={"bgmId": bgm_id})
            resp.raise_for_status()
            data = resp.json()

        info = _extract_catalog(data).get(bgm_id)
        if info:
            async with db.session_scope():
                row = await db.get(AnibtSeasonCache, bgm_id)
                if row is None:
                    row = AnibtSeasonCache(bgm_id=bgm_id)
                row.episodes = info.get("episodes")
                row.year = info.get("year")
                row.season_label = info.get("season_label")
                row.title = info.get("title")
                row.fetched_at = now
                await db.save(row, audit=False)
            return info
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[anibt] 按 bgmId={bgm_id} 定向查询失败，尝试 BGM 兜底: {exc}")

    # 3. 项目内 BGM 统一 API 兜底（自带缓存）：total_episodes 可作回卷基数，同时补 year
    try:
        from recognition.data_provider.bangumi.client import BangumiProvider
        detail = await BangumiProvider.get_subject_details(bgm_id)
        if detail:
            episodes = detail.get("total_episodes") or None
            year = None
            release_date = detail.get("release_date")
            if release_date:
                try:
                    year = int(str(release_date)[:4])
                except (TypeError, ValueError):
                    year = None
            if episodes or year:
                return {
                    "episodes": episodes,
                    "year": year,
                    "season_label": None,
                    "title": detail.get("title"),
                }
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[anibt] BGM 兜底查询失败 bgmId={bgm_id}: {exc}")

    return None

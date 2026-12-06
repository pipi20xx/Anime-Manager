# -*- coding: utf-8 -*-
"""把锁定名称写回 SY1024（SYTMDB）的 patch-name 端点。

SY1024 用 patches 文件覆盖条目标题：
- 电视剧: PUT /api/items/tmdb-tv/{tmdb_id}/patch-name
- 电影:   PUT /api/items/tmdb-movies2/{tmdb_id}/patch-name

本模块只负责「把名称写过去」，失败只告警不抛出——写回 SY1024 是尽力而为，
绝不影响数据中心入库主流程。
"""

import logging
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

# SY1024 条目端点：tv -> tmdb-tv，movie -> tmdb-movies2
_PATCH_PATH = {"tv": "tmdb-tv", "movie": "tmdb-movies2"}


async def push_patch_name(addr: str, token: str, tmdb_id: str, media_type: str, name: str) -> bool:
    """PUT /api/items/{kind}/{tmdb_id}/patch-name 写入名称。

    返回 True 表示写回成功；False 表示跳过/失败（调用方忽略即可）。
    """
    kind = _PATCH_PATH.get(str(media_type or "").strip().lower())
    name = str(name or "").strip()
    if not kind or not addr or not name:
        return False

    # 地址补全复用 season_split.sytmdb_source.base_url（与读取/写回剧集组同一口径）
    from season_split.sytmdb_source import base_url as _sytmdb_base_url
    try:
        base = _sytmdb_base_url(addr)
    except ValueError as e:
        logger.warning(f"[SY1024名称写回] {e}")
        return False

    url = f"{base}/api/items/{kind}/{tmdb_id}/patch-name"
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.put(url, headers=headers, json={"name": name})
        if resp.status_code >= 400:
            logger.warning(
                f"[SY1024名称写回] {media_type}/{tmdb_id} 失败: HTTP {resp.status_code}: {resp.text[:200]}"
            )
            return False
        logger.info(f"[SY1024名称写回] {media_type}/{tmdb_id}: {name!r}")
        return True
    except Exception as e:
        logger.warning(f"[SY1024名称写回] {media_type}/{tmdb_id} 异常: {e}")
        return False

# -*- coding: utf-8 -*-
"""SYTMDB（sy1024 / 容器 emby-sytmdb）统一 HTTP 客户端。

项目里所有直连 SYTMDB 的 API 端点都收口到这里：

- ``GET  /api/items/tmdb-tv?has_episode_group=yes``  列出带剧集组的番
- ``GET  /api/tv/{tmdb_id}/episodegroup``            读取单个剧集组
- ``GET/POST/PUT /api/tv/{tmdb_id}/episodegroup``    写剧集组（GET 探活，缺失则 POST 创建后 PUT）
- ``GET  /api/items/override/metadata``              元数据全量快照
- ``PUT  /api/items/{tmdb-tv|tmdb-movies2}/{tmdb_id}/patch-name``  写锁定名称

地址补全、鉴权头、错误处理只在这里实现，业务侧不要再自己拼 URL / headers。
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Tuple

import httpx

logger = logging.getLogger(__name__)

DEFAULT_PORT = 8121
DEFAULT_PAGE_SIZE = 200

# media_type -> SYTMDB 条目端点
_PATCH_PATH = {"tv": "tmdb-tv", "movie": "tmdb-movies2"}


# ---------------------------------------------------------------------------
# 基础
# ---------------------------------------------------------------------------

def base_url(addr: str) -> str:
    """把配置里的地址补全成 http://host:port（无端口时按 SYTMDB 默认 8121）。

    - 只写 IP / 主机名时补 ``http://`` 与默认端口 8121
    - 已带端口或完整 URL 则原样保留；https 不补端口
    """
    text = (addr or "").strip().rstrip("/")
    if not text:
        raise ValueError("未配置 SYTMDB 地址（系统设置 → SYTMDB）")
    if "://" not in text:
        text = f"http://{text}"
    scheme, _, rest = text.partition("://")
    host = rest.split("/", 1)[0]
    tail = rest[len(host):]
    has_port = ":" in host.rsplit("]", 1)[-1]  # 兼容 IPv6 字面量
    # 只有 http / 裸主机名才补 SYTMDB 默认端口；https 不补（多半是反代在 443 上）
    if not has_port and scheme.lower() != "https":
        host = f"{host}:{DEFAULT_PORT}"
    return f"{scheme}://{host}{tail}"


def _headers(token: str = "") -> Dict[str, str]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def connection_from_config() -> Tuple[str, str]:
    """从系统配置读取 SYTMDB 地址与 Token。"""
    from config_manager import ConfigManager
    cfg = ConfigManager.get_config() or {}
    return (cfg.get("sytmdb_host") or "").strip(), (cfg.get("sytmdb_token") or "").strip()


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------

async def fetch_tmdb_tv_items(addr: str, token: str = "",
                              page_size: int = DEFAULT_PAGE_SIZE,
                              max_pages: int = 100) -> Tuple[List[dict], int]:
    """遍历 ``/api/items/tmdb-tv``，返回 (带剧集组的条目, 服务端报告的总数)。"""
    base = base_url(addr)
    items: List[dict] = []
    total = 0
    async with httpx.AsyncClient(timeout=30) as client:
        for page in range(1, max_pages + 1):
            params = {
                "page": page,
                "limit": page_size,
                "has_episode_group": "yes",  # 新版 SYTMDB 原生筛选；老版忽略
            }
            resp = await client.get(f"{base}/api/items/tmdb-tv",
                                    params=params, headers=_headers(token))
            resp.raise_for_status()
            data = resp.json() or {}
            batch = data.get("items") or []
            try:
                total = int(data.get("total_items") or total or 0)
            except (TypeError, ValueError):
                pass
            items.extend(batch)
            if not data.get("has_more") or not batch:
                break

    matched = [item for item in items
               if _truthy(item.get("has_episode_group")) and str(item.get("id") or "").strip()]
    return matched, total


async def fetch_episode_group(addr: str, token: str, tmdb_id: int) -> dict:
    """读取单个番的剧集组 JSON；不存在时返回空结构。"""
    base = base_url(addr)
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(f"{base}/api/tv/{int(tmdb_id)}/episodegroup",
                                headers=_headers(token))
        if resp.status_code == 404:
            return {"id": str(tmdb_id), "description": "", "groups": []}
        resp.raise_for_status()
        data = resp.json() or {}
    if isinstance(data, list):  # 个别版本直接返回分组数组
        data = {"groups": data}
    if not isinstance(data, dict):
        data = {}
    return data


async def fetch_override_metadata(addr: str, token: str = "") -> list:
    """读取 ``/api/items/override/metadata`` 的元数据快照。"""
    base = base_url(addr)
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(f"{base}/api/items/override/metadata", headers=_headers(token))
        resp.raise_for_status()
        return resp.json() or []


# ---------------------------------------------------------------------------
# 写入
# ---------------------------------------------------------------------------

async def write_episode_group(addr: str, token: str, tmdb_id: int, groups: List[dict]) -> dict:
    """写剧集组：GET 探活，404/异常则 POST 创建，再 PUT 覆盖 groups。"""
    url = f"{base_url(addr)}/api/tv/{int(tmdb_id)}/episodegroup"
    headers = _headers(token)

    async with httpx.AsyncClient(timeout=30) as client:
        probe = await client.get(url, headers=headers)
        if probe.status_code != 200:
            created = await client.post(url, headers=headers)
            if created.status_code >= 400:
                raise ValueError(f"SYTMDB 创建剧集组失败 HTTP {created.status_code}: {created.text[:200]}")
        resp = await client.put(url, headers=headers, json={"groups": groups})

    if resp.status_code >= 400:
        raise ValueError(f"SYTMDB 写入失败 HTTP {resp.status_code}: {resp.text[:200]}")
    return {
        "tmdb_id": int(tmdb_id),
        "groups": len(groups),
        "message": f"已写入 {len(groups)} 个剧集组",
        "response": resp.json() if resp.content else {},
    }


async def push_patch_name(addr: str, token: str, tmdb_id: str, media_type: str, name: str) -> bool:
    """PUT ``/api/items/{tmdb-tv|tmdb-movies2}/{tmdb_id}/patch-name`` 写入锁定名。

    失败只告警不抛出——写回 SYTMDB 是尽力而为，绝不影响入库主流程。
    """
    kind = _PATCH_PATH.get(str(media_type or "").strip().lower())
    name = str(name or "").strip()
    if not kind or not addr or not name:
        return False

    try:
        base = base_url(addr)
    except ValueError as e:
        logger.warning(f"[SYTMDB名称写回] {e}")
        return False

    url = f"{base}/api/items/{kind}/{tmdb_id}/patch-name"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.put(url, headers=_headers(token), json={"name": name})
        if resp.status_code >= 400:
            logger.warning(
                f"[SYTMDB名称写回] {media_type}/{tmdb_id} 失败: HTTP {resp.status_code}: {resp.text[:200]}"
            )
            return False
        logger.info(f"[SYTMDB名称写回] {media_type}/{tmdb_id}: {name!r}")
        return True
    except Exception as e:
        logger.warning(f"[SYTMDB名称写回] {media_type}/{tmdb_id} 异常: {e}")
        return False

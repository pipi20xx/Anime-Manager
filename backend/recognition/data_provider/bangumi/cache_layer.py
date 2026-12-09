"""
BGM 数据缓存策略组件 —— 统一「新鲜命中 / 陈旧降级 / 熔断退避 / SWR 后台刷新」。

设计目标
--------
1. 所有 BGM 接口共享一套缓存策略，避免在每个 get_xxx 里重复手写
   「查缓存 / 失败降级 / 重试 / 写缓存」这套样板代码。
2. 官方 API 故障时：**有旧缓存就无限期兜底**（不因过期而返回 None），
   只有「从未成功拉取过 + 拉取失败」的冷启动才返回 None。
3. 失败退避（进程级熔断）：API 挂掉期间不要每次请求都白等 10s 超时。
4. SWR + single-flight：陈旧命中时立即返回旧值、后台只刷新一次，
   用户永远不阻塞在官方 API 的超时上；恢复后自动回填。

策略常量集中在此文件维护，改一处全站生效。
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from typing import Any, Awaitable, Callable, Dict, List, Optional

from metadata.meta_cache import MetaCacheManager

logger = logging.getLogger("BgmCacheLayer")

# ==================== 可调策略（唯一策略点） ====================
DEFAULT_TTL_HOURS: float = 24 * 7     # 未显式指定时的新鲜期（小时）
BACKOFF_BASE_SECONDS: float = 60.0    # 首次失败后的冷却时长（秒）
BACKOFF_MAX_SECONDS: float = 900.0    # 冷却封顶（15 分钟）
SWR_DEFAULT: bool = True              # 陈旧命中时是否后台刷新（stale-while-revalidate）


class UpstreamError(Exception):
    """官方 API 服务级故障（网络 / 超时 / 5xx / 429）。

    注意：404 或「正常的空结果」不应抛此异常，否则会把熔断器误打开。
    """

    def __init__(self, status: Optional[int] = None, reason: str = ""):
        self.status = status
        self.reason = reason
        super().__init__(f"BGM upstream error status={status} reason={reason}")


class _CircuitBreaker:
    """进程级熔断器（BGM 故障是全站级别的，故用全局单例）。

    - 连续服务级失败 → 冷却指数递增（base → 2x → … → 封顶）。
    - 任一次成功 → 立即清零恢复。
    """

    def __init__(self, base: float = BACKOFF_BASE_SECONDS, max_delay: float = BACKOFF_MAX_SECONDS):
        self.base = base
        self.max_delay = max_delay
        self.fail_count = 0
        self._open_until = 0.0

    def in_cooldown(self) -> bool:
        return time.monotonic() < self._open_until

    def record_failure(self) -> float:
        self.fail_count += 1
        delay = min(self.base * (2 ** (self.fail_count - 1)), self.max_delay)
        self._open_until = time.monotonic() + delay
        return delay

    def record_success(self) -> None:
        self.fail_count = 0
        self._open_until = 0.0


_BREAKER = _CircuitBreaker()
_inflight: Dict[str, "asyncio.Task"] = {}


def _log(logs: Any, msg: str) -> None:
    if logs is None:
        return
    if hasattr(logs, "log"):
        logs.log(msg)
    elif isinstance(logs, list):
        logs.append(msg)


def _ensure_refresh(
    key: str,
    loader: Callable[[], Awaitable[Any]],
    ttl_hours: float,
    tag: str,
) -> "asyncio.Task":
    """确保该 key 至多只有一个刷新任务在跑（single-flight），返回该任务。

    任务内部吞掉异常：成功则写缓存并清熔断，失败则打开/加长熔断。
    调用方可以 await（冷启动同步取数），也可以忽略返回值（SWR 后台刷新）。
    """
    existing = _inflight.get(key)
    if existing is not None and not existing.done():
        return existing

    async def _run() -> Any:
        try:
            data = await loader()
            # loader 正常返回（含合法空结果）即认为上游可达
            _BREAKER.record_success()
            if data is not None:
                await MetaCacheManager.set_discover_cache(key, data, expire_hours=ttl_hours)
            return data
        except UpstreamError as e:
            delay = _BREAKER.record_failure()
            logger.warning(f"[BGM缓存] 上游失败({tag})，冷却 {delay:.0f}s（第 {_BREAKER.fail_count} 次）: {e}")
            return None
        except Exception as e:  # noqa: BLE001 — 任何异常都按上游失败处理
            delay = _BREAKER.record_failure()
            logger.warning(f"[BGM缓存] 刷新异常({tag})，冷却 {delay:.0f}s: {e}")
            return None
        finally:
            _inflight.pop(key, None)

    task = asyncio.create_task(_run())
    _inflight[key] = task
    return task


def _stale_desc(entry: Dict[str, Any]) -> str:
    updated = entry.get("updated_at")
    if not updated:
        return "陈旧时长未知"
    try:
        days = (datetime.now() - updated).total_seconds() / 86400
        if days >= 1:
            return f"已陈旧 {days:.1f} 天"
        return f"已陈旧 {days * 24:.1f} 小时"
    except Exception:
        return "陈旧时长未知"


async def cached_fetch(
    *,
    key: str,
    loader: Callable[[], Awaitable[Any]],
    ttl_hours: float = DEFAULT_TTL_HOURS,
    tag: str = "",
    logs: Any = None,
    accept: Optional[Callable[[Any], bool]] = None,
    on_hit: Optional[Callable[[Any], None]] = None,
    swr: bool = SWR_DEFAULT,
) -> Any:
    """统一的「新鲜命中 / 陈旧降级 / 熔断退避 / 后台刷新」缓存入口。

    :param key:       缓存键
    :param loader:    真正取数/组装；正常返回数据（可为空），服务级失败抛 UpstreamError
    :param ttl_hours: 新鲜期（小时）
    :param tag:       日志标识
    :param logs:      请求级日志载体（list 或带 .log 的对象），可为 None
    :param accept:    判断缓存内容是否满足本次调用（如 include_cast 缺 cast 时不接受）
    :param on_hit:    命中/降级时对返回结果的轻量加工（如 calendar 补 is_today）
    :param swr:       True=陈旧时立即返回旧值并后台刷新；False=陈旧时同步刷新
    """
    entry = await MetaCacheManager.get_discover_cache_entry(key)
    content = entry["content"] if entry is not None else None
    accepted = entry is not None and (accept is None or accept(entry["content"]))
    fresh = bool(entry is not None and entry.get("fresh"))
    tag = tag or key

    # A) 新鲜且可用 → 直接返回
    if accepted and fresh:
        _log(logs, f"┃ [BGM] ⚡️ 缓存命中 ({tag})")
        if on_hit:
            on_hit(content)
        return content

    # B) 有可接受的旧值（已过期）→ 陈旧兜底
    if accepted:
        _log(logs, f"┃ [BGM] 🗄️ 降级使用旧缓存 ({tag}, {_stale_desc(entry)})")
        if swr:
            if _BREAKER.in_cooldown():
                _log(logs, f"┃ [BGM] ⏳ 熔断冷却中，暂不请求官方 ({tag})")
            else:
                _ensure_refresh(key, loader, ttl_hours, tag)  # 后台单飞刷新，不阻塞
        else:
            # 同步刷新（调用方要求强刷新时才用）
            refreshed = await _ensure_refresh(key, loader, ttl_hours, tag)
            if refreshed is not None and (accept is None or accept(refreshed)):
                if on_hit:
                    on_hit(refreshed)
                return refreshed
        if on_hit:
            on_hit(content)
        return content

    # C) 没有可接受的缓存
    if _BREAKER.in_cooldown():
        if entry is not None:
            # 缓存存在但不满足 accept（如缺 cast）→ 作为最后兜底
            _log(logs, f"┃ [BGM] ⏳ 熔断中，返回部分旧值 ({tag})")
            if on_hit:
                on_hit(entry["content"])
            return entry["content"]
        _log(logs, f"┃ [BGM] ⏳ 熔断中且无缓存，放弃请求 ({tag})")
        return None

    # C1) 冷启动：同步等待拉取结果（single-flight 合并并发）
    if entry is None:
        return await _ensure_refresh(key, loader, ttl_hours, tag)

    # C2) 缓存存在但不满足 accept：同步刷新一次；失败则兜底部分旧值
    refreshed = await _ensure_refresh(key, loader, ttl_hours, tag)
    if refreshed is not None and (accept is None or accept(refreshed)):
        _log(logs, f"┃ [BGM] 🔄 刷新成功 ({tag})")
        if on_hit:
            on_hit(refreshed)
        return refreshed
    _log(logs, f"┃ [BGM] ⚠️ 刷新失败，返回部分旧值 ({tag})")
    if on_hit:
        on_hit(entry["content"])
    return entry["content"]


def breaker_status() -> Dict[str, Any]:
    """供调试/监控查看熔断状态。"""
    return {
        "fail_count": _BREAKER.fail_count,
        "in_cooldown": _BREAKER.in_cooldown(),
        "inflight": list(_inflight.keys()),
    }

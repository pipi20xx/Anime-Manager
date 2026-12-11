"""批量识别资源标题 → 归一识别事实（facts）。

复用全系统统一的识别入口 SearchService.recognize_title（与订阅补全同一套实现），
再用 torrent_manifest.facts.normalize_facts 收敛成清单/整理复用的白名单结构。
"""
import logging
from typing import Any, Dict, List, Optional

from torrent_manifest.facts import normalize_facts

logger = logging.getLogger(__name__)


def _to_facts(final: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """把识别 final_result 收敛成 facts 白名单结构；无身份（tmdb/bgm）返回空 dict。"""
    if not final:
        return {}
    raw = dict(final)
    # final_result 用 category（电影/剧集）表达类型，normalize_facts 只认 media_type
    if not raw.get("media_type"):
        raw["media_type"] = "movie" if raw.get("category") == "电影" else "tv"
    norm = normalize_facts(raw)
    return norm or {}


async def prepare_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """逐条识别；单条失败不中断整批，返回与入参等长的结果列表。"""
    from search_service import SearchService  # 延迟导入，避免启动期循环依赖

    results: List[Dict[str, Any]] = []
    for item in items:
        title = (item.get("title") or "").strip()
        facts: Dict[str, Any] = {}
        logs: List[str] = []
        recognized = False
        if title:
            try:
                final, logs = await SearchService.recognize_title(title, item.get("description"))
                facts = _to_facts(final)
                recognized = bool(facts.get("tmdb_id") or facts.get("bgm_id"))
            except Exception as exc:  # noqa: BLE001 —— 识别失败不应中断整批
                logger.warning(f"[resource.prepare] 识别失败: {title[:60]} - {exc}")
                logs = [f"识别异常: {exc}"]
        results.append(
            {
                "guid": item.get("guid") or item.get("link"),
                "title": item.get("title") or "",
                "link": item.get("link") or "",
                "fallback_link": item.get("fallback_link"),
                "size": item.get("size"),
                "recognized": recognized,
                "facts": facts,
                "logs": logs[-15:],
            }
        )
    return results

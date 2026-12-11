"""批量推送资源到下载客户端，可选写入种子清单。

与 AniBT 完全独立：只调用全局 Matcher.download（负责推送/去重/写清单），
facts 来自识别结果或用户手改。**不写 DownloadHistory、不写 TaskRecord。**
"""
import logging
from typing import Any, Dict, List

from clients.manager import ClientManager
from models import Rule
from rss_core.matcher import Matcher
from torrent_manifest.facts import normalize_facts

logger = logging.getLogger(__name__)


def _build_rule(req) -> Rule:
    """按请求构造一次性下载规则；保存路径为空时取客户端默认路径。"""
    save_path = req.save_path
    if not save_path:
        try:
            client = ClientManager.get_client(req.client_id)
            if client:
                save_path = (getattr(client, "config", {}) or {}).get("default_save_path")
        except Exception:  # noqa: BLE001
            pass
    return Rule(
        name="通用资源处理",
        enabled=True,
        target_client_id=req.client_id,
        save_path=save_path,
        category=req.category,
        tags=req.tags,
        paused=False,
    )


def _apply_offset(facts: Dict[str, Any], offset: Any) -> Dict[str, Any]:
    """按集数偏移调整单集集号（合集/无集号不处理）。"""
    if not offset:
        return facts
    if facts.get("is_batch"):
        return facts
    episode = facts.get("episode")
    try:
        num = int(str(episode).strip()) if episode is not None else None
    except (TypeError, ValueError):
        num = None
    if num is None:
        return facts
    adjusted = dict(facts)
    adjusted["episode"] = str(num + int(offset))
    return adjusted


async def push_items(req) -> List[Dict[str, Any]]:
    """逐条推送，返回 [{guid, title, ok, info_hash, message}]。

    单条失败不影响其它条目；缺少身份（无 tmdb/bgm）的条目直接跳过并给出原因。
    """
    rule = _build_rule(req)
    results: List[Dict[str, Any]] = []

    for item in req.items:
        key = item.guid or item.link
        facts = normalize_facts(dict(item.facts or {}))
        if facts is None:
            results.append(
                {
                    "guid": key,
                    "title": item.title,
                    "ok": False,
                    "info_hash": None,
                    "message": "缺少身份（需 TMDB ID 或 BGM ID），已跳过",
                }
            )
            continue

        facts = _apply_offset(facts, item.episode_offset)

        entry = {
            "title": item.title,
            "link": item.link,
            "guid": item.guid,
            "fallback_link": item.fallback_link,
        }
        file_overrides: List[Dict[str, Any]] = []
        for override in item.file_overrides or []:
            try:
                file_overrides.append(override.model_dump())
            except AttributeError:
                file_overrides.append(dict(override))

        try:
            ok, info_hash, error_msg = await Matcher.download(
                entry,
                rule,
                task_id=None,
                feed_id=None,
                facts=facts,
                force_manifest=bool(req.manifest),
                manifest_file_overrides=file_overrides or None,
            )
        except Exception as exc:  # noqa: BLE001
            ok, info_hash, error_msg = False, None, str(exc)

        results.append(
            {
                "guid": key,
                "title": item.title,
                "ok": bool(ok),
                "info_hash": info_hash,
                "message": "" if ok else (error_msg or "推送失败"),
            }
        )

    return results

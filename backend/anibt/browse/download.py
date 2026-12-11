"""AniBT 一次性下载：把选中的种子逐条推送到下载客户端。

逐条独立：单条失败不影响其它；成功条目写 DownloadHistory，
种子清单由 Matcher.download(force_manifest=True) 无条件写入。
"""
import logging
from typing import Any, Dict, List, Optional

from database import db
from models import DownloadHistory, Rule
from rss_core.matcher import Matcher

logger = logging.getLogger(__name__)


def _apply_overrides(facts: Dict[str, Any], req) -> Dict[str, Any]:
    """把用户在最后一步设置的识别锁定（TMDB ID / 类型 / 季度）覆盖进站点事实。

    种子清单会随之写入 tmdb_id/season/media_type，整理时即可锁定 TMDB 身份重命名。
    """
    out = dict(facts)
    title = (getattr(req, "title", None) or "").strip()
    if title:
        out["title"] = title
    tmdb_id = (getattr(req, "tmdb_id", None) or "").strip()
    if tmdb_id:
        out["tmdb_id"] = tmdb_id
    media_type = (getattr(req, "media_type", None) or "").strip()
    if media_type in ("tv", "movie"):
        out["media_type"] = media_type
    season = getattr(req, "season", None)
    if season is not None:
        try:
            out["season"] = int(season)
        except (TypeError, ValueError):
            pass
    return out


def _apply_offset(facts: Dict[str, Any], offset: Optional[int]) -> Dict[str, Any]:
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


def _build_rule(req) -> Rule:
    save_path = req.save_path
    if not save_path:
        # 未指定保存路径时取客户端默认，避免把 None 传给下载客户端
        try:
            from clients.manager import ClientManager

            client = ClientManager.get_client(req.client_id)
            if client:
                save_path = (getattr(client, "config", {}) or {}).get("default_save_path")
        except Exception:  # noqa: BLE001
            pass
    return Rule(
        name="AniBT 一次性下载",
        enabled=True,
        target_client_id=req.client_id,
        save_path=save_path,
        category=req.category,
        tags=req.tags,
        paused=False,
    )


async def _record_history(req, item, info_hash: Optional[str]) -> None:
    try:
        async with db.session_scope():
            row = DownloadHistory(
                guid=item.guid or info_hash or item.link,
                title=item.title or "",
                feed_id=None,
                rule_id=None,
                download_client_id=req.client_id,
                info_hash=info_hash,
                state="Success",
            )
            await db.save(row, audit=False)
    except Exception as exc:  # noqa: BLE001 —— 记录失败不影响下载主流程
        logger.warning(f"[anibt.browse] 写下载历史失败（忽略）: {exc}")


async def download_seeds(bgm_id: int, req, task_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """逐条推送，返回 [{guid, ok, adopted, info_hash, message}]。"""
    rule = _build_rule(req)
    results: List[Dict[str, Any]] = []

    for item in req.seeds or []:
        facts = _apply_offset(_apply_overrides(dict(item.facts or {}), req), req.episode_offset)
        entry = {
            "title": item.title,
            "link": item.link,
            "guid": item.guid,
            "fallback_link": item.fallback_link,
        }
        file_overrides = []
        for override in (item.file_overrides or []):
            try:
                file_overrides.append(override.model_dump())
            except AttributeError:
                file_overrides.append(dict(override))
        try:
            ok, info_hash, error_msg = await Matcher.download(
                entry,
                rule,
                task_id=task_id,
                feed_id=None,
                facts=facts,
                force_manifest=bool(req.manifest),
                manifest_file_overrides=file_overrides or None,
                proxy_service="anibt",
            )
        except Exception as exc:  # noqa: BLE001
            ok, info_hash, error_msg = False, None, str(exc)

        if ok:
            await _record_history(req, item, info_hash)

        results.append(
            {
                "guid": item.guid or item.link,
                "title": item.title,
                "ok": bool(ok),
                "adopted": False,
                "info_hash": info_hash,
                "message": "" if ok else (error_msg or "推送失败"),
            }
        )

    return results

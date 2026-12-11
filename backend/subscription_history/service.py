"""订阅历史业务编排层。

对外提供：
- record(...)        订阅事件统一入口：写状态表(UPSERT) + 追加事件表
- list_events(...)   历史列表（分页/筛选）
- get_event(...)     事件详情
- timeline(...)      单部番时间线
- stats(...)         统计

把「识别结果/条目标题/订阅对象」归一成状态与事件字段，避免各写入点重复拼装。
"""
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlmodel import select, func, delete

from database import db
from models import SubscriptionHistoryEvent, SubscriptionEpisodeState, TorrentManifest

from . import state_repo, event_repo
from .constants import EVENT_STATE_MAP, is_downloaded_state

logger = logging.getLogger("SubscriptionHistory")

# 订阅快照里保留的配置字段（审计用）
_SNAPSHOT_FIELDS = (
    "media_type", "season", "start_episode", "end_episode", "auto_fill",
    "target_feeds", "target_client_id", "save_path", "category", "tags",
    "quality_profile_id", "filter_res", "filter_team", "filter_source", "filter_codec",
    "filter_audio", "filter_sub", "filter_effect", "filter_platform",
    "include_keywords", "exclude_keywords", "bangumi_id",
)

_SPEC_FIELDS = (
    "resolution", "team", "source", "video_encode", "audio_encode",
    "subtitle", "video_effect", "platform",
)


def _first(*values):
    for v in values:
        if v is not None and v != "":
            return v
    return None


def _to_int(value, default=None):
    try:
        if value is None or value == "":
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def _snapshot(sub) -> Optional[Dict[str, Any]]:
    if sub is None:
        return None
    data = {}
    for key in _SNAPSHOT_FIELDS:
        val = getattr(sub, key, None)
        if val is not None and val != "":
            data[key] = val
    return data or None


class SubscriptionHistoryService:
    # ---------------- 写入 ----------------
    @staticmethod
    async def record(
        event_type: str,
        *,
        subscription=None,
        recognition: Optional[Dict[str, Any]] = None,
        item: Optional[Dict[str, Any]] = None,
        trigger: Optional[str] = None,
        task_id: Optional[str] = None,
        matched_by: Optional[str] = None,
        season: Optional[int] = None,
        episode: Optional[int] = None,
        end_episode: Optional[int] = None,
        is_batch: Optional[bool] = None,
        info_hash: Optional[str] = None,
        quality_score: Optional[int] = None,
        quality_profile_id: Optional[int] = None,
        client_id: Optional[str] = None,
        save_path: Optional[str] = None,
        download_state: Optional[str] = None,
        error_message: Optional[str] = None,
        torrent_filename: Optional[str] = None,
        torrent_size: Optional[int] = None,
        episode_title: Optional[str] = None,
        feed_title: Optional[str] = None,
        event_at: Optional[datetime] = None,
        update_state: bool = True,
        persist_event: bool = True,
    ) -> Optional[SubscriptionHistoryEvent]:
        """订阅事件统一入口：UPSERT 状态表 + 追加事件表。"""
        rec = recognition or {}
        it = item or {}
        sub = subscription

        tmdb_id = _first(rec.get("tmdb_id"), getattr(sub, "tmdb_id", None))
        bgm_id = _first(rec.get("bgm_id"), getattr(sub, "bangumi_id", None))
        tmdb_id = str(tmdb_id) if tmdb_id else None
        bgm_id = str(bgm_id) if bgm_id else None

        category = rec.get("category")
        media_type = _first(
            rec.get("media_type"),
            "movie" if category == "电影" else ("tv" if category == "剧集" else None),
            getattr(sub, "media_type", None),
            "tv",
        )
        anime_title = _first(rec.get("bgm_title"), rec.get("title"), getattr(sub, "title", None))
        anime_title_original = _first(rec.get("anime_title_original"), rec.get("original_title"))
        release_title = _first(it.get("title"), rec.get("rss_title"))
        year = _first(rec.get("year"), getattr(sub, "year", None))
        poster_path = _first(rec.get("poster_path"), getattr(sub, "poster_path", None))
        secondary_category = rec.get("secondary_category")

        season_eff = _to_int(_first(season, rec.get("season")), 1)
        episode_eff = _to_int(_first(episode, rec.get("episode")), 0) or 0
        is_batch_eff = bool(_first(is_batch, rec.get("is_batch"), False))
        end_ep_eff = _to_int(_first(end_episode, rec.get("end_episode")))

        specs = {f: rec.get(f) for f in _SPEC_FIELDS}

        # 1) 状态表 UPSERT
        state = EVENT_STATE_MAP.get(event_type)
        if update_state and state is not None and (tmdb_id or bgm_id):
            try:
                await state_repo.upsert_state(
                    tmdb_id, media_type, season_eff, episode_eff,
                    bgm_id=bgm_id,
                    state=state,
                    subscription_id=getattr(sub, "id", None),
                    info_hash=info_hash,
                    quality_score=quality_score,
                    is_batch=is_batch_eff,
                    end_episode=end_ep_eff,
                    anime_title=anime_title,
                    anime_title_original=anime_title_original,
                    year=year,
                    poster_path=poster_path,
                    secondary_category=secondary_category,
                    title=release_title,
                    quality_profile_id=quality_profile_id,
                    client_id=client_id,
                    save_path=save_path,
                    torrent_filename=torrent_filename,
                    torrent_size=torrent_size,
                    guid=it.get("guid"),
                    feed_id=it.get("feed_id"),
                    **specs,
                )
            except Exception as e:  # noqa: BLE001
                logger.error(f"[订阅历史] 状态写入失败 {anime_title} S{season_eff}E{episode_eff}: {e}")

        # 2) 事件表追加
        if not persist_event:
            return None
        try:
            return await event_repo.append_event(
                event_type,
                event_at=event_at,
                trigger=trigger,
                task_id=task_id,
                matched_by=matched_by,
                subscription_id=getattr(sub, "id", None),
                subscription_title=getattr(sub, "title", None),
                settings_snapshot=_snapshot(sub),
                tmdb_id=tmdb_id,
                bgm_id=bgm_id,
                media_type=media_type,
                anime_title=anime_title,
                anime_title_original=anime_title_original,
                year=year,
                poster_path=poster_path,
                category=category,
                season=season_eff,
                episode=episode_eff,
                end_episode=end_ep_eff,
                is_batch=is_batch_eff,
                episode_title=episode_title,
                release_title=release_title,
                quality_score=quality_score,
                quality_profile_id=quality_profile_id,
                info_hash=info_hash,
                torrent_filename=torrent_filename,
                torrent_size=torrent_size,
                client_id=client_id,
                save_path=save_path,
                download_state=download_state,
                error_message=error_message,
                guid=it.get("guid"),
                feed_id=it.get("feed_id"),
                feed_title=feed_title,
                pub_date=it.get("pub_date"),
                **specs,
            )
        except Exception as e:  # noqa: BLE001
            logger.error(f"[订阅历史] 事件写入失败 {anime_title} S{season_eff}E{episode_eff}: {e}")
            return None

    # 便于其它模块直接写状态（不产生事件）
    @staticmethod
    async def upsert_state(*args, **kwargs):
        return await state_repo.upsert_state(*args, **kwargs)

    # ---------------- 查询 ----------------
    @staticmethod
    async def list_events(**kwargs) -> Tuple[List[SubscriptionHistoryEvent], int]:
        return await event_repo.query_events(**kwargs)

    @staticmethod
    async def get_event(event_id: int) -> Optional[SubscriptionHistoryEvent]:
        return await event_repo.get_event(event_id)

    @staticmethod
    async def timeline(tmdb_id=None, bgm_id=None, limit: int = 200) -> List[SubscriptionHistoryEvent]:
        return await event_repo.list_by_identity(tmdb_id=tmdb_id, bgm_id=bgm_id, limit=limit)

    @staticmethod
    async def enrich_events(rows: List[SubscriptionHistoryEvent]) -> List[Dict[str, Any]]:
        """把事件的种子文件名/大小从 torrent_manifest 补全（info_hash 关联），并补全下载客户端名称。"""
        hashes = [r.info_hash for r in rows if getattr(r, "info_hash", None)]
        manifests = {}
        if hashes:
            async with db.session_scope():
                ms = await db.all(
                    TorrentManifest,
                    select(TorrentManifest).where(TorrentManifest.info_hash.in_(hashes)),
                )
            manifests = {m.info_hash: m for m in (ms or [])}

        # 下载客户端 ID -> 名称 映射（用于展示，配置变更/删除时回退为空）
        client_map: Dict[str, str] = {}
        try:
            from clients.manager import ClientManager
            for c in ClientManager.get_all_clients():
                cid = c.get("id")
                if cid:
                    client_map[cid] = c.get("name") or cid
        except Exception:
            pass

        out: List[Dict[str, Any]] = []
        for r in rows:
            d = r.model_dump()
            # 下载客户端名称
            cid = d.get("client_id")
            d["client_name"] = client_map.get(cid) if cid else None
            h = getattr(r, "info_hash", None)
            m = manifests.get(h) if h else None
            if m:
                if not d.get("torrent_filename"):
                    d["torrent_filename"] = m.root_name
                total = 0
                for f in (m.files or []):
                    try:
                        total += int(f.get("size") or 0)
                    except (TypeError, ValueError):
                        pass
                if not d.get("torrent_size") and total:
                    d["torrent_size"] = total
                d["manifest_files_count"] = len(m.files or [])
            out.append(d)
        return out

    @staticmethod
    async def purge_old_events(days: int) -> int:
        """删除超过保留天数的历史事件（0/负数 = 不清理）。"""
        if not days or days <= 0:
            return 0
        from datetime import timedelta
        cutoff = datetime.now() - timedelta(days=days)
        async with db.session_scope() as session:
            result = await session.execute(
                delete(SubscriptionHistoryEvent).where(SubscriptionHistoryEvent.event_at < cutoff)
            )
            await session.commit()
            try:
                return result.rowcount or 0
            except Exception:
                return 0

    @staticmethod
    async def stats(
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        event_type: Optional[str] = None,
        keyword: Optional[str] = None,
    ) -> Dict[str, Any]:
        from sqlalchemy import or_

        def _apply(stmt):
            """把当前筛选条件（时间 / 事件类型 / 关键词）应用到统计语句。"""
            if start_time is not None:
                stmt = stmt.where(SubscriptionHistoryEvent.event_at >= start_time)
            if end_time is not None:
                stmt = stmt.where(SubscriptionHistoryEvent.event_at <= end_time)
            if event_type:
                stmt = stmt.where(SubscriptionHistoryEvent.event_type == event_type)
            if keyword and keyword.strip():
                like = f"%{keyword.strip()}%"
                stmt = stmt.where(or_(
                    SubscriptionHistoryEvent.anime_title.ilike(like),
                    SubscriptionHistoryEvent.release_title.ilike(like),
                    SubscriptionHistoryEvent.subscription_title.ilike(like),
                ))
            return stmt

        async with db.session_scope():
            stmt = select(SubscriptionHistoryEvent.event_type, func.count()).group_by(SubscriptionHistoryEvent.event_type)
            stmt = _apply(stmt)
            rows = (await db.execute(stmt)).all()
            by_type = {r[0]: int(r[1]) for r in rows if r and r[0]}

            # 按番 TOP
            top_stmt = (
                select(
                    SubscriptionHistoryEvent.anime_title,
                    SubscriptionHistoryEvent.tmdb_id,
                    SubscriptionHistoryEvent.bgm_id,
                    func.count().label("cnt"),
                )
                .group_by(
                    SubscriptionHistoryEvent.anime_title,
                    SubscriptionHistoryEvent.tmdb_id,
                    SubscriptionHistoryEvent.bgm_id,
                )
                .order_by(func.count().desc())
                .limit(10)
            )
            top_stmt = _apply(top_stmt)
            top_rows = (await db.execute(top_stmt)).all()
            top = [
                {"title": r[0], "tmdb_id": r[1], "bgm_id": r[2], "count": int(r[3])}
                for r in top_rows
            ]

        total = sum(by_type.values())
        return {
            "total": total,
            "by_type": by_type,
            "top_anime": top,
        }

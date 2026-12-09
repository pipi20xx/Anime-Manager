"""订阅历史事件流水（subscription_history_events）的数据访问层。

只负责追加事件与查询，不含业务编排。
"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlmodel import select, and_, or_, func

from database import db
from models import SubscriptionHistoryEvent


def _range_condition(model, field, start, end):
    conds = []
    if start is not None:
        conds.append(field >= start)
    if end is not None:
        conds.append(field <= end)
    return and_(*conds) if conds else None


async def append_event(
    event_type: str,
    *,
    event_at: Optional[datetime] = None,
    trigger: Optional[str] = None,
    task_id: Optional[str] = None,
    matched_by: Optional[str] = None,
    subscription_id: Optional[int] = None,
    subscription_title: Optional[str] = None,
    settings_snapshot: Optional[Dict[str, Any]] = None,
    tmdb_id: Optional[str] = None,
    bgm_id: Optional[str] = None,
    media_type: Optional[str] = None,
    anime_title: Optional[str] = None,
    anime_title_original: Optional[str] = None,
    year: Optional[str] = None,
    poster_path: Optional[str] = None,
    category: Optional[str] = None,
    season: Optional[int] = None,
    episode: Optional[int] = None,
    end_episode: Optional[int] = None,
    is_batch: Optional[bool] = None,
    episode_title: Optional[str] = None,
    release_title: Optional[str] = None,
    resolution: Optional[str] = None,
    team: Optional[str] = None,
    source: Optional[str] = None,
    video_encode: Optional[str] = None,
    audio_encode: Optional[str] = None,
    subtitle: Optional[str] = None,
    video_effect: Optional[str] = None,
    platform: Optional[str] = None,
    quality_score: Optional[int] = None,
    quality_profile_id: Optional[int] = None,
    info_hash: Optional[str] = None,
    torrent_filename: Optional[str] = None,
    torrent_size: Optional[int] = None,
    client_id: Optional[str] = None,
    save_path: Optional[str] = None,
    download_state: Optional[str] = None,
    error_message: Optional[str] = None,
    guid: Optional[str] = None,
    feed_id: Optional[int] = None,
    feed_title: Optional[str] = None,
    pub_date: Optional[str] = None,
) -> SubscriptionHistoryEvent:
    ev = SubscriptionHistoryEvent(
        event_type=event_type,
        event_at=event_at or datetime.now(),
        trigger=trigger,
        task_id=task_id,
        matched_by=matched_by,
        subscription_id=subscription_id,
        subscription_title=subscription_title,
        settings_snapshot=settings_snapshot,
        tmdb_id=tmdb_id,
        bgm_id=bgm_id,
        media_type=media_type,
        anime_title=anime_title,
        anime_title_original=anime_title_original,
        year=year,
        poster_path=poster_path,
        category=category,
        season=season,
        episode=episode,
        end_episode=end_episode,
        is_batch=is_batch,
        episode_title=episode_title,
        release_title=release_title,
        resolution=resolution,
        team=team,
        source=source,
        video_encode=video_encode,
        audio_encode=audio_encode,
        subtitle=subtitle,
        video_effect=video_effect,
        platform=platform,
        quality_score=quality_score,
        quality_profile_id=quality_profile_id,
        info_hash=info_hash,
        torrent_filename=torrent_filename,
        torrent_size=torrent_size,
        client_id=client_id,
        save_path=save_path,
        download_state=download_state,
        error_message=error_message,
        guid=guid,
        feed_id=feed_id,
        feed_title=feed_title,
        pub_date=pub_date,
    )
    async with db.session_scope():
        return await db.save(ev, audit=False)


async def query_events(
    *,
    event_type: Optional[str] = None,
    tmdb_id: Optional[str] = None,
    bgm_id: Optional[str] = None,
    keyword: Optional[str] = None,
    season: Optional[int] = None,
    episode: Optional[int] = None,
    feed_id: Optional[int] = None,
    subscription_id: Optional[int] = None,
    resolution: Optional[str] = None,
    team: Optional[str] = None,
    has_hash: Optional[bool] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    limit: int = 50,
    offset: int = 0,
):
    """返回 (rows, total)。按事件时间倒序。"""
    conds = []
    if event_type:
        conds.append(SubscriptionHistoryEvent.event_type == event_type)
    if tmdb_id:
        conds.append(SubscriptionHistoryEvent.tmdb_id == str(tmdb_id))
    if bgm_id:
        conds.append(SubscriptionHistoryEvent.bgm_id == str(bgm_id))
    if keyword:
        like = f"%{keyword}%"
        conds.append(or_(
            SubscriptionHistoryEvent.anime_title.ilike(like),
            SubscriptionHistoryEvent.release_title.ilike(like),
            SubscriptionHistoryEvent.subscription_title.ilike(like),
        ))
    if season is not None:
        conds.append(SubscriptionHistoryEvent.season == season)
    if episode is not None:
        conds.append(SubscriptionHistoryEvent.episode == episode)
    if feed_id is not None:
        conds.append(SubscriptionHistoryEvent.feed_id == feed_id)
    if subscription_id is not None:
        conds.append(SubscriptionHistoryEvent.subscription_id == subscription_id)
    if resolution:
        conds.append(SubscriptionHistoryEvent.resolution == resolution)
    if team:
        conds.append(SubscriptionHistoryEvent.team == team)
    if has_hash is True:
        conds.append(SubscriptionHistoryEvent.info_hash.is_not(None))
    elif has_hash is False:
        conds.append(SubscriptionHistoryEvent.info_hash.is_(None))
    rng = _range_condition(SubscriptionHistoryEvent, SubscriptionHistoryEvent.event_at, start_time, end_time)
    if rng is not None:
        conds.append(rng)

    where = and_(*conds) if conds else None
    async with db.session_scope():
        count_stmt = select(func.count()).select_from(SubscriptionHistoryEvent)
        rows_stmt = select(SubscriptionHistoryEvent)
        if where is not None:
            count_stmt = count_stmt.where(where)
            rows_stmt = rows_stmt.where(where)
        total = (await db.execute(count_stmt)).scalar() or 0
        rows_stmt = rows_stmt.order_by(SubscriptionHistoryEvent.event_at.desc()).offset(offset).limit(limit)
        rows = await db.all(SubscriptionHistoryEvent, rows_stmt)
    return rows or [], int(total)


async def get_event(event_id: int) -> Optional[SubscriptionHistoryEvent]:
    async with db.session_scope():
        return await db.get(SubscriptionHistoryEvent, event_id)


async def list_by_identity(tmdb_id=None, bgm_id=None, limit: int = 200) -> List[SubscriptionHistoryEvent]:
    conds = []
    if tmdb_id:
        conds.append(SubscriptionHistoryEvent.tmdb_id == str(tmdb_id))
    if bgm_id:
        conds.append(SubscriptionHistoryEvent.bgm_id == str(bgm_id))
    if not conds:
        return []
    stmt = (
        select(SubscriptionHistoryEvent)
        .where(or_(*conds))
        .order_by(SubscriptionHistoryEvent.event_at.desc())
        .limit(limit)
    )
    async with db.session_scope():
        return await db.all(SubscriptionHistoryEvent, stmt) or []

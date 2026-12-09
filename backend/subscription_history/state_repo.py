"""订阅集状态台账（subscription_episode_states）的数据访问层。

只做状态表的读写与 UPSERT，不含业务编排（编排在 service.py）。
"""
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlmodel import and_, delete, or_, select

from database import db
from models import SubscriptionEpisodeState

from .constants import DOWNLOADED_STATES, STATE_NOTIFIED

logger = logging.getLogger("SubscriptionHistory.StateRepo")

# upsert 时允许写入的富字段（值为 None 时不清空已有值）
_RICH_FIELDS = (
    "anime_title", "anime_title_original", "year", "poster_path", "secondary_category",
    "title", "resolution", "team", "source", "video_encode", "audio_encode",
    "subtitle", "video_effect", "platform", "quality_profile_id",
    "torrent_filename", "torrent_size", "client_id", "save_path", "guid", "feed_id",
)


def identity_condition(tmdb_id=None, bgm_id=None):
    """tmdb_id 或 bgm_id 任一命中即视为同一身份；都没有则返回 None。"""
    conds = []
    if tmdb_id:
        conds.append(SubscriptionEpisodeState.tmdb_id == str(tmdb_id))
    if bgm_id:
        conds.append(SubscriptionEpisodeState.bgm_id == str(bgm_id))
    return or_(*conds) if conds else None


def downloaded_condition():
    return SubscriptionEpisodeState.state.in_(DOWNLOADED_STATES)


def _episode_condition(tmdb_id, media_type, season, episode, bgm_id=None):
    ident = identity_condition(tmdb_id, bgm_id)
    if ident is None:
        return None
    return and_(
        ident,
        SubscriptionEpisodeState.media_type == media_type,
        SubscriptionEpisodeState.season == int(season or 0),
        SubscriptionEpisodeState.episode == int(episode or 0),
    )


async def get_state(tmdb_id, media_type, season, episode, bgm_id=None) -> Optional[SubscriptionEpisodeState]:
    cond = _episode_condition(tmdb_id, media_type, season, episode, bgm_id)
    if cond is None:
        return None
    async with db.session_scope():
        return await db.first(SubscriptionEpisodeState, select(SubscriptionEpisodeState).where(cond))


async def is_downloaded(tmdb_id, media_type, season, episode, bgm_id=None) -> bool:
    cond = _episode_condition(tmdb_id, media_type, season, episode, bgm_id)
    if cond is None:
        return False
    stmt = select(SubscriptionEpisodeState).where(and_(cond, downloaded_condition()))
    async with db.session_scope():
        return await db.first(SubscriptionEpisodeState, stmt) is not None


async def list_states(tmdb_id, media_type, bgm_id=None, only_downloaded: bool = True) -> List[SubscriptionEpisodeState]:
    ident = identity_condition(tmdb_id, bgm_id)
    if ident is None:
        return []
    cond = and_(ident, SubscriptionEpisodeState.media_type == media_type)
    if only_downloaded:
        cond = and_(cond, downloaded_condition())
    async with db.session_scope():
        return await db.all(SubscriptionEpisodeState, select(SubscriptionEpisodeState).where(cond))


async def delete_states(tmdb_id, media_type, bgm_id=None) -> int:
    """删除某作品的集状态（清空下载记录）。事件历史不受影响。"""
    ident = identity_condition(tmdb_id, bgm_id)
    if ident is None:
        return 0
    async with db.session_scope() as session:
        result = await session.execute(
            delete(SubscriptionEpisodeState).where(
                and_(ident, SubscriptionEpisodeState.media_type == media_type)
            )
        )
        await session.commit()
        try:
            return result.rowcount or 0
        except Exception:
            return 0


async def upsert_state(
    tmdb_id,
    media_type: str,
    season: int,
    episode: int,
    *,
    bgm_id=None,
    state: str = "downloaded",
    subscription_id: Optional[int] = None,
    info_hash: Optional[str] = None,
    quality_score: Optional[int] = None,
    is_batch: bool = False,
    end_episode: Optional[int] = None,
    **rich: Any,
) -> Optional[SubscriptionEpisodeState]:
    """按身份+季+集 UPSERT 一条状态行。

    规则：
    - 已存在：只更新非 None 的富字段；保留更强的「已下载」状态（不作 notified 覆盖）。
    - 不存在：新建。
    """
    cond = _episode_condition(tmdb_id, media_type, season, episode, bgm_id)
    if cond is None:
        return None
    async with db.session_scope():
        existing = await db.first(SubscriptionEpisodeState, select(SubscriptionEpisodeState).where(cond))
        now = datetime.now()
        if existing:
            # 通知类不得把「已下载」降级
            if state == STATE_NOTIFIED and existing.state in DOWNLOADED_STATES:
                return existing
            for key in _RICH_FIELDS:
                val = rich.get(key)
                if val is not None:
                    setattr(existing, key, val)
            if info_hash is not None:
                existing.info_hash = info_hash
            if quality_score is not None:
                existing.quality_score = quality_score
            if end_episode is not None:
                existing.end_episode = end_episode
            if is_batch:
                existing.is_batch = True
            if bgm_id and not existing.bgm_id:
                existing.bgm_id = str(bgm_id)
            if subscription_id is not None:
                existing.subscription_id = subscription_id
            existing.state = state
            existing.updated_at = now
            existing.download_at = now
            return await db.save(existing, audit=False)

        row = SubscriptionEpisodeState(
            tmdb_id=str(tmdb_id) if tmdb_id else None,
            bgm_id=str(bgm_id) if bgm_id else None,
            media_type=media_type,
            season=int(season or 0),
            episode=int(episode or 0),
            is_batch=bool(is_batch),
            end_episode=end_episode,
            state=state,
            subscription_id=subscription_id,
            info_hash=info_hash,
            quality_score=quality_score or 0,
            created_at=now,
            updated_at=now,
            download_at=now,
        )
        for key in _RICH_FIELDS:
            val = rich.get(key)
            if val is not None:
                setattr(row, key, val)
        return await db.save(row, audit=False)

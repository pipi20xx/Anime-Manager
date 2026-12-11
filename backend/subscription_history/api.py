"""订阅历史 REST API。

只做参数解析与调用 service，业务在 service 层。
"""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from . import state_repo
from .service import SubscriptionHistoryService

router = APIRouter(prefix="/api/subscription-history", tags=["订阅历史"])


@router.get("/events", summary="订阅历史事件列表")
async def list_events(
    event_type: Optional[str] = Query(None, description="事件类型过滤"),
    tmdb_id: Optional[str] = Query(None),
    bgm_id: Optional[str] = Query(None),
    keyword: Optional[str] = Query(None, description="番剧名/资源标题/订阅名 模糊搜索"),
    season: Optional[int] = Query(None),
    episode: Optional[int] = Query(None),
    feed_id: Optional[int] = Query(None),
    subscription_id: Optional[int] = Query(None),
    resolution: Optional[str] = Query(None),
    team: Optional[str] = Query(None),
    has_hash: Optional[bool] = Query(None),
    start_time: Optional[datetime] = Query(None),
    end_time: Optional[datetime] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    rows, total = await SubscriptionHistoryService.list_events(
        event_type=event_type, tmdb_id=tmdb_id, bgm_id=bgm_id, keyword=keyword,
        season=season, episode=episode, feed_id=feed_id, subscription_id=subscription_id,
        resolution=resolution, team=team, has_hash=has_hash,
        start_time=start_time, end_time=end_time, limit=limit, offset=offset,
    )
    items = await SubscriptionHistoryService.enrich_events(rows)
    return {"total": total, "items": items}


@router.get("/stats", summary="订阅历史统计")
async def stats(
    start_time: Optional[datetime] = Query(None),
    end_time: Optional[datetime] = Query(None),
    event_type: Optional[str] = Query(None, description="事件类型过滤"),
    keyword: Optional[str] = Query(None, description="番剧名/资源标题/订阅名 模糊搜索"),
):
    return await SubscriptionHistoryService.stats(
        start_time=start_time, end_time=end_time,
        event_type=event_type, keyword=keyword,
    )


@router.get("/events/{event_id}", summary="订阅历史事件详情")
async def get_event(event_id: int):
    ev = await SubscriptionHistoryService.get_event(event_id)
    if not ev:
        raise HTTPException(status_code=404, detail="事件不存在")
    items = await SubscriptionHistoryService.enrich_events([ev])
    return items[0]


@router.get("/timeline", summary="单部番的订阅时间线（含洗版轨迹）")
async def timeline(
    tmdb_id: Optional[str] = Query(None),
    bgm_id: Optional[str] = Query(None),
    limit: int = Query(200, ge=1, le=1000),
):
    if not tmdb_id and not bgm_id:
        raise HTTPException(status_code=400, detail="需提供 tmdb_id 或 bgm_id")
    rows = await SubscriptionHistoryService.timeline(tmdb_id=tmdb_id, bgm_id=bgm_id, limit=limit)
    return [r.model_dump() for r in rows]


@router.get("/states", summary="当前订阅集状态（去重台账）")
async def list_states(
    tmdb_id: Optional[str] = Query(None),
    bgm_id: Optional[str] = Query(None),
    media_type: str = Query("tv"),
    only_downloaded: bool = Query(True),
):
    if not tmdb_id and not bgm_id:
        raise HTTPException(status_code=400, detail="需提供 tmdb_id 或 bgm_id")
    rows = await state_repo.list_states(tmdb_id, media_type, bgm_id=bgm_id, only_downloaded=only_downloaded)
    return [r.model_dump() for r in rows]

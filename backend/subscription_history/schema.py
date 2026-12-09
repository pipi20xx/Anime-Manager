"""订阅历史表结构加固（幂等）。

create_all 只按模型建表，不会创建「表达式唯一索引」。这里在启动时补一个
唯一索引，防止并发下同一 (身份,媒体类型,季,集) 出现重复状态行。
旧表 subscribed_episodes 不在此处理（已废弃）。
"""
import logging

from sqlalchemy import text

from database import get_engine

logger = logging.getLogger("SubscriptionHistory.Schema")


async def ensure_schema():
    stmts = [
        # 状态表：同一身份+媒体类型+季+集 唯一（用 COALESCE 处理 nullable 身份）
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_sub_ep_state_identity "
        "ON public.subscription_episode_states "
        "(COALESCE(tmdb_id, ''), COALESCE(bgm_id, ''), media_type, season, episode)",
        # 事件表：按时间倒序查询
        "CREATE INDEX IF NOT EXISTS ix_sub_hist_event_at "
        "ON public.subscription_history_events (event_at DESC)",
        # 事件表：按番时间线
        "CREATE INDEX IF NOT EXISTS ix_sub_hist_identity "
        "ON public.subscription_history_events (tmdb_id, bgm_id)",
    ]
    engine = get_engine()
    for sql in stmts:
        try:
            async with engine.begin() as conn:
                await conn.execute(text(sql))
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[订阅历史] 建索引失败（忽略）: {e}")

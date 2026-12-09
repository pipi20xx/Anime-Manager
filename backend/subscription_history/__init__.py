"""订阅历史模块（新架构）。

- constants:  状态/事件枚举与语义
- state_repo: 订阅集状态台账（去重）数据访问
- event_repo: 订阅历史事件流水数据访问
- service:    业务编排（record 统一写状态+事件，及查询统计）
- api:        REST 路由

旧表 subscribed_episodes 已废弃，不再引用。
"""
from .service import SubscriptionHistoryService
from .constants import (
    DOWNLOADED_STATES,
    ALL_EVENT_TYPES,
    EVENT_STATE_MAP,
    is_downloaded_state,
)

__all__ = [
    "SubscriptionHistoryService",
    "DOWNLOADED_STATES",
    "ALL_EVENT_TYPES",
    "EVENT_STATE_MAP",
    "is_downloaded_state",
]

"""订阅历史的常量与状态语义。

集中定义状态枚举/事件类型，避免各模块散落魔法字符串。
"""

# 订阅集状态（subscription_episode_states.state）
STATE_DOWNLOADED = "downloaded"      # RSS 命中真实下载
STATE_FILL = "fill"                  # 补全（Jackett / AniBT）推送
STATE_EMBY_EXISTS = "emby_exists"    # Emby 库已存在（占位，未下载）
STATE_TMDB_BLOCKED = "tmdb_blocked"  # TMDB 屏蔽列表命中（占位，未下载）
STATE_NOTIFIED = "notified"          # 仅播出提醒（不代表已下载）

# 视为「已处理」、参与去重/完结判定的状态
DOWNLOADED_STATES = (
    STATE_DOWNLOADED,
    STATE_FILL,
    STATE_EMBY_EXISTS,
    STATE_TMDB_BLOCKED,
)

# 所有状态
ALL_STATES = DOWNLOADED_STATES + (STATE_NOTIFIED,)

# 事件类型（subscription_history_events.event_type）
EVENT_DOWNLOAD = "download"
EVENT_UPGRADE = "upgrade"
EVENT_FILL = "fill"
EVENT_EMBY_EXISTS = "emby_exists"
EVENT_TMDB_BLOCKED = "tmdb_blocked"
EVENT_NOTIFIED = "notified"
EVENT_DOWNLOAD_FAILED = "download_failed"

ALL_EVENT_TYPES = (
    EVENT_DOWNLOAD,
    EVENT_UPGRADE,
    EVENT_FILL,
    EVENT_EMBY_EXISTS,
    EVENT_TMDB_BLOCKED,
    EVENT_NOTIFIED,
    EVENT_DOWNLOAD_FAILED,
)

# 事件类型 → 需要写入的集状态（None = 不改状态）
EVENT_STATE_MAP = {
    EVENT_DOWNLOAD: STATE_DOWNLOADED,
    EVENT_UPGRADE: STATE_DOWNLOADED,
    EVENT_FILL: STATE_FILL,
    EVENT_EMBY_EXISTS: STATE_EMBY_EXISTS,
    EVENT_TMDB_BLOCKED: STATE_TMDB_BLOCKED,
    EVENT_NOTIFIED: STATE_NOTIFIED,
    EVENT_DOWNLOAD_FAILED: None,
}


def is_downloaded_state(state: str) -> bool:
    """该状态是否视为「已处理/已下载」（用于去重与完结判定）。"""
    return state in DOWNLOADED_STATES

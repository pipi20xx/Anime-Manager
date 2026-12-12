from typing import Optional, List, Any, Dict
from datetime import datetime
from sqlmodel import Field, SQLModel, Relationship, Column
from sqlalchemy import JSON, BigInteger, Text
from sqlalchemy.dialects.postgresql import JSONB

def get_public_schema():
    return "public"

def get_json_type():
    return JSONB

class SeriesFingerprint(SQLModel, table=True):
    __tablename__ = "series_fingerprint"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "智能记忆"
    fingerprint: str = Field(primary_key=True)
    tmdb_id: str
    type: str
    title: Optional[str] = None
    updated_at: datetime = Field(default_factory=datetime.now)

class FilterRule(SQLModel, table=True):
    __tablename__ = "filter_rules"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "基础规则"
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    description: Optional[str] = None
    # 存储具体的过滤条件
    # 例如: {"resolution": "2160p", "team": "MTeam", "must_contain": "HDR", "source": "BluRay"}
    conditions: Dict[str, Any] = Field(sa_column=Column(get_json_type()), default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.now)

class QualityProfile(SQLModel, table=True):
    __tablename__ = "quality_profiles"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "洗版策略"
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    description: Optional[str] = None
    
    # 存储规则的组合与排序
    # 结构: [{"rule_id": 1, "name": "4K", "score": 1000}, ...]
    rules_config: List[Dict] = Field(sa_column=Column(get_json_type()), default_factory=list)
    
    upgrade_allowed: bool = Field(default=False) # 是否允许洗版
    cutoff_score: int = Field(default=0) # 截止分数
    created_at: datetime = Field(default_factory=datetime.now)

class SystemLog(SQLModel, table=True):
    __tablename__ = "system_logs"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "系统日志"
    id: Optional[int] = Field(default=None, primary_key=True)
    timestamp: datetime = Field(default_factory=datetime.now, index=True)
    level: str
    module: str = Field(index=True)
    action: str
    message: str
    details: Optional[str] = None

class Feed(SQLModel, table=True):
    __tablename__ = "feeds"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "订阅源"
    id: Optional[int] = Field(default=None, primary_key=True)
    url: str
    title: Optional[str] = None
    enabled: bool = Field(default=True)
    for_subscription: bool = Field(default=True) # 是否用于订阅匹配
    for_rules: bool = Field(default=True)        # 是否用于规则匹配
    anime_priority: bool = Field(default=True)   # 是否动漫优先
    force_ai: Optional[bool] = Field(default=None)  # 强制 AI 识别该源条目；None = 从未设置过（跟随全局）
    check_emby_exists: bool = Field(default=False) # 检查 Emby 库是否存在
    batch_enhance: bool = Field(default=False)     # 是否启用副标题合集提取
    parse_torrent_manifest: bool = Field(default=False) # 是否在推送后解析种子文件清单并写入 torrent_manifest（仅直链种子生效，磁力链跳过）
    include_keywords: Optional[str] = None # 前置包含词
    exclude_keywords: Optional[str] = None # 前置排除词
    # 来源类型：generic=普通 RSS 源；anibt=AniBT 站点源（结构化标签直填，跳过识别）
    provider: str = Field(default="generic")
    anibt_bgm_id: Optional[int] = Field(default=None)  # Bangumi ID；留空 = 全局源 /rss/magnets.xml
    anibt_group_slug: Optional[str] = None  # 字幕组标识；留空 = 该番全部组
    last_update: Optional[datetime] = None

class Rule(SQLModel, table=True):
    __tablename__ = "rules"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "下载规则"
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    enabled: bool = Field(default=True)
    must_contain: Optional[str] = None
    must_not_contain: Optional[str] = None
    use_regex: bool = Field(default=False)
    # 识别字段匹配条件（与追剧订阅同一套 8 字段语义；留空=不限制）
    filter_res: Optional[str] = None
    filter_team: Optional[str] = None
    filter_source: Optional[str] = None
    filter_codec: Optional[str] = None
    filter_audio: Optional[str] = None
    filter_sub: Optional[str] = None
    filter_effect: Optional[str] = None
    filter_platform: Optional[str] = None
    target_feeds: Optional[str] = None 
    target_client_id: Optional[str] = None
    save_path: Optional[str] = None
    category: Optional[str] = None
    tags: Optional[str] = None
    paused: bool = Field(default=False)
    upload_limit: Optional[int] = 0
    download_limit: Optional[int] = 0
    # 手动拖拽排序权重：越小越靠前（同值则按 id）。新建规则自动排到末尾。
    sort_order: int = Field(default=0)

class FeedItem(SQLModel, table=True):
    __tablename__ = "feed_items"
    __table_args__ = {"schema": get_public_schema()}
    id: Optional[int] = Field(default=None, primary_key=True)
    feed_id: int = Field(foreign_key="public.feeds.id", index=True)
    guid: str = Field(index=True, unique=True)
    title: str
    link: str
    description: Optional[str] = None
    pub_date: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.now)
    tmdb_id: Optional[str] = Field(default=None, index=True)
    tmdb_title: Optional[str] = Field(default=None)
    media_type: Optional[str] = Field(default=None)
    season: Optional[int] = Field(default=None)
    episode: Optional[str] = Field(default=None)
    resolution: Optional[str] = Field(default=None)
    team: Optional[str] = Field(default=None)
    source: Optional[str] = Field(default=None)
    video_encode: Optional[str] = Field(default=None)
    audio_encode: Optional[str] = Field(default=None)
    video_effect: Optional[str] = Field(default=None)
    subtitle: Optional[str] = Field(default=None)
    platform: Optional[str] = Field(default=None)
    # BGM 一等身份：AniBT 站点标签直填时写入，无 tmdb_id 时作为身份与重命名依据
    bgm_id: Optional[int] = Field(default=None, index=True)
    bgm_title: Optional[str] = None
    # 完整识别结果快照（final_result），供 torrent_manifest 复用冻结事实（year/二级分类/海报等列外字段）
    recognition_json: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(get_json_type()))
    recognition_done: bool = Field(default=False)

class DownloadHistory(SQLModel, table=True):
    __tablename__ = "download_history"
    __table_args__ = {"schema": get_public_schema()}
    id: Optional[int] = Field(default=None, primary_key=True)
    guid: str = Field(index=True)
    title: str
    description: Optional[str] = None
    feed_id: Optional[int] = None
    rule_id: Optional[int] = Field(default=None, index=True)
    download_client_id: Optional[str] = None
    info_hash: Optional[str] = Field(default=None, index=True)
    state: str = Field(default="Success")  # Success, Failed
    fail_count: int = Field(default=0)  # 失败次数
    fail_reason: Optional[str] = None  # 失败原因
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)

class TorrentManifest(SQLModel, table=True):
    """种子清单与冻结识别事实（RSS 推送时写入，整理时按开关复用）。

    数据来源完全不依赖 qB：文件清单来自程序自行下载并解析的 .torrent 字节，
    info_hash 也由同一份字节计算，save_path 为推送时冻结的配置值。
    磁力链没有种子字节，因此不写本表；整理查不到时回退原有识别流程。
    """
    __tablename__ = "torrent_manifest"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "种子清单"
    info_hash: str = Field(primary_key=True, index=True)  # 由 .torrent info 字典计算
    root_name: Optional[str] = None                        # 多文件种子的根目录名（单文件即文件名）
    single_file: bool = Field(default=False)
    # 文件清单: [{"rel_path": 相对 save_path 的路径(多文件含 root_name), "size": 字节, "ext": ".mkv", "kind": "video|subtitle|font|other"}]
    files: List[Dict[str, Any]] = Field(sa_column=Column(get_json_type()), default_factory=list)
    # 冻结识别事实（白名单字段，由 facts.py 规范化）: tmdb_id/title/season/episode/is_batch/end_episode/team/...
    facts: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(get_json_type()))
    save_path: Optional[str] = None     # 推送时冻结的 qB 保存根路径
    client_id: Optional[str] = None
    title: Optional[str] = None         # RSS 条目标题（便于排查）
    guid: Optional[str] = Field(default=None, index=True)  # 关联 RSS 条目
    state: str = Field(default="ready", index=True)  # ready / stale
    created_at: datetime = Field(default_factory=datetime.now, index=True)
    updated_at: datetime = Field(default_factory=datetime.now)


class Blacklist(SQLModel, table=True):
    __tablename__ = "blacklist"
    __table_args__ = {"schema": get_public_schema()}
    id: Optional[int] = Field(default=None, primary_key=True)
    info_hash: Optional[str] = Field(default=None, index=True)
    guid: Optional[str] = Field(default=None, index=True)
    title: Optional[str] = None
    reason: Optional[str] = Field(default="stalled")
    created_at: datetime = Field(default_factory=datetime.now)

class TmdbBlocklist(SQLModel, table=True):
    """TMDB 主动屏蔽列表：填 tmdb_id + 类型（+ 可选规格条件）屏蔽特定作品/资源；
    tmdb_id 留空则为全局条件屏蔽（如屏蔽某制作组的全部发布），识别命中后标记已下载，跳过下载规则/追剧订阅；
    negate=True 时条件反向（不满足条件才命中），用于"只放行某类作品"的白名单场景"""
    __tablename__ = "tmdb_blocklist"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "TMDB屏蔽列表"
    id: Optional[int] = Field(default=None, primary_key=True)
    # 锚定作品 ID；留空 = 不锚定作品、仅按 conditions 全局屏蔽（此时 conditions 必填，如 team=LoliHouse）
    tmdb_id: str = Field(default="", index=True)
    media_type: str = Field(default="tv")  # tv / movie / all（仅全局条件条目可 all）
    title: Optional[str] = None  # 备注名，方便用户识别
    reason: Optional[str] = None  # 屏蔽原因
    # 规格条件（键同 field_match.FIELD_MATCH_STRATEGY，如 team/resolution/source）。
    # tmdb_id 非空时：为空 = 整部作品级屏蔽（连订阅一起标记）；非空 = 资源级屏蔽，只拦满足条件的资源，
    # 同作品其他组的资源照常走订阅/规则。
    # tmdb_id 为空时：conditions 必填，对所有作品按条件做资源级屏蔽。
    conditions: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(get_json_type()))
    # 反向匹配：条件【不满足】才视为命中（白名单写法）。
    # 例：conditions={genre_ids:"16"} + negate=True -> 不含流派 16（动画）的作品全部屏蔽。
    # 反向条目必须至少有一个条件（无条件本就等于整部作品屏蔽，反向无意义）。
    negate: bool = Field(default=False)
    created_at: datetime = Field(default_factory=datetime.now)


class Subscription(SQLModel, table=True):
    __tablename__ = "subscriptions"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "媒体订阅"
    id: Optional[int] = Field(default=None, primary_key=True)
    # tmdb_id 允许为空字符串：仅 Bangumi ID 的订阅（AniBT/bgm 身份）以 bangumi_id 为身份键
    tmdb_id: str = Field(default="", index=True)
    media_type: str = Field(default="tv")
    title: str
    year: Optional[str] = None
    poster_path: Optional[str] = None
    filter_res: Optional[str] = None
    filter_team: Optional[str] = None
    filter_source: Optional[str] = None
    filter_codec: Optional[str] = None
    filter_audio: Optional[str] = None
    filter_sub: Optional[str] = None
    filter_effect: Optional[str] = None
    filter_platform: Optional[str] = None
    include_keywords: Optional[str] = None 
    exclude_keywords: Optional[str] = None 
    target_feeds: Optional[str] = None # 目标订阅源 (ID列表)
    target_client_id: Optional[str] = None
    save_path: Optional[str] = None
    category: Optional[str] = None
    tags: Optional[str] = None  # 下载客户端标签（与「下载规则」一致：分类、标签分开传）
    season: int = Field(default=1)
    start_episode: int = Field(default=1)
    end_episode: int = Field(default=0)
    enabled: bool = Field(default=True)
    auto_fill: bool = Field(default=True)
    bangumi_id: Optional[str] = Field(default=None, index=True) # 关联 Bangumi ID
    quality_profile_id: Optional[int] = Field(foreign_key="public.quality_profiles.id", default=None) # 关联洗版策略
    last_check: datetime = Field(default_factory=datetime.now)
    created_at: datetime = Field(default_factory=datetime.now)

class RemoteRule(SQLModel, table=True):
    __tablename__ = "remote_rules"
    id: Optional[int] = Field(default=None, primary_key=True)
    category: str = Field(index=True) # noise, groups, render
    content: List[str] = Field(sa_column=Column(JSONB))
    updated_at: datetime = Field(default_factory=datetime.now)

class SubscriptionTemplate(SQLModel, table=True):
    __tablename__ = "subscription_templates"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "订阅模板"
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    is_default: bool = Field(default=False)
    
    # 过滤与下载配置
    filter_res: Optional[str] = None
    filter_team: Optional[str] = None
    filter_source: Optional[str] = None
    filter_codec: Optional[str] = None
    filter_audio: Optional[str] = None
    filter_sub: Optional[str] = None
    filter_effect: Optional[str] = None
    filter_platform: Optional[str] = None
    include_keywords: Optional[str] = None 
    exclude_keywords: Optional[str] = None 
    target_feeds: Optional[str] = None # 目标订阅源 (ID列表)
    target_client_id: Optional[str] = None
    save_path: Optional[str] = None
    category: Optional[str] = Field(default="Anime")
    tags: Optional[str] = None  # 下载客户端标签（与「下载规则」一致：分类、标签分开传）
    quality_profile_id: Optional[int] = Field(foreign_key="public.quality_profiles.id", default=None) # 关联洗版策略
    auto_fill: bool = Field(default=True)
    created_at: datetime = Field(default_factory=datetime.now)

class SubscriptionEpisodeState(SQLModel, table=True):
    """订阅集「当前状态/去重」台账（替代旧 subscribed_episodes）。

    一行 = 某身份的一集，冲突即更新（UPSERT）。记录当前最新、最全的事实，
    供 is_episode_downloaded / 追更 / 补全去重使用。历史流水见 SubscriptionHistoryEvent。
    state: downloaded / fill / emby_exists / tmdb_blocked / notified
    """
    __tablename__ = "subscription_episode_states"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "订阅集状态"
    id: Optional[int] = Field(default=None, primary_key=True)
    tmdb_id: Optional[str] = Field(default=None, index=True)
    bgm_id: Optional[str] = Field(default=None, index=True)
    media_type: str = Field(default="tv", index=True)
    season: int = Field(default=1)
    episode: int = Field(default=0)  # 电影/合集使用 0
    is_batch: bool = Field(default=False)
    end_episode: Optional[int] = None
    state: str = Field(default="downloaded", index=True)
    subscription_id: Optional[int] = Field(default=None, index=True)
    # 作品
    anime_title: Optional[str] = None
    anime_title_original: Optional[str] = None
    year: Optional[str] = None
    poster_path: Optional[str] = None
    secondary_category: Optional[str] = None
    # 资源事实（沿用旧字段名 title 作为原始资源标题，保持读取兼容）
    title: Optional[str] = None
    resolution: Optional[str] = None
    team: Optional[str] = None
    source: Optional[str] = None
    video_encode: Optional[str] = None
    audio_encode: Optional[str] = None
    subtitle: Optional[str] = None
    video_effect: Optional[str] = None
    platform: Optional[str] = None
    quality_score: int = Field(default=0)
    quality_profile_id: Optional[int] = None
    # 下载
    info_hash: Optional[str] = Field(default=None, index=True)
    torrent_filename: Optional[str] = None
    torrent_size: Optional[int] = Field(default=None, sa_column=Column(BigInteger))
    client_id: Optional[str] = None
    save_path: Optional[str] = None
    # 来源
    guid: Optional[str] = Field(default=None, index=True)
    feed_id: Optional[int] = Field(default=None, index=True)
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
    download_at: datetime = Field(default_factory=datetime.now, nullable=True)


class SubscriptionHistoryEvent(SQLModel, table=True):
    """订阅历史事件流水（append-only，永不覆盖）。

    每次订阅命中/洗版/补全/Emby占位/TMDB屏蔽/播出提醒都追加一行完整快照，
    是「订阅历史」页面的数据源。订阅被删也保留快照。
    """
    __tablename__ = "subscription_history_events"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "订阅历史事件"
    id: Optional[int] = Field(default=None, primary_key=True)
    event_type: str = Field(index=True)  # download/upgrade/fill/emby_exists/tmdb_blocked/notified/download_failed
    event_at: datetime = Field(default_factory=datetime.now, index=True)
    trigger: Optional[str] = None  # rss/jackett_fill/anibt_fill/notifier
    task_id: Optional[str] = Field(default=None, index=True)
    matched_by: Optional[str] = None  # tmdb/bgm
    # 订阅快照
    subscription_id: Optional[int] = Field(default=None, index=True)
    subscription_title: Optional[str] = None
    settings_snapshot: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(get_json_type()))
    # 作品
    tmdb_id: Optional[str] = Field(default=None, index=True)
    bgm_id: Optional[str] = Field(default=None, index=True)
    media_type: Optional[str] = None
    anime_title: Optional[str] = None
    anime_title_original: Optional[str] = None
    year: Optional[str] = None
    poster_path: Optional[str] = None
    category: Optional[str] = None
    # 集
    season: Optional[int] = None
    episode: Optional[int] = None
    end_episode: Optional[int] = None
    is_batch: Optional[bool] = None
    episode_title: Optional[str] = None
    # 资源事实
    release_title: Optional[str] = None
    resolution: Optional[str] = None
    team: Optional[str] = None
    source: Optional[str] = None
    video_encode: Optional[str] = None
    audio_encode: Optional[str] = None
    subtitle: Optional[str] = None
    video_effect: Optional[str] = None
    platform: Optional[str] = None
    quality_score: Optional[int] = None
    quality_profile_id: Optional[int] = None
    # 下载
    info_hash: Optional[str] = Field(default=None, index=True)
    torrent_filename: Optional[str] = None
    torrent_size: Optional[int] = Field(default=None, sa_column=Column(BigInteger))
    client_id: Optional[str] = None
    save_path: Optional[str] = None
    download_state: Optional[str] = None
    error_message: Optional[str] = Field(default=None, sa_column=Column(Text))
    # 来源
    guid: Optional[str] = Field(default=None, index=True)
    feed_id: Optional[int] = Field(default=None, index=True)
    feed_title: Optional[str] = None
    pub_date: Optional[str] = None

class OrganizeHistory(SQLModel, table=True):
    __tablename__ = "organize_history"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "整理历史"
    id: Optional[int] = Field(default=None, primary_key=True)
    source_path: str = Field(index=True)
    target_path: Optional[str] = None
    filename: str
    tmdb_id: Optional[str] = None
    bgm_id: Optional[str] = None  # BGM 直通/仅 Bangumi 身份时的 Bangumi ID（tmdb_id 为空时展示）
    title: Optional[str] = None
    season: Optional[int] = None
    episode: Optional[str] = None
    media_type: Optional[str] = None
    action_type: Optional[str] = None
    file_size: Optional[str] = None
    processed_at: datetime = Field(default_factory=datetime.now)
    resolution: Optional[str] = None
    team: Optional[str] = None
    video_encode: Optional[str] = None
    year: Optional[str] = None
    status: str = Field(default="success") # success, failed, skipped
    message: Optional[str] = None
    # 源/目标路径归属: local(本地) / cd2(CD2 挂载)
    source_via: Optional[str] = None
    target_via: Optional[str] = None
    # 随行文件清单（字幕/音轨等）: [{filename, target_path, status}]
    related_files: Optional[List[Dict[str, Any]]] = Field(default=None, sa_column=Column(get_json_type()))
    # 重试所需的任务配置快照（用于精确复现当时的整理流程）
    rule_id: Optional[str] = None
    source_dir: Optional[str] = None
    target_dir: Optional[str] = None
    overwrite_mode: Optional[bool] = None
    check_emby_exists: Optional[bool] = None
    calculate_hash: Optional[bool] = None
    clean_empty_dir: Optional[bool] = None
    trigger_strm: Optional[bool] = None
    subset_subtitles: Optional[bool] = None  # 整理时是否对随行字幕做字体子集化
    # 纯搬运模式：跳过识别/哈希/Emby/子集化/STRM，仅按源相对路径搬运；识别字段留空
    pure_move: Optional[bool] = None
    # 是否优先复用 torrent_manifest 里的冻结识别事实（命中则跳过重新识别，未命中回退）
    use_recognized_manifest: Optional[bool] = None
    # 关联识别任务的 task_id，用于查看对应的识别日志（任务中心「识别」模块）
    task_id: Optional[str] = Field(default=None, index=True)
    # 是否由整理历史重试产生（历史页据此显示「重试」徽标）
    is_retry: Optional[bool] = None

class FontSubsetHistory(SQLModel, table=True):
    """字体管家 — 随行字幕子集化处理历史

    整理任务每处理一条随行字幕就落一行：成功记、缺字体也记。
    关键字段是 target_path（交付路径）—— 事后即使字幕改了名，
    也能按这条路径重新做一次子集化（补齐字体后重试）。
    """
    __tablename__ = "font_subset_history"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "字体管家处理历史"
    id: Optional[int] = Field(default=None, primary_key=True)
    source_name: str = Field(index=True)      # 原随行字幕文件名
    source_path: str                          # 原路径（整理后可能已不存在）
    target_path: str = Field(index=True)      # 交付路径（成功=内嵌成品，回退=原字幕）
    target_name: str = Field(default="")
    target_via: Optional[str] = Field(default="local")  # local / cd2：重试走本地文件还是 CD2 API
    status: str = Field(default="pending", index=True)  # success/missing/failed/skipped
    missing_fonts: List[str] = Field(sa_column=Column(get_json_type()), default_factory=list)
    referenced_fonts: List[str] = Field(sa_column=Column(get_json_type()), default_factory=list)
    file_size: int = Field(default=0)
    attempts: int = Field(default=0)          # 重新子集化尝试次数
    last_error: Optional[str] = Field(default=None, sa_column=Column(Text))
    task_id: Optional[str] = Field(default=None, index=True)   # 来源整理任务
    video_title: Optional[str] = None
    tmdb_id: Optional[str] = None
    season: Optional[int] = None
    episode: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.now, index=True)
    updated_at: datetime = Field(default_factory=datetime.now)


class RapidUploadRetry(SQLModel, table=True):
    """CD2 秒传重试队列：秒传未命中的文件等待网盘哈希库更新后定时重试"""
    __tablename__ = "rapid_upload_retry"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "秒传重试队列"
    id: Optional[int] = Field(default=None, primary_key=True)
    client_id: Optional[str] = None
    local_path: str = Field(index=True)
    cloud_path: str
    # move=成功后删源文件, copy=保留
    action_type: str = Field(default="move")
    rapid_mode: str = Field(default="rapid_then_upload")  # rapid_then_upload / rapid_only
    retry_interval: int = Field(default=60)   # 分钟
    max_retries: int = Field(default=6)
    attempts: int = Field(default=0)
    next_retry_at: datetime = Field(default_factory=datetime.now, index=True)
    status: str = Field(default="pending", index=True)  # pending/running/done/failed
    message: Optional[str] = None
    # 识别结果与任务配置快照（重试成功后用于写出完整整理历史）
    meta: Optional[dict] = Field(default=None, sa_column=Column(get_json_type()))
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)

class FileHash(SQLModel, table=True):
    __tablename__ = "file_hashes"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "文件哈希"
    id: Optional[int] = Field(default=None, primary_key=True)
    sha1: str = Field(index=True)
    ed2k: str = Field(index=True)
    ed2k_link: str
    original_filename: str
    file_size: Optional[int] = Field(default=None, sa_column=Column(BigInteger))
    tmdb_id: Optional[str] = Field(default=None, index=True)
    bgm_id: Optional[int] = Field(default=None, index=True)
    title: Optional[str] = None
    season: Optional[int] = None
    episode: Optional[str] = None
    media_type: Optional[str] = None
    resolution: Optional[str] = None
    team: Optional[str] = None
    video_encode: Optional[str] = None
    audio_encode: Optional[str] = None
    video_effect: Optional[str] = None
    source: Optional[str] = None
    subtitle: Optional[str] = None
    platform: Optional[str] = None
    year: Optional[str] = None
    secondary_category: Optional[str] = None
    origin_country: Optional[str] = None
    release_date: Optional[str] = None
    source_path: str = Field(index=True)
    target_path: Optional[str] = None
    calculated_at: datetime = Field(default_factory=datetime.now)


class DiscoverCache(SQLModel, table=True):
    __tablename__ = "discover_cache"
    __table_args__ = {"schema": get_public_schema()}
    key: str = Field(primary_key=True)
    content: Any = Field(sa_column=Column(get_json_type()))
    updated_at: datetime = Field(default_factory=datetime.now)
    expire_at: datetime


class Cd2DirCache(SQLModel, table=True):
    """CD2 目录快照缓存：锁定的目录所有读路径走本地快照，0 API"""
    __tablename__ = "cd2_dir_cache"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "CD2目录缓存"
    id: Optional[int] = Field(default=None, primary_key=True)
    path: str = Field(unique=True, index=True)          # CD2 内部云路径，全局唯一键
    entries: List[Dict] = Field(sa_column=Column(get_json_type()), default_factory=list)
    locked: bool = Field(default=False)
    file_count: int = Field(default=0)
    dir_count: int = Field(default=0)
    fetched_at: datetime = Field(default_factory=datetime.now)

class CalendarSubject(SQLModel, table=True):
    __tablename__ = "calendar_subjects"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "日历追踪"
    id: Optional[int] = Field(default=None, primary_key=True)
    tmdb_id: str = Field(index=True)
    media_type: str = Field(default="tv")
    title: str
    season: int = Field(default=1)       # 新增：季号
    poster_path: Optional[str] = None
    first_air_date: Optional[str] = None # 格式: 2024-01-08
    air_weekday: Optional[int] = None    # 1-7
    # 存储剧集信息: [{"episode": 1, "air_date": "2024-01-01"}, ...]
    episodes_cache: List[Dict] = Field(sa_column=Column(get_json_type()), default_factory=list)
    created_at: datetime = Field(default_factory=datetime.now)



class SecondaryRule(SQLModel, table=True):



    __tablename__ = "secondary_rules"



    __table_args__ = {"schema": get_public_schema()}



    __admin_name__ = "二级分类规则"



    id: Optional[int] = Field(default=None, primary_key=True)



    name: str



    target: str = Field(default="all")



    enabled: bool = Field(default=True)



    priority: int = Field(default=0)



    criteria: Dict[str, Any] = Field(sa_column=Column(get_json_type()), default_factory=dict)



    updated_at: datetime = Field(default_factory=datetime.now)







class HealthCheckConfig(SQLModel, table=True):



    __tablename__ = "health_check_configs"



    __table_args__ = {"schema": get_public_schema()}



    __admin_name__ = "健康检查配置"



    id: Optional[int] = Field(default=None, primary_key=True)



    name: str



    file_path: str



    file_url: str



    path_via: str = Field(default="local")  # "local" | "cd2"



    enabled: bool = Field(default=True)



    last_status: Optional[str] = Field(default="Unknown") # OK, Failed, Unknown



    last_check: Optional[datetime] = Field(default=None)



    created_at: datetime = Field(default_factory=datetime.now)







class User(SQLModel, table=True):



    __tablename__ = "users"



    __table_args__ = {"schema": get_public_schema()}



    __admin_name__ = "用户管理"



    id: Optional[int] = Field(default=None, primary_key=True)



    username: str = Field(unique=True, index=True)
    hashed_password: str
    is_active: bool = Field(default=True)
    otp_secret: Optional[str] = Field(default=None)
    is_otp_enabled: bool = Field(default=False)
    last_login: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=datetime.now)

class Session(SQLModel, table=True):
    __tablename__ = "sessions"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "登录会话"
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="public.users.id", index=True)
    token_id: str = Field(index=True, unique=True)
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    device_name: Optional[str] = None
    browser_name: Optional[str] = None
    os_name: Optional[str] = None
    is_current: bool = Field(default=False)
    expires_at: datetime = Field(index=True)
    created_at: datetime = Field(default_factory=datetime.now, index=True)
    last_activity: datetime = Field(default_factory=datetime.now)

class TaskRecord(SQLModel, table=True):
    __tablename__ = "task_records"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "任务记录"
    id: Optional[int] = Field(default=None, primary_key=True)
    task_id: str = Field(unique=True, index=True)
    module: str = Field(index=True)
    name: Optional[str] = None
    # 关联的「整理 / 链接同步」任务配置 id（用于按任务维度精确筛选执行记录）
    biz_task_id: Optional[str] = Field(default=None)
    status: str = Field(default="running")
    started_at: datetime = Field(default_factory=datetime.now, index=True)
    finished_at: Optional[datetime] = Field(default=None)
    processed: int = Field(default=0)
    logs: List[Dict[str, Any]] = Field(sa_column=Column(get_json_type()), default_factory=list)
    stats: Dict[str, Any] = Field(sa_column=Column(get_json_type()), default_factory=dict)

class CustomScheduledJob(SQLModel, table=True):
    __tablename__ = "custom_scheduled_jobs"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "自定义定时任务"
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(default="")
    action: str = Field(index=True)  # 动作标识，对应 task_scheduler.JOB_REGISTRY 的 job_id
    cron: Optional[str] = None  # cron 表达式（5 段：分 时 日 月 周），优先于 legacy 字段
    params: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(get_json_type()))  # 动作参数（如全量刷新的筛选条件）
    schedule_type: str = Field(default="interval")  # legacy: interval=间隔执行 / daily=每天定时
    interval_minutes: int = Field(default=60)  # legacy: schedule_type=interval 时的间隔（分钟）
    run_time: Optional[str] = None  # legacy: schedule_type=daily 时的执行时间（HH:MM）
    enabled: bool = Field(default=True)
    last_run_at: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)

class RssDetectTask(SQLModel, table=True):
    __tablename__ = "rss_detect_tasks"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "RSS探测订阅任务"
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(default="")
    rss_url: str = Field(index=True)
    enabled: bool = Field(default=True)
    
    template_id: Optional[int] = Field(default=None)
    filter_res: Optional[str] = None
    filter_team: Optional[str] = None
    filter_source: Optional[str] = None
    filter_codec: Optional[str] = None
    filter_audio: Optional[str] = None
    filter_sub: Optional[str] = None
    filter_effect: Optional[str] = None
    filter_platform: Optional[str] = None
    include_keywords: Optional[str] = None
    exclude_keywords: Optional[str] = None
    # RSS 抓取阶段的源头关键词过滤（只影响本探测任务抓到的条目，不传给订阅；
    # 订阅自身的 include/exclude_keywords 仍然通过预设整体透传）
    rss_include_keywords: Optional[str] = None
    rss_exclude_keywords: Optional[str] = None
    target_feeds: Optional[str] = None
    target_client_id: Optional[str] = None
    save_path: Optional[str] = None
    category: Optional[str] = Field(default="Anime")
    tags: Optional[str] = None  # 下载客户端标签（与「下载规则」一致：分类、标签分开传）
    quality_profile_id: Optional[int] = Field(foreign_key="public.quality_profiles.id", default=None) # 关联洗版策略
    auto_fill: bool = Field(default=True)
    
    interval_minutes: int = Field(default=360)
    last_run_at: Optional[datetime] = Field(default=None)
    last_result: Optional[Dict[str, Any]] = Field(sa_column=Column(get_json_type()), default=None)
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)

class BangumiDataItem(SQLModel, table=True):
    __tablename__ = "bangumi_data_item"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "Bangumi 数据条目（Bangumi ID 到 TMDB/MAL/AniList/AniDB 的映射，含完整原始数据）"
    bgm_id: int = Field(primary_key=True, index=True)
    tmdb_id: Optional[int] = Field(default=None, index=True)
    media_type: str = Field(default="tv", max_length=10)
    mal_id: Optional[int] = Field(default=None, index=True)
    anilist_id: Optional[int] = Field(default=None, index=True)
    anidb_id: Optional[int] = Field(default=None, index=True)
    title: Optional[str] = None
    title_cn: Optional[str] = Field(default=None, index=True)
    broadcast: Optional[str] = None
    begin: Optional[str] = None
    end: Optional[str] = None
    raw_data: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(get_json_type()))
    updated_at: datetime = Field(default_factory=datetime.now)

class BgmUserMark(SQLModel, table=True):
    """Bangumi 条目用户手动标记（如季度番剧表的"已整理"）"""
    __tablename__ = "bgm_user_mark"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "Bangumi 用户标记"
    bgm_id: int = Field(primary_key=True, index=True)
    status: str = Field(default="organized", max_length=32)
    updated_at: datetime = Field(default_factory=datetime.now)

class BangumiRawCache(SQLModel, table=True):
    __tablename__ = "bangumi_raw_cache"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "Bangumi 原始响应缓存（完结番剧的 Subject/Episodes/Characters 原始 API 响应）"
    bgm_id: int = Field(primary_key=True, index=True)
    subject_data: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(get_json_type()))
    episodes_data: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(get_json_type()))
    characters_data: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(get_json_type()))
    fetched_at: datetime = Field(default_factory=datetime.now)

class AnibtSeasonCache(SQLModel, table=True):
    """AniBT 季度目录缓存：bgmId → 本季总集数/年份（用于跨季集号回卷与 year 填充）。"""
    __tablename__ = "anibt_season_cache"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "AniBT 季度目录缓存"
    bgm_id: int = Field(primary_key=True, index=True)
    episodes: Optional[int] = None
    year: Optional[int] = None
    season_label: Optional[str] = None
    title: Optional[str] = None
    fetched_at: datetime = Field(default_factory=datetime.now)

class AnibtGroupCache(SQLModel, table=True):
    """AniBT 字幕组目录缓存（/api/subtitle-groups，7 天过期）。"""
    __tablename__ = "anibt_group_cache"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "AniBT 字幕组目录缓存"
    slug: str = Field(primary_key=True, index=True)
    name: Optional[str] = None
    status: Optional[str] = None
    total_releases: Optional[int] = None
    total_animes: Optional[int] = None
    fetched_at: datetime = Field(default_factory=datetime.now)

class EmbyMediaIndex(SQLModel, table=True):
    __tablename__ = "emby_media_index"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "Emby库索引 (TMDB ID + 类型 + Emby标题的快速查找表)"
    id: Optional[int] = Field(default=None, primary_key=True)
    tmdb_id: str = Field(index=True)
    media_type: str = Field(index=True)  # "Movie" 或 "Series"
    emby_item_id: str
    title: str
    sync_at: datetime = Field(default_factory=datetime.now)



class NotificationRecord(SQLModel, table=True):
    """通知中心：发送到通知渠道（Telegram 等）的消息记录，含完整渲染内容"""
    __tablename__ = "notification_records"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "通知记录"
    id: Optional[int] = Field(default=None, primary_key=True)
    channel: str = Field(default="telegram", index=True)
    event_type: str = Field(index=True)
    title: str = Field(default="")
    content: str = Field(default="", sa_column=Column(Text))
    image_url: Optional[str] = None
    style: Optional[str] = None
    status: str = Field(default="success", index=True)  # success / failed
    error: Optional[str] = None
    message_id: Optional[int] = None
    chunks: int = Field(default=1)
    created_at: datetime = Field(default_factory=datetime.now, index=True)

class WebhookEvent(SQLModel, table=True):
    """联动记录中心：CD2 联动事件台账，每个逻辑事件一行（双通道重复到达时合并进同一行）"""
    __tablename__ = "webhook_events"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "联动记录"
    id: Optional[int] = Field(default=None, primary_key=True)
    # 判重键：action + 规范化路径
    event_key: str = Field(index=True)
    action: str = Field(default="create")  # create / rename
    file_path: str = Field(index=True)     # 有效路径（rename 取新路径）
    is_dir: bool = Field(default=False)
    # 到达来源列表：["原生 Webhook", "内部监控", "整理联动", "手动重试"]，双通道合并时追加
    sources: Optional[List[str]] = Field(default=None, sa_column=Column(get_json_type()))
    # 原始报文（重试时原样重新执行）
    payload: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(get_json_type()))
    status: str = Field(default="pending", index=True)  # pending/processing/success/failed/unmatched
    error_message: Optional[str] = None
    attempts: int = Field(default=1)       # 执行次数（手动重试 +1）
    dup_count: int = Field(default=0)      # 重复到达被合并的次数
    # 目录事件展开出的子文件事件回链
    parent_event_id: Optional[int] = Field(default=None, index=True)
    # 关联任务中心记录的 task_id（webhook 接收任务的执行日志）
    task_id: Optional[str] = Field(default=None, index=True)
    # 后续链路产生的关联任务 id 列表（队列 STRM 处理任务、目录展开任务等）
    related_task_ids: Optional[List[str]] = Field(default=None, sa_column=Column(get_json_type()))
    # 本次事件命中的 STRM 同步任务配置 id 列表（用于按「链接同步」任务维度筛选联动记录）
    strm_task_ids: Optional[List[str]] = Field(default=None, sa_column=Column(get_json_type()))
    first_seen_at: datetime = Field(default_factory=datetime.now, index=True)
    last_event_at: datetime = Field(default_factory=datetime.now, index=True)
    updated_at: datetime = Field(default_factory=datetime.now)


class FontSubtitleJob(SQLModel, table=True):
    """字体管家 — 字幕子集化任务记录

    每个上传的 ASS/SSA 字幕一条记录：记录解析出的引用字体、缺失字体、
    子集化状态与成品路径，供页面刷新后继续查看与下载。
    """
    __tablename__ = "font_subtitle_jobs"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "字体管家任务"
    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: str = Field(unique=True, index=True)
    filename: str = Field(index=True)
    stored_path: str
    status: str = Field(default="pending", index=True)  # pending/running/success/missing/failed
    referenced_fonts: List[str] = Field(sa_column=Column(get_json_type()), default_factory=list)
    missing_fonts: List[str] = Field(sa_column=Column(get_json_type()), default_factory=list)
    has_embedded: bool = Field(default=False)
    mode: Optional[str] = Field(default="default")        # 本次使用的处理模式
    output_kind: Optional[str] = Field(default="ass")     # ass=单个字幕 / zip=字体包
    output_path: Optional[str] = None
    output_name: Optional[str] = None
    output_size: int = Field(default=0)
    output_dir: Optional[str] = None                      # 实际输出目录（-o）
    subset_dir: Optional[str] = None                      # <stem>_subsetted 字体夹
    cleaned_path: Optional[str] = None                    # <stem>.cleaned.ass（清除内嵌产物）
    duration_ms: int = Field(default=0)
    error: Optional[str] = None
    log: Optional[str] = Field(default=None, sa_column=Column(Text))
    created_at: datetime = Field(default_factory=datetime.now, index=True)
    updated_at: datetime = Field(default_factory=datetime.now)


class ChatSession(SQLModel, table=True):
    """AI 助手对话会话（消息由前端维护，服务端存取并做体积控制）"""
    __tablename__ = "chat_sessions"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "AI对话会话"
    id: str = Field(primary_key=True)
    title: str = Field(default="新对话")
    updated_at: float = Field(default=0, index=True)
    message_count: int = Field(default=0)
    messages: List[Dict[str, Any]] = Field(sa_column=Column(get_json_type()), default_factory=list)
    agent_history: List[Dict[str, Any]] = Field(sa_column=Column(get_json_type()), default_factory=list)


class SkillEnabledState(SQLModel, table=True):
    """AI 技能启用状态（skill_id 对应技能目录名）"""
    __tablename__ = "skill_enabled_state"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "AI技能开关"
    skill_id: str = Field(primary_key=True)
    enabled: bool = Field(default=True)


class SeasonSplitRule(SQLModel, table=True):
    """番剧分季拆分规则（一部番一条）。

    `groups_json` 是人写的分组定义，`render_words` 是保存时编译好的渲染词文本；
    识别热路径只读内存里编译好的文本，不做任何计算。

    `origin` 只记「创建来源」（manual / sytmdb / auto），用来在规则库里区分卡片是怎么来的；
    后续无论被谁编辑都保持不变，编辑痕迹看 `updated_at`。
    """
    __tablename__ = "season_split_rules"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "分季规则"
    # tmdb_id 是外部给的天然主键，不能用 SERIAL 自增（避免建出无意义的序列）
    tmdb_id: int = Field(sa_column=Column(BigInteger, primary_key=True, autoincrement=False))
    title: Optional[str] = None
    status: str = Field(default="draft", index=True)      # draft / active / disabled
    reference: Optional[str] = None                        # tvdb / bangumi / curetmdb / gap / year / finale / fixed / manual
    # 这条规则是怎么来的（创建来源，写入后不再改）：
    # manual = 工作台手动生成/save，sytmdb = 「导入 SYTMDB」一键导入，auto = 识别链路自动生成
    # 升级前的老数据为 NULL（无法追溯，页面上显示为「历史」）
    origin: Optional[str] = Field(default=None, index=True)
    groups_json: List[Dict[str, Any]] = Field(sa_column=Column(get_json_type()), default_factory=list)
    overrides_json: Dict[str, Any] = Field(sa_column=Column(get_json_type()), default_factory=dict)
    excluded_json: List[Any] = Field(sa_column=Column(get_json_type()), default_factory=list)
    names_json: Dict[str, Any] = Field(sa_column=Column(get_json_type()), default_factory=dict)
    mapping_json: Dict[str, Any] = Field(sa_column=Column(get_json_type()), default_factory=dict)
    group_json: Dict[str, Any] = Field(sa_column=Column(get_json_type()), default_factory=dict)
    render_words: Optional[str] = Field(default=None, sa_column=Column(Text))
    tmdb_hash: Optional[str] = None
    # 保存时的季表指纹 `1:12,2:12`（季号:集数）：识别链路拿它和当前季表免费比对，
    # 结构变了才重排自动规则；老数据为 NULL，回退用 mapping_json 反推。
    structure_fp: Optional[str] = Field(default=None, sa_column=Column(Text))
    episode_total: int = Field(default=0)
    last_compiled_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class SeasonSplitBlacklist(SQLModel, table=True):
    """番剧分季黑名单（一部番一条）。

    `origin` 两个值：manual = 人加的（永不自动解除），auto = 判定加的（带判定记录）。
    自动条目把「当时凭什么判定」写在 `reason` / `decided_at` / `seasons_fp` / `use_absolute` 里：
    识别链路每次遇到它会拿当前季表 / 折算开关免费比一次（纯比较，不联网），前提变了才解除。

    `seasons_fp` 是季表指纹的紧凑文本（`1:12,2:12`，与 `season_split_rules.structure_fp` 同格式），
    只记季号 + 集数——季名、首播日不影响「要不要分季」，带进来只会让判定反复失效。
    """
    __tablename__ = "season_split_blacklist"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "分季黑名单"
    # 同 season_split_rules：tmdb_id 是外部给的天然主键，不建自增序列
    tmdb_id: int = Field(sa_column=Column(BigInteger, primary_key=True, autoincrement=False))
    origin: str = Field(default="manual", index=True)      # manual / auto
    reason: Optional[str] = Field(default=None, sa_column=Column(Text))   # single-season-short / no-split
    decided_at: Optional[datetime] = None                  # 入榜时间（自动条目才有）
    seasons_fp: Optional[str] = Field(default=None, sa_column=Column(Text))  # 1:12,2:12
    use_absolute: Optional[bool] = None                    # 判定时的「连番号折算」开关
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class FontImportJob(SQLModel, table=True):
    """字体管家 — 字体压缩包导入记录（导入任务的长期台账）

    每次「网页上传压缩包」或「整理时自动采集」都会在 data/fonts/import/<job_id>/
    下建一个工作目录（压缩包就存在它的 incoming/ 里，避免同名冲突）；
    这张表是导入记录的唯一事实来源：origin / 分析报告 / 入库结果都在这里，
    工作目录里不再写 meta.json / report.json / commit.json，
    只保留原始压缩包（可按保留策略清理）。
    """
    __tablename__ = "font_import_jobs"
    __table_args__ = {"schema": get_public_schema()}
    __admin_name__ = "字体导入记录"
    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: str = Field(unique=True, index=True)
    origin: str = Field(default="web", index=True)      # web=网页上传 / collect=整理自动采集
    status: str = Field(default="created", index=True)  # created/analyzed/committed/failed
    archive_names: List[str] = Field(sa_column=Column(get_json_type()), default_factory=list)
    archive_paths: List[str] = Field(sa_column=Column(get_json_type()), default_factory=list)
    counts: Dict[str, Any] = Field(sa_column=Column(get_json_type()), default_factory=dict)
    committed_count: int = Field(default=0)
    target: str = Field(default="")
    message: str = Field(default="", sa_column=Column(Text))
    # 分析报告（new/duplicate/conflict/invalid + 丢弃清单 + 探测/库信息），入库时同步更新
    report: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(get_json_type()))
    # 最近一次入库结果（committed/skipped/paths 等），替代旧的 commit.json
    commit_result: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(get_json_type()))
    created_at: datetime = Field(default_factory=datetime.now, index=True)
    updated_at: datetime = Field(default_factory=datetime.now)

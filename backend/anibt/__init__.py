"""AniBT 站点源模块。

只负责 AniBT 的“来源侧”能力，与下载/整理主链路解耦：
- constants: 命名空间、端点、上限
- fields:    anibt:* 结构化标签 → 项目 8 规格字段的映射与归一
- parser:    AniBT RSS XML 解析（产出通用 entries 形状 + site_facts）
- urls:      按 bgmId/groupSlug 生成订阅地址

其他来源（generic）不经过本模块，保持原有行为。
"""
from .constants import (
    ANIBT_NS,
    TORRENT_NS,
    DEFAULT_BASE_URL,
    GLOBAL_RSS_PATH,
    ANIME_RSS_PATH,
    PROVIDER,
)
from .fields import build_site_facts
from .parser import parse_entries
from .urls import build_rss_url, build_anime_feed_url, resolve_feed_url
from .season_catalog import ensure_catalog, lookup_by_bgm

__all__ = [
    "ANIBT_NS",
    "TORRENT_NS",
    "DEFAULT_BASE_URL",
    "GLOBAL_RSS_PATH",
    "ANIME_RSS_PATH",
    "PROVIDER",
    "build_site_facts",
    "parse_entries",
    "build_rss_url",
    "build_anime_feed_url",
    "resolve_feed_url",
    "ensure_catalog",
    "lookup_by_bgm",
]

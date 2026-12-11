"""通用资源处理流程（与 AniBT 完全独立）。

对外只暴露 service 函数，路由层只做接线：
- prepare_items:   批量识别资源标题 → 归一识别事实（facts）
- resolve_identity: 手填 BGM / TMDB → 补齐 facts 元数据
- expand_torrent:   下载 .torrent 并解析为文件清单
- push_items:       逐条推送到下载客户端（可选写种子清单）

本包只依赖全局底座（Matcher / torrent_manifest / SearchService / 元数据 Provider），
不 import anibt，也不写 DownloadHistory / TaskRecord。
"""
from .expand import expand_torrent
from .identity import resolve_identity
from .prepare import prepare_items
from .push import push_items

__all__ = [
    "prepare_items",
    "resolve_identity",
    "expand_torrent",
    "push_items",
]

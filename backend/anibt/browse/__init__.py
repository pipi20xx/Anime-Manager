"""AniBT 种子浏览门面。

对外只暴露 service 函数，路由层只做接线：
- fetch_anime_entries: 抓取/解析番剧 RSS
- group_seeds:        按制作组分组
- expand_seed:        展开单个种子的文件清单
- download_seeds:     逐条推送选中种子
"""
from .download import download_seeds
from .expand import expand_seed
from .fetch import fetch_anime_entries
from .seeds import group_seeds

__all__ = [
    "fetch_anime_entries",
    "group_seeds",
    "expand_seed",
    "download_seeds",
]

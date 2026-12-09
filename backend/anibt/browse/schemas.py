"""AniBT 种子浏览：请求/响应数据模型。

只放 Pydantic 模型与轻量类型，不含任何业务逻辑。
"""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class FileOverride(BaseModel):
    """单个文件的手动集号/跳过（用于合集：人工指定每个视频文件属于第几集）。"""

    rel_path: str
    episode: Optional[int] = None
    skip: bool = False


class SeedItem(BaseModel):
    """一颗被选中的种子；facts 为站点结构化事实（site_facts），原样用于推送到种子清单。"""

    link: str
    fallback_link: Optional[str] = None
    guid: Optional[str] = None
    title: str = ""
    facts: Optional[Dict[str, Any]] = None
    file_overrides: Optional[List[FileOverride]] = None


class ExpandRequest(BaseModel):
    """展开单个种子文件清单的请求。"""

    link: str


class DownloadRequest(BaseModel):
    """确认下载（一次性推送）请求。"""

    client_id: str
    save_path: Optional[str] = None
    category: Optional[str] = None
    tags: Optional[str] = None
    # 种子清单模式：默认开启，写入 torrent_manifest 供整理复用识别事实
    manifest: bool = Field(default=True)
    episode_offset: Optional[int] = Field(default=0)
    # 识别锁定（可选）：覆盖站点事实，写入种子清单以锁定 名称/TMDB 身份/类型/季度
    title: Optional[str] = None
    media_type: Optional[str] = None  # tv / movie
    season: Optional[int] = None
    tmdb_id: Optional[str] = None
    seeds: List[SeedItem] = Field(default_factory=list)

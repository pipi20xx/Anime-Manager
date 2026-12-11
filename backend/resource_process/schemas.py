"""通用资源处理：请求/响应数据模型。

只放 Pydantic 模型，不含任何业务逻辑。
"""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class PrepareItem(BaseModel):
    """一条待识别的资源（来自 Jackett 搜索 / Feed 条目 / 历史重推）。"""

    title: str = ""
    link: str = ""
    description: Optional[str] = None
    guid: Optional[str] = None
    fallback_link: Optional[str] = None
    size: Optional[int] = None


class PrepareRequest(BaseModel):
    """批量识别请求。"""

    items: List[PrepareItem] = Field(default_factory=list)


class IdentityRequest(BaseModel):
    """手填身份：BGM ID 或 TMDB ID（二选一）。"""

    bangumi_id: Optional[int] = None
    tmdb_id: Optional[str] = None
    media_type: Optional[str] = "tv"  # tv / movie（tmdb 生效）


class ExpandRequest(BaseModel):
    """展开单个资源文件清单的请求。"""

    link: str


class FileOverride(BaseModel):
    """单个文件的手动集号/跳过（合集人工指定每个视频文件属于第几集）。"""

    rel_path: str
    episode: Optional[int] = None
    skip: bool = False


class DownloadItem(BaseModel):
    """一条待推送的资源；facts 为前端合并用户手改后的识别事实。"""

    link: str
    fallback_link: Optional[str] = None
    guid: Optional[str] = None
    title: str = ""
    facts: Optional[Dict[str, Any]] = None
    episode_offset: Optional[int] = 0
    file_overrides: Optional[List[FileOverride]] = None


class ResourceDownloadRequest(BaseModel):
    """确认下载（一次性批量推送）请求。"""

    client_id: str
    save_path: Optional[str] = None
    category: Optional[str] = None
    tags: Optional[str] = None
    # 种子清单模式：默认开启，写入 torrent_manifest 供整理复用识别事实
    manifest: bool = Field(default=True)
    items: List[DownloadItem] = Field(default_factory=list)

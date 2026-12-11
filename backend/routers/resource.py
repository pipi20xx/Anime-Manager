"""通用资源处理接口（与 AniBT 无关）。

- POST /resource/prepare   批量识别资源标题 → facts
- POST /resource/identity  手填 BGM / TMDB → 补 facts
- POST /resource/expand    展开 .torrent 文件清单
- POST /resource/download  批量推送 + 写种子清单

业务逻辑全部在 resource_process 包，本文件只做接线。
"""
from fastapi import APIRouter, HTTPException

from clients.manager import ClientManager
from resource_process import (
    expand_torrent,
    prepare_items,
    push_items,
    resolve_identity,
)
from resource_process.schemas import (
    ExpandRequest,
    IdentityRequest,
    PrepareRequest,
    ResourceDownloadRequest,
)

router = APIRouter(prefix="/resource", tags=["通用资源处理"])


@router.post("/prepare", summary="批量识别资源标题")
async def prepare(req: PrepareRequest):
    """逐条识别资源标题，返回归一后的识别事实（facts）。"""
    if not req.items:
        return {"success": True, "results": []}
    results = await prepare_items([item.model_dump() for item in req.items])
    return {"success": True, "results": results}


@router.post("/identity", summary="手填 BGM/TMDB 补全识别事实")
async def identity(req: IdentityRequest):
    """按手填的 BGM ID 或 TMDB ID 查询元数据，返回 facts 片段。"""
    if not req.bangumi_id and not req.tmdb_id:
        raise HTTPException(status_code=400, detail="请提供 bangumi_id 或 tmdb_id")
    try:
        facts = await resolve_identity(req.bangumi_id, req.tmdb_id, req.media_type or "tv")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"success": True, "facts": facts}


@router.post("/expand", summary="展开资源文件清单")
async def expand(req: ExpandRequest):
    """下载并解析单个 .torrent，返回文件清单（预览与种子清单同源）。"""
    try:
        manifest = await expand_torrent(req.link)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"success": True, **manifest}


@router.post("/download", summary="批量推送资源（写种子清单）")
async def download(req: ResourceDownloadRequest):
    """把选中的资源逐条推送到下载客户端；种子清单模式默认开启。"""
    if not req.items:
        raise HTTPException(status_code=400, detail="未选择任何资源")
    if not ClientManager.get_client(req.client_id):
        raise HTTPException(status_code=400, detail="下载客户端不存在或未配置")

    results = await push_items(req)
    ok_count = sum(1 for r in results if r.get("ok"))
    return {"success": True, "ok_count": ok_count, "results": results}

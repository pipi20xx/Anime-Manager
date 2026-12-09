"""AniBT 站点源相关接口。

- 字幕组目录（原有）
- 种子浏览（详情页「搜索 AniBT」入口）：
    GET  /anibt/anime/{bgm_id}/seeds          按制作组返回种子
    POST /anibt/anime/{bgm_id}/seeds/expand   展开单个种子的文件清单
    POST /anibt/anime/{bgm_id}/download       一次性推送选中种子（默认写种子清单）
业务逻辑全部在 anibt.browse 包，本文件只做接线。
"""
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException

from anibt.browse import (
    download_seeds,
    expand_seed,
    fetch_anime_entries,
    group_seeds,
)
from anibt.browse.schemas import DownloadRequest, ExpandRequest
from anibt.group_catalog import ensure_groups
from clients.manager import ClientManager
from task_history import finish_task, log_task, start_task

router = APIRouter(tags=["AniBT 站点源"])

# RSS 单次返回条数达到该值即提示「可能被站点上限截断」，引导用户按制作组补全
_RSS_TRUNCATED_HINT = 50


@router.get("/anibt/subtitle-groups", summary="获取 AniBT 字幕组目录（缓存 7 天）")
async def get_subtitle_groups(force: bool = False):
    """返回 [{slug, name, status, total_releases, total_animes}]，按发布数倒序。"""
    groups = await ensure_groups(force=force)
    return {"success": True, "data": groups}


@router.get("/anibt/anime/{bgm_id}/seeds", summary="AniBT 番剧种子（按制作组分组）")
async def get_anime_seeds(
    bgm_id: int,
    group_slug: Optional[str] = None,
    complete: bool = False,
):
    """拉取该番种子并按制作组分组。

    - 默认：拉该番全部组的 RSS（可能受站点条数上限影响）；
    - complete=true 且指定 group_slug：按单组重新拼接 RSS，获取该组更完整的数据。
    """
    target_group = group_slug if complete else None
    try:
        data = await fetch_anime_entries(bgm_id, group_slug=target_group)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"拉取 AniBT 种子失败: {exc}")

    groups = group_seeds(data.get("entries") or [])
    total = sum(group.get("count", 0) for group in groups)
    return {
        "success": True,
        "bgm_id": bgm_id,
        "base_url": data.get("base_url"),
        "fetched_url": data.get("fetched_url"),
        "groups": groups,
        "total": total,
        "truncated": total >= _RSS_TRUNCATED_HINT,
    }


@router.post("/anibt/anime/{bgm_id}/seeds/expand", summary="展开 AniBT 种子文件清单")
async def expand_anibt_seed(bgm_id: int, req: ExpandRequest):
    """下载并解析单个 .torrent，返回文件清单（预览与种子清单同源）。"""
    try:
        manifest = await expand_seed(req.link)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc))
    return {"success": True, **manifest}


@router.post("/anibt/anime/{bgm_id}/download", summary="AniBT 一次性下载（推送选中种子）")
async def download_anibt_seeds(bgm_id: int, req: DownloadRequest):
    """把选中的种子逐条推送到下载客户端；种子清单模式默认开启。"""
    if not req.seeds:
        raise HTTPException(status_code=400, detail="未选择任何种子")
    if not ClientManager.get_client(req.client_id):
        raise HTTPException(status_code=400, detail="下载客户端不存在或未配置")

    task_id = f"anibt_oneshot_{uuid.uuid4().hex[:12]}"
    await start_task(task_id, "AniBT 一次性下载", f"BGM: {bgm_id}")
    try:
        await log_task(task_id, f"🚀 开始下载 {len(req.seeds)} 个种子（BGM: {bgm_id}）")
        results = await download_seeds(bgm_id, req, task_id=task_id)
        ok_count = sum(1 for r in results if r.get("ok"))
        await log_task(task_id, f"🏁 完成：成功 {ok_count}/{len(results)}")
        await finish_task(task_id, "completed", ok_count)
        return {"success": True, "results": results}
    except Exception as exc:  # noqa: BLE001
        await log_task(task_id, f"❌ 异常: {exc}", "ERROR")
        await finish_task(task_id, "error", 0)
        raise HTTPException(status_code=500, detail=str(exc))

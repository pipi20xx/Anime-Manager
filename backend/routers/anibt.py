"""AniBT 站点源相关接口。"""
from fastapi import APIRouter

from anibt.group_catalog import ensure_groups

router = APIRouter(tags=["AniBT 站点源"])


@router.get("/anibt/subtitle-groups", summary="获取 AniBT 字幕组目录（缓存 7 天）")
async def get_subtitle_groups(force: bool = False):
    """返回 [{slug, name, status, total_releases, total_animes}]，按发布数倒序。"""
    groups = await ensure_groups(force=force)
    return {"success": True, "data": groups}

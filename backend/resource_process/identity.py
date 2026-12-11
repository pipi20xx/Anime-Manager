"""手填 BGM / TMDB 身份 → 补齐 facts 元数据。

用于识别失败或用户想强制指定作品身份的场景：
- BGM：走 Bangumi 条目详情，写 bgm_id（整理走 bgm 身份，与 AniBT 的 bgm 直通一致）
- TMDB：走 TMDB 详情，写 tmdb_id（整理走 tmdb 身份）
返回的 facts 由前端合并进当前资源，随后随下载一起冻结进种子清单。
"""
import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


def _year_int(value: Any) -> Optional[int]:
    text = str(value or "")[:4]
    return int(text) if text.isdigit() else None


async def resolve_identity(
    bangumi_id: Optional[int] = None,
    tmdb_id: Optional[str] = None,
    media_type: str = "tv",
) -> Dict[str, Any]:
    """按 BGM 或 TMDB 查询元数据，返回 facts 片段。找不到抛 ValueError。"""
    # 延迟导入，避免启动期加载识别 Provider
    from recognition.data_provider.bangumi.client import BangumiProvider
    from recognition.data_provider.tmdb.client import TMDBProvider

    if bangumi_id:
        data = await BangumiProvider.get_subject_details(int(bangumi_id))
        if not data:
            raise ValueError(f"Bangumi 条目不存在: {bangumi_id}")
        title = data.get("title") or data.get("original_title")
        return {
            "bgm_id": int(bangumi_id),
            "bgm_title": title,
            "title": title,
            "media_type": "tv",
            "year": _year_int(data.get("release_date")),
            "poster_path": data.get("poster_path"),
            "release_date": data.get("release_date"),
        }

    if tmdb_id:
        mt = "movie" if str(media_type) == "movie" else "tv"
        data = await TMDBProvider().get_subject_details(str(tmdb_id), mt)
        if not data:
            raise ValueError(f"TMDB 条目不存在: {tmdb_id}")
        release_date = data.get("release_date") or data.get("first_air_date")
        return {
            "tmdb_id": str(tmdb_id),
            "title": data.get("title") or data.get("name"),
            "media_type": mt,
            "year": _year_int(data.get("year") or release_date),
            "poster_path": data.get("poster_path"),
            "release_date": release_date,
        }

    raise ValueError("请提供 bangumi_id 或 tmdb_id")

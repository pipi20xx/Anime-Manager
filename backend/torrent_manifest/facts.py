"""冻结识别事实：字段白名单、规范化、final_result 构造、文件名集号轻量解析。

原则（合集分层）：
- 番剧身份 / 季号：完全信任 RSS 标题识别结果（冻结），整理时不重判；
- 集号：单集种子直接用冻结值；合集（is_batch）从文件名轻量解析并做范围校验；
- 解析不出或越界 → 返回 None，由调用方回退原有完整识别。
"""
import logging
import os
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# 只允许这些字段进入 torrent_manifest.facts，防止把识别结果里的脏字段写进表
FACT_FIELDS = (
    "tmdb_id", "bgm_id", "bgm_title", "title", "media_type", "season", "episode",
    "end_episode", "is_batch", "year", "resolution", "team",
    "source", "video_encode", "audio_encode", "video_effect",
    "subtitle", "platform", "secondary_category", "origin_country",
    "release_date", "poster_path",
)


def _int_or_none(value: Any) -> Optional[int]:
    try:
        if value is None:
            return None
        if isinstance(value, float) and not value.is_integer():
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def normalize_facts(raw: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """从任意识别结果里挑白名单字段，并把 "1-12" 这类区间拆成 is_batch/end_episode。"""
    if not raw:
        return None
    out: Dict[str, Any] = {}
    for key in FACT_FIELDS:
        val = raw.get(key)
        if val is None or val == "" or val == "None":
            continue
        out[key] = val

    if not out.get("tmdb_id") and not out.get("bgm_id"):
        return None

    season = _int_or_none(out.get("season"))
    out["season"] = season if season is not None else 1

    ep_val = out.get("episode")
    is_batch = bool(out.get("is_batch"))
    end_ep = _int_or_none(out.get("end_episode"))

    if isinstance(ep_val, str) and "-" in ep_val:
        parts = ep_val.split("-", 1)
        begin = _int_or_none(parts[0].strip())
        end = _int_or_none(parts[1].strip())
        if begin is not None and end is not None and end > begin:
            out["episode"] = begin
            out["end_episode"] = end
            out["is_batch"] = True
            is_batch = True
            end_ep = end
    elif ep_val is not None:
        num = _int_or_none(ep_val)
        out["episode"] = num if num is not None else ep_val

    if is_batch:
        out["is_batch"] = True
        if end_ep is not None:
            out["end_episode"] = end_ep
    else:
        out.pop("end_episode", None)
        out.pop("is_batch", None)

    return out


def facts_from_feed_item(item: Any) -> Optional[Dict[str, Any]]:
    """从 FeedItem 提取冻结事实（不联网、不重复识别）。

    优先用 recognition_json（完整 final_result，含 year/二级分类/海报等），
    老数据没有该列时回退到既有识别列。
    tmdb_id 或 bgm_id 至少有一个才构成有效身份（AniBT 直填为 bgm 身份）。
    """
    if not item or not (getattr(item, "tmdb_id", None) or getattr(item, "bgm_id", None)):
        return None

    snap = getattr(item, "recognition_json", None)
    raw: Dict[str, Any] = dict(snap) if isinstance(snap, dict) and snap else {}

    col = {
        "tmdb_id": str(getattr(item, "tmdb_id")) if getattr(item, "tmdb_id", None) else None,
        "bgm_id": getattr(item, "bgm_id", None),
        "bgm_title": getattr(item, "bgm_title", None),
        "title": getattr(item, "tmdb_title", None) or getattr(item, "bgm_title", None),
        "media_type": getattr(item, "media_type", None) or "tv",
        "season": getattr(item, "season", None),
        "episode": getattr(item, "episode", None),
        "resolution": getattr(item, "resolution", None),
        "team": getattr(item, "team", None),
        "source": getattr(item, "source", None),
        "video_encode": getattr(item, "video_encode", None),
        "audio_encode": getattr(item, "audio_encode", None),
        "video_effect": getattr(item, "video_effect", None),
        "subtitle": getattr(item, "subtitle", None),
        "platform": getattr(item, "platform", None),
    }
    for key, value in col.items():
        if value not in (None, "", "None"):
            raw.setdefault(key, value)

    # final_result 用 category（电影/剧集）表达类型，这里统一成 media_type
    if not raw.get("media_type"):
        raw["media_type"] = "movie" if raw.get("category") == "电影" else "tv"

    return normalize_facts(raw)


def resolve_episode(filename: str, facts: Dict[str, Any]) -> Optional[int]:
    """决定当前文件属于第几集。

    - 非合集：直接采用冻结的 episode（RSS 已定死，不依赖文件名）；
    - 合集：必须从文件名轻量解析集号，且落在 [episode, end_episode] 范围内。
    """
    if not facts.get("is_batch"):
        return _int_or_none(facts.get("episode"))

    begin = _int_or_none(facts.get("episode"))
    end = _int_or_none(facts.get("end_episode"))
    if begin is None or end is None:
        return None

    try:
        from recognition_engine.tag_extractor import TagExtractor
        ep = TagExtractor._extract_tail_episode(filename)
    except Exception:  # noqa: BLE001 —— 提取失败按未命中处理
        ep = None

    if ep is None:
        return None
    if begin <= ep <= end:
        return ep
    logger.warning(
        f"[torrent_manifest] 文件名集号 E{ep} 超出 RSS 范围 E{begin}-E{end}: {filename}"
    )
    return None


def to_final_result(facts: Dict[str, Any], episode: Optional[int], filename: str, path: str) -> Dict[str, Any]:
    """构造与 recognize_full 的 final_result 形状一致的结果，供 Renamer 与后续流程零改动使用。"""
    media_type = facts.get("media_type") or "tv"
    category = "电影" if media_type == "movie" else "剧集"
    # 注意：不能用 `or 1`，否则特典的 season=0 会被吞成 1（变回正片 S1）
    season_raw = _int_or_none(facts.get("season"))
    season = season_raw if season_raw is not None else 1
    ep_str = str(int(episode)) if episode is not None else ""

    return {
        "path": path,
        "filename": filename,
        "title": facts.get("title") or "",
        "tmdb_id": str(facts.get("tmdb_id") or ""),
        "bgm_id": str(facts.get("bgm_id") or ""),
        "bgm_title": facts.get("bgm_title") or "",
        "year": facts.get("year"),
        "category": category,
        "secondary_category": facts.get("secondary_category"),
        "origin_country": facts.get("origin_country"),
        "season": season,
        "episode": ep_str,
        "resolution": facts.get("resolution"),
        "team": facts.get("team"),
        "source": facts.get("source"),
        "video_encode": facts.get("video_encode"),
        "audio_encode": facts.get("audio_encode"),
        "video_effect": facts.get("video_effect"),
        "subtitle": facts.get("subtitle"),
        "platform": facts.get("platform"),
        "processed_name": os.path.splitext(filename)[0],
        "poster_path": facts.get("poster_path"),
        "release_date": facts.get("release_date"),
    }

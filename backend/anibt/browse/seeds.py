"""把解析出的 entries 归一化为种子 DTO，并按制作组分组。

纯函数模块：不访问数据库、不发网络请求，便于单测。
"""
from typing import Any, Dict, List, Optional


def _to_int(value: Any) -> Optional[int]:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _seed_dto(entry: Dict[str, Any]) -> Dict[str, Any]:
    """单条 entry → 前端种子卡片 DTO。"""
    facts = entry.get("site_facts") or {}
    group_slug = facts.get("anibt_group_slug")
    group_name = facts.get("team") or group_slug or "未知制作组"
    return {
        "guid": entry.get("guid"),
        "title": entry.get("title") or "",
        "link": entry.get("link") or "",
        "fallback_link": entry.get("fallback_link"),
        "size": _to_int(entry.get("size")),
        "pub_date": entry.get("pub_date") or "",
        "group_slug": group_slug,
        "group_name": group_name,
        "episode": facts.get("episode"),
        "episode_raw": facts.get("anibt_episode_raw"),
        "is_batch": bool(facts.get("is_batch")),
        "media_type": facts.get("media_type"),
        "resolution": facts.get("resolution"),
        "subtitle": facts.get("subtitle"),
        "source": facts.get("source"),
        "video_encode": facts.get("video_encode"),
        "audio_encode": facts.get("audio_encode"),
        "platform": facts.get("platform"),
        "year": facts.get("year"),
        "facts": facts,
    }


def _episode_sort_key(seed: Dict[str, Any]) -> int:
    ep = seed.get("episode")
    if isinstance(ep, str) and "-" in ep:
        ep = ep.split("-", 1)[0]
    value = _to_int(ep)
    return value if value is not None else -1


def group_seeds(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按制作组聚合，返回 [{group_slug, group_name, count, latest_pub_date, seeds: []}]。

    - 组按最新发布时间倒序；
    - 组内种子按 集号倒序、再按发布时间倒序；
    - 无下载链接的条目直接丢弃（不能下载）。
    """
    grouped: Dict[str, Dict[str, Any]] = {}

    for entry in entries or []:
        seed = _seed_dto(entry)
        if not seed["link"]:
            continue
        key = seed["group_slug"] or seed["group_name"] or "unknown"
        group = grouped.get(key)
        if group is None:
            group = {
                "group_slug": seed["group_slug"],
                "group_name": seed["group_name"],
                "count": 0,
                "latest_pub_date": "",
                "seeds": [],
            }
            grouped[key] = group
        group["seeds"].append(seed)
        group["count"] += 1
        pub_date = seed["pub_date"] or ""
        if pub_date > (group["latest_pub_date"] or ""):
            group["latest_pub_date"] = pub_date

    result = list(grouped.values())
    for group in result:
        group["seeds"].sort(
            key=lambda s: (_episode_sort_key(s), s.get("pub_date") or ""),
            reverse=True,
        )
    result.sort(key=lambda g: g.get("latest_pub_date") or "", reverse=True)
    return result

"""AniBT RSS XML 解析。

AniBT 条目里带两个自定义命名空间：
- https://anibt.net/xmlns/rss/1.0/   （anibt:* 结构化标签）
- https://anibt.moe/xmlns/0.1/       （<torrent> infohash/contentLength/filename）

这里用标准库 ElementTree 直接解析，产出与通用 RSS 解析一致的 entries 形状，
并额外携带 site_facts（站点事实直填结果）。解析失败/坏值只记日志，不整条失败。
"""
import logging
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

from .constants import ANIBT_NS, TORRENT_NS, MAX_CUSTOM_TAGS, MAX_TAG_LEN
from .fields import build_site_facts, pick_episode_base

logger = logging.getLogger(__name__)


async def _lookup_episode_base(bgm_id: int) -> Optional[int]:
    """按 bgmId 读 Bangumi 章节，算 sort−ep 基准（首集正片）；失败返回 None。"""
    try:
        from recognition.data_provider.bangumi.client import BangumiProvider

        resp = await BangumiProvider.get_episodes(int(bgm_id), episode_type=0)
        return pick_episode_base((resp or {}).get("data") or [])
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[anibt] 计算 sort-ep 基准失败 bgmId={bgm_id}: {exc}")
        return None

# anibt 命名空间下的单值标签 → meta 内部键
_ANIBT_SINGLE_FIELDS = (
    ("type", "type"),
    ("releaseId", "release_id"),
    ("releasePageUrl", "release_page_url"),
    ("torrentUrl", "torrent_url"),
    ("bgmId", "bgm_id"),
    ("animeTitle", "anime_title"),
    ("animeTitleEnglish", "anime_title_english"),
    ("releaseTitle", "release_title"),
    ("episode", "episode"),
    ("episodeKey", "episode_key"),
    ("version", "version"),
    ("groupName", "group_name"),
    ("groupSlug", "group_slug"),
    ("resolution", "resolution"),
    ("subtitle", "subtitle"),
    ("format", "format"),
    ("fileSize", "file_size"),
)


def _text(el: Optional[ET.Element]) -> Optional[str]:
    if el is None:
        return None
    value = el.text
    if value is None:
        return None
    value = value.strip()
    return value or None


def _norm_guid(value: Optional[str]) -> str:
    guid = (value or "").strip()
    if len(guid) > 500:
        import hashlib

        return hashlib.md5(guid.encode()).hexdigest()
    return guid


def _extract_item_meta(item: ET.Element) -> Dict[str, Any]:
    """从单个 <item> 提取 AniBT 结构化标签与 torrent 命名空间信息。"""
    meta: Dict[str, Any] = {}

    for raw_tag, key in _ANIBT_SINGLE_FIELDS:
        el = item.find(f"{{{ANIBT_NS}}}{raw_tag}")
        value = _text(el)
        if value:
            meta[key] = value[:MAX_TAG_LEN]

    # language 可能重复出现（多语言 CHS+CHT+JP…），收集后以 + 连接
    lang_values: List[str] = []
    for el in item.findall(f"{{{ANIBT_NS}}}language"):
        value = _text(el)
        if value:
            lang_values.append(value[:MAX_TAG_LEN])
    if lang_values:
        meta["language"] = "+".join(lang_values)

    custom_tags: List[str] = []
    for el in item.findall(f"{{{ANIBT_NS}}}customTag")[:MAX_CUSTOM_TAGS]:
        value = _text(el)
        if value:
            custom_tags.append(value[:MAX_TAG_LEN])
    meta["custom_tags"] = custom_tags

    # <torrent xmlns="https://anibt.moe/xmlns/0.1/">
    tor = item.find(f"{{{TORRENT_NS}}}torrent")
    if tor is not None:
        meta["infohash"] = _text(tor.find(f"{{{TORRENT_NS}}}infohash"))
        meta["torrent_content_length"] = _text(tor.find(f"{{{TORRENT_NS}}}contentLength"))
        meta["torrent_filename"] = _text(tor.find(f"{{{TORRENT_NS}}}filename"))

    return meta


async def parse_entries(content: bytes, catalog: Optional[Dict[int, Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """解析 AniBT RSS，返回通用 entries 列表（含 site_facts）。

    entry 形状与 rss_core.scheduler 的通用解析一致：
    {title, link, fallback_link, description, guid, pub_date, site_facts, bgm_id, bgm_title}

    catalog: 可选 {bgm_id: {episodes, year, season_label, title}}，来自 AniBT 季度目录缓存。
    条目 bgmId 不在 catalog 时，会按 bgmId 定向查询一次（GET /api/seasons/anime?bgmId=）
    并写缓存，用于旧番/跨季番的集号回卷与 year 填充。
    """
    root = ET.fromstring(content)
    entries: List[Dict[str, Any]] = []
    resolved: Dict[int, Dict[str, Any]] = dict(catalog or {})
    missing_checked: set = set()
    base_cache: Dict[int, Optional[int]] = {}

    for item in root.findall("channel/item"):
        try:
            meta = _extract_item_meta(item)

            title = meta.get("release_title") or _text(item.find("title")) or "No Title"
            guid = _norm_guid(meta.get("release_id") or _text(item.find("guid")) or "")

            # 下载链接：优先 anibt:torrentUrl（直链 .torrent），其次 enclosure，最后 <link>
            link = meta.get("torrent_url") or ""
            enclosure = item.find("enclosure")
            enclosure_url = enclosure.get("url") if enclosure is not None else None
            if not link:
                link = enclosure_url or _text(item.find("link")) or ""
            if not guid:
                guid = _norm_guid(link)

            bgm_int = None
            try:
                bgm_raw = meta.get("bgm_id")
                if bgm_raw:
                    bgm_int = int(bgm_raw)
            except (TypeError, ValueError):
                bgm_int = None

            season_info = None
            if bgm_int is not None:
                season_info = resolved.get(bgm_int)
                if season_info is None and bgm_int not in missing_checked:
                    missing_checked.add(bgm_int)
                    from .season_catalog import lookup_by_bgm
                    season_info = await lookup_by_bgm(bgm_int)
                    if season_info:
                        resolved[bgm_int] = season_info

            episode_base = None
            if bgm_int is not None:
                if bgm_int not in base_cache:
                    base_cache[bgm_int] = await _lookup_episode_base(bgm_int)
                episode_base = base_cache[bgm_int]

            site_facts = build_site_facts(
                meta,
                season_episodes=season_info.get("episodes") if season_info else None,
                season_year=season_info.get("year") if season_info else None,
                episode_base=episode_base,
            )

            entries.append({
                "title": title,
                "link": link,
                "fallback_link": enclosure_url if enclosure_url and enclosure_url != link else None,
                "description": _text(item.find("description")) or "",
                "guid": guid,
                "pub_date": _text(item.find("pubDate")) or "",
                "size": meta.get("file_size"),
                "site_facts": site_facts,
                "bgm_id": site_facts.get("bgm_id") if site_facts else None,
                "bgm_title": site_facts.get("bgm_title") if site_facts else None,
            })
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[anibt] 单条解析失败（跳过该条）: {exc}")

    return entries

"""AniBT 站点标签 → 项目 8 规格字段的映射与归一。

设计原则：
- 只做“站点事实直填”：把 anibt:* 结构化标签转成项目 final_result 形状；
- 绝不参与集数身份判定：episode 来自 anibt:episodeKey（缺失回退 anibt:episode），
  标题身份来自 anibt:animeTitle；
- 类型按 episodeKey 保守分流（其余一律当剧集，不做季号推算）：
  MOVIE → 电影（无集号）；SP → 剧集 Season 0（特典）；纯数字/N-M/ONA/OVA 等 → 剧集 S1；
- 单个坏值丢弃并留原始值，绝不整条失败。

映射表入口（本文件）：
- RESOLUTION_MAP / VIDEO_CODEC_MAP / AUDIO_CODEC_MAP / SOURCE_MAP / PLATFORM_MAP
- LANGUAGE_MAP + LANG_CODE_ALIASES + _combo_prefix（字幕语言组合）
- SUBTITLE_MODE_MAP（封装方式：INTERNAL/EMBEDDED/EXTERNAL）
- build_site_facts（组装 final_result）
"""
import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ---------- 单维度映射 ----------

RESOLUTION_MAP = {
    "2160p": "4K",
    "1440p": "1440P",
    "1080p": "1080P",
    "720p": "720P",
    "540p": "540P",
    "480p": "480P",
    "360p": "360P",
}

# 键为归一化后的形式（小写、去 . 和 -）
VIDEO_CODEC_MAP = {
    "avc": "H.264",
    "hevc": "H.265",
    "x264": "H.264",
    "x265": "H.265",
    "av1": "AV1",
    "vc1": "VC1",
    "mpeg2": "MPEG2",
    "mpeg4": "MPEG4",
    "xvid": "Xvid",
    "divx": "DivX",
}

AUDIO_CODEC_MAP = {
    "aac": "AAC",
    "eac3": "E-AC-3",
    "ac3": "AC-3",
    "flac": "FLAC",
    "opus": "Opus",
    "vorbis": "Vorbis",
    "truehd": "TrueHD",
    "dts": "DTS",
    "dtshd": "DTS-HD",
    "dtshdma": "DTS-HD MA",
    "lpcm": "LPCM",
    "pcm": "LPCM",
}

SOURCE_MAP = {
    "webdl": "WEB-DL",
    "webrip": "WebRip",
    "bd": "Blu-ray",
    "bluray": "Blu-ray",
    "bdrip": "BD-Rip",
    "remux": "Remux",
    "hdtv": "HDTV",
    "uhdtv": "UHDTV",
    "uhd": "UHD",
    "dvdrip": "DVD-Rip",
    "dvd": "DVD",
}

PLATFORM_MAP = {
    "cr": "Crunchyroll",
    "abema": "AbemaTV",
    "bglobal": "B-Global",
    "baha": "Baha",
    "bilibili": "Bilibili",
    "netflix": "Netflix",
    "amazon": "Amazon",
    "disney": "Disney+",
    "disney+": "Disney+",
    "appletv+": "AppleTV+",
    "iqiyi": "iQIYI",
    "linetv": "LINE TV",
    "kktv": "KKTV",
    "youtube": "YouTube",
    "yt": "YouTube",
    "itunes": "iTunes",
    "hidive": "HIDIVE",
    "hulu": "Hulu",
    "hbo": "HBO",
    "playweb": "playWEB",
    "viu": "Viu",
    "unext": "U-NEXT",
    "catchplay": "CATCHPLAY",
    "friday": "friDay",
}

# ---------- 字幕语言 ----------

LANGUAGE_MAP = {
    "chs": "简体",
    "cht": "繁体",
    "jpn": "日文",
    "eng": "英文",
    "kor": "韩文",
    "fre": "法语",
    "ger": "德语",
    "ita": "意大利语",
    "spa": "西班牙语",
    "por": "葡萄牙语",
    "rus": "俄语",
    "ara": "阿拉伯语",
    "ind": "印尼语",
    "tha": "泰语",
    "vie": "越南语",
    "msa": "马来语",
    "pol": "波兰语",
}

# AniBT 语言码 → 项目内部规范码（兼容 CHS/CHT/JPN 与 JP/EN/KO 等 2 字母写法）
LANG_CODE_ALIASES = {
    "chs": "chs", "zh-cn": "chs", "zh": "chs", "gb": "chs", "cn": "chs",
    "cht": "cht", "zh-tw": "cht", "zh-hant": "cht", "tw": "cht", "hk": "cht",
    "jpn": "jpn", "jp": "jpn", "ja": "jpn",
    "eng": "eng", "en": "eng",
    "kor": "kor", "kr": "kor", "ko": "kor",
    "fre": "fre", "fr": "fre",
    "ger": "ger", "de": "ger",
    "ita": "ita", "it": "ita",
    "spa": "spa", "es": "spa",
    "por": "por", "pt": "por",
    "rus": "rus", "ru": "rus",
    "ara": "ara", "ar": "ara",
    "ind": "ind", "id": "ind",
    "tha": "tha", "th": "tha",
    "vie": "vie", "vi": "vie",
    "msa": "msa", "ms": "msa",
    "pol": "pol", "pl": "pol",
}

SUBTITLE_MODE_MAP = {
    "internal": "内封",
    "embedded": "内嵌",
    "external": "外挂",
}

# 可组合成项目规范值「简繁日英…」前缀的语言（顺序即拼接顺序）
_COMBO_CODES = ("chs", "cht", "jpn", "eng")
_COMBO_SHORT = {"chs": "简", "cht": "繁", "jpn": "日", "eng": "英"}


def _combo_prefix(codes: List[str]) -> str:
    return "".join(_COMBO_SHORT[c] for c in _COMBO_CODES if c in codes)


def _norm_key(value: Any) -> str:
    return str(value or "").strip().lower().replace(".", "").replace("-", "")


def _first_mapped(tags: List[str], table: Dict[str, str]) -> Optional[str]:
    for tag in tags:
        mapped = table.get(_norm_key(tag))
        if mapped:
            return mapped
    return None


def map_resolution(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    return RESOLUTION_MAP.get(raw.strip().lower(), raw.strip())


def map_video_encode(tags: List[str]) -> Optional[str]:
    return _first_mapped(tags, VIDEO_CODEC_MAP)


def map_audio_encode(tags: List[str]) -> Optional[str]:
    return _first_mapped(tags, AUDIO_CODEC_MAP)


def map_source(tags: List[str]) -> Optional[str]:
    return _first_mapped(tags, SOURCE_MAP)


def map_platform(tags: List[str]) -> Optional[str]:
    return _first_mapped(tags, PLATFORM_MAP)


def _split_languages(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    parts = []
    for chunk in str(raw).replace("&", ",").replace("/", ",").replace("+", ",").split(","):
        token = chunk.strip()
        if token:
            parts.append(token)
    return parts


def _normalize_lang_codes(language: Optional[str]) -> List[str]:
    """把 AniBT 语言串（如 CHS+JP / CHS,CHT）归一成项目规范语言码列表，去重保序。"""
    codes: List[str] = []
    for token in _split_languages(language):
        code = LANG_CODE_ALIASES.get(token.lower())
        if code and code not in codes:
            codes.append(code)
    return codes


def map_subtitle(
    subtitle: Optional[str],
    language: Optional[str],
    tags: List[str],
) -> Optional[str]:
    """组合 anibt:subtitle（封装方式）与 anibt:language（语言）。

    - NONE → 「无字幕」（保留在 subtitle 字段，可被匹配条件显式筛选）；
    - INTERNAL/EMBEDDED/EXTERNAL + 语言 → 「简体内封」这类项目规范值；
    - 有封装方式但无语言 → 只给封装方式（内封/内嵌/外挂）；
    - 多语言里只取可组合的简/繁/日/英，其余冷门语言在无中文时才用全名。
    """
    mode_raw = (subtitle or "").strip().lower()
    if mode_raw == "none":
        return "无字幕"
    if not mode_raw:
        return None

    mode = SUBTITLE_MODE_MAP.get(mode_raw)
    if not mode:
        return None

    lang_codes = _normalize_lang_codes(language)
    if not lang_codes:
        return mode

    supported = [c for c in lang_codes if c in _COMBO_CODES]
    if len(supported) >= 2:
        lang_part = _combo_prefix(supported)
    elif len(supported) == 1:
        lang_part = LANGUAGE_MAP[supported[0]]
    else:
        # 全是冷门语言（韩/法/德等）→ 取第一个全名
        lang_part = LANGUAGE_MAP.get(lang_codes[0])

    return f"{lang_part}{mode}"


def _int_or_none(value: Any) -> Optional[int]:
    try:
        if value is None or value == "" or value == "None":
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def _episode_from_key(episode_key: Any, episode: Any) -> Optional[str]:
    """解析 AniBT 集号身份。

    - 纯数字 → 单集；
    - N-M → 区间合集（is_batch 由上层 normalize 拆分）；
    - 其他（如「合集」）→ 返回 None，站点直填继续但集号未知。
    """
    if episode_key is not None and str(episode_key).strip():
        key = str(episode_key).strip()
        if key.isdigit():
            return str(int(key))
        if "-" in key:
            return key
        return None
    ep_int = _int_or_none(episode)
    return str(ep_int) if ep_int is not None else None


def _apply_season_rollover(episode: Optional[str], season_episodes: Optional[int]) -> Optional[str]:
    """按本季总集数做自动回卷：组号 > 本季总集数时取模映射回 1..N。

    - 单集：49 -> ((49-1) % 12) + 1 = 1
    - 区间：49-60 -> 1-12
    - 组号 <= 本季总集数：不变（保持 1..N 或原始区间）
    """
    if not episode or not season_episodes or season_episodes <= 0:
        return episode

    if "-" in episode:
        try:
            begin, end = episode.split("-", 1)
            b, e = int(begin), int(end)
        except ValueError:
            return episode
        if b <= season_episodes:
            return episode
        offset = ((b - 1) // season_episodes) * season_episodes
        return f"{b - offset}-{e - offset}"

    num = _int_or_none(episode)
    if num is not None and num > season_episodes:
        return str(((num - 1) % season_episodes) + 1)
    return episode


def pick_episode_base(episodes_data: Any) -> Optional[int]:
    """从 Bangumi 章节列表里算出「本季起点偏移」= 首个正集的 (sort - ep)。

    - 取第一集真正的正片（跳过 type≠0、sort<=0、ep<=0 的第 0 话/非正片）；
    - 第一季 sort=1/ep=1 → 0；续季如 sort=50/ep=1 → 49。
    返回 None 表示没有可用锚点（调用方回退旧的取模回卷）。
    """
    for ep in episodes_data or []:
        if not isinstance(ep, dict):
            continue
        if ep.get("type") not in (0, None):
            continue
        sort_val, ep_val = ep.get("sort"), ep.get("ep")
        if not isinstance(sort_val, (int, float)) or not isinstance(ep_val, (int, float)):
            continue
        if sort_val <= 0 or ep_val <= 0:
            continue
        return int(sort_val) - int(ep_val)
    return None


def _apply_episode_base(episode: Optional[str], base: int) -> Optional[str]:
    """按「本季起点」平移：把 AniBT 发布组的连续/跨季集号压回本季 1..N。

    base = Bangumi 首集的 (sort - ep)，即该季在全系列里的绝对起点偏移：
    - 第一季：sort=1, ep=1 → base=0（不平移）；
    - 第三季 Part.2：sort=50, ep=1 → base=49（50 → 1、51 → 2）。

    为避免把「本身就按 1..N 发布」的字幕组误伤成 0/负数，
    一旦平移结果 <= 0，就按原集号返回（此时它原本就已从 1 开始）。
    """
    if not episode:
        return episode
    offset = int(base)
    if offset == 0:
        return episode
    if "-" in episode:
        try:
            begin_s, end_s = episode.split("-", 1)
            begin, end = int(begin_s), int(end_s)
        except ValueError:
            return episode
        if begin - offset <= 0:
            return episode
        return f"{begin - offset}-{end - offset}"
    num = _int_or_none(episode)
    if num is None or num - offset <= 0:
        return episode
    return str(num - offset)


def build_site_facts(
    meta: Dict[str, Any],
    season_episodes: Optional[int] = None,
    season_year: Optional[int] = None,
    episode_base: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """把 AniBT 条目元数据构造成 final_result 形状的站点事实。

    身份不完整（缺 bgmId）时返回 None，由调用方回退常规识别。
    season_episodes 为 AniBT 季度目录缓存中的本季总集数，用于跨季组号的自动回卷；
    season_year 为季度缓存中的年份，用于重命名模板 {year} 填充；
    episode_base = Bangumi 首集的 (sort - ep)：提供时优先据此把集号平移回本季
    1..N（如第三季 Part.2 的第 50 话 → 第 1 集），否则回退到 season_episodes 取模回卷。
    """
    bgm_id = _int_or_none(meta.get("bgm_id"))
    if bgm_id is None:
        return None

    tags = meta.get("custom_tags") or []
    known_tag_set = (
        set(VIDEO_CODEC_MAP) | set(AUDIO_CODEC_MAP) | set(SOURCE_MAP) | set(PLATFORM_MAP)
    )
    unknown_tags = [t for t in tags if t and _norm_key(t) not in known_tag_set]

    title = meta.get("anime_title") or meta.get("anime_title_english") or meta.get("release_title")
    episode_key = str(meta.get("episode_key") or "").strip().upper()
    raw_episode: Optional[str] = None

    if episode_key == "MOVIE":
        # 站点明确标注电影：媒体类型为 movie，电影没有集号/季概念
        media_type, category, season, episode, is_batch = "movie", "电影", 1, None, False
    elif episode_key == "SP":
        # 站点标注特典：归剧集的 Season 0（Emby 的 Specials），集号取站点给定值（站点给 0 即 0）
        media_type, category, season = "tv", "剧集", 0
        sp_ep = _int_or_none(meta.get("episode"))
        episode = str(sp_ep) if sp_ep is not None else None
        raw_episode = episode
        is_batch = False
    else:
        # 其余（纯数字 / N-M 区间 / ONA / OVA …）保持原逻辑：一律按剧集处理
        media_type, category, season = "tv", "剧集", 1
        raw_episode = _episode_from_key(meta.get("episode_key"), meta.get("episode"))
        if episode_base is not None:
            # 按「本季起点」平移（sort首集 - ep首集）
            episode = _apply_episode_base(raw_episode, episode_base)
        else:
            episode = _apply_season_rollover(raw_episode, season_episodes)
        # 区间/合集由 normalize_facts 拆分（"13-24" -> episode=13/end_episode=24/is_batch）
        is_batch = bool(episode and "-" in episode)

    facts: Dict[str, Any] = {
        "bgm_id": bgm_id,
        "bgm_title": title,
        "title": title,
        "tmdb_id": None,
        "media_type": media_type,
        "category": category,
        "season": season,
        "year": str(season_year) if season_year else None,
        "episode": episode,
        "is_batch": is_batch,
        "resolution": map_resolution(meta.get("resolution")),
        "team": meta.get("group_name"),
        "source": map_source(tags),
        "video_encode": map_video_encode(tags),
        "audio_encode": map_audio_encode(tags),
        "video_effect": None,
        "subtitle": map_subtitle(meta.get("subtitle"), meta.get("language"), tags),
        "platform": map_platform(tags),
        # 站点原始事实（不入 8 字段过滤，保留在 recognition_json 供排查/后续扩展）
        "anibt_group_slug": meta.get("group_slug"),
        "anibt_format": meta.get("format"),
        "anibt_version": meta.get("version"),
        "anibt_subtitle_raw": meta.get("subtitle"),
        "anibt_language_raw": meta.get("language"),
        "anibt_infohash": meta.get("infohash"),
        "anibt_tags": unknown_tags,
        # 归一相关：原始站点集号 + 本季起点偏移（供前端显示「原号 / 排序」小字、排查）
        "anibt_episode_raw": raw_episode,
        "anibt_episode_base": episode_base,
    }
    return facts

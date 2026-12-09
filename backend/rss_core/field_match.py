# -*- coding: utf-8 -*-
"""
媒体规格字段的统一条件匹配。

洗版规则 (FilterRule.conditions) 与订阅过滤 (Subscription.filter_*) 的
匹配语义在此统一定义, 两处都必须走这里, 避免语义漂移。

策略说明:
    exact     - 整串精确匹配 (小写), 规则值支持逗号分隔多值
    subtitle  - 字幕语言: 默认整串精确匹配, 另支持通用目标
                「中文」命中任意含简体/繁体的条目值 (简体内封、简日双语、繁日外挂、简繁日内封…)
                「简体」命中任意含简体的条目值, 「繁体」命中任意含繁体的条目值
    composite - 复合值 token 匹配: 条目值可能是 "." 拼接的复合串
                (如 "UHD.Blu-ray.Remux"/"Dolby Vision.HDR10+"), 拆 token 后
                只要包含规则目标即可命中
    fuzzy     - 整串归一化匹配 (去 "."/"-" + 别名), 规则值支持逗号分隔多值
    token     - 空格分词 n-gram 匹配, 用于音频 ("FLAC 2.0 DTS 5.1" 这类
                多 codec 标签串, 目标 "FLAC" 或 "FLAC 2.0" 均可命中)
"""
import re

# 匹配端别名归一表: 键/值均为小写、去掉 "." 和 "-" 后的形式。
# 匹配前对规则值和条目 token 统一走 normalize_token, 常见混用写法在这里收敛。
# 只收录真实存在分歧的写法, 归一化后形式相同的无需列出。
TOKEN_ALIASES = {
    # 介质来源
    "bd": "bluray", "blu": "bluray",
    # 视频编码
    "hevc": "h265", "x265": "h265",
    "avc": "h264", "x264": "h264",
    # 音频编码
    "ddp": "eac3", "dd": "ac3",
    "thd": "truehd", "pcm": "lpcm",
    # 视频特效
    "dovi": "dolby vision", "dolbyvision": "dolby vision",
}


def normalize_token(tok: str) -> str:
    """小写并去掉 '.'/'-', 再走别名表。规则值与条目 token 都要过一遍。"""
    t = tok.strip().lower().replace(".", "").replace("-", "")
    return TOKEN_ALIASES.get(t, t)


FIELD_MATCH_STRATEGY = {
    "resolution": "exact",
    "team": "exact",
    "subtitle": "subtitle",
    "platform": "exact",
    "source": "composite",
    "video_effect": "composite",
    "video_encode": "fuzzy",
    "audio_encode": "token",
}

# 档案级条件键（作品级属性，来自 TMDB 深度档案，语义同二级分类规则 criteria）。
# 不参与资源规格匹配（check_conditions），由 TmdbFullClassifier._check_rule_match 评估。
ARCHIVE_CONDITION_KEYS = {
    "genre_ids", "company_ids", "keyword_ids",
    "origin_country", "original_language", "year", "title",
}


def rule_targets(rule_val: str) -> list:
    return [t.strip() for t in rule_val.split(',') if t.strip()]


# 字幕语言通用目标值: 选中「中文」即代表任意含简体/繁体的规范值。
# 同时容忍手输的常见别名; 比较时统一小写。
CHINESE_SUBTITLE_TARGETS = {"中文", "中文字幕", "中", "chinese", "chi", "zh"}
# 「简体」/「繁体」通用目标: 分别命中任意含简体 / 含繁体的规范值。
# 同样容忍手输的常见别名与字幕代码 (CHS/SC/GB/JPSC、CHT/TC/BIG5/JPTC)。
SIMPLIFIED_SUBTITLE_TARGETS = {
    "简体", "简中", "简", "简体中文", "簡體", "簡",
    "chs", "sc", "gb", "jpsc", "simplified", "zh-hans", "zhhans",
}
TRADITIONAL_SUBTITLE_TARGETS = {
    "繁体", "繁中", "繁", "繁体中文", "繁體", "cht", "tc", "big5", "jptc",
    "traditional", "zh-hant", "zhhant",
}

# 条目值里代表中文的字幕代码 (CHS/CHT 及常见简体/繁体短码, 含 JPSC/JPTC 复合码)。
# 整值通常是「简体内封」这类规范值, 但自定义翻译/直通值可能仍是代码, 一并认作中文。
_CHINESE_SUBTITLE_CODE_RE = re.compile(
    r"(?i)(?<![a-z])(?:chinese|chi|chs|cht|jpsc|jptc|sc|tc|gb|big5|zh)(?![a-z])"
)
# 条目值里分别代表简体 / 繁体的字幕代码。
_SIMPLIFIED_SUBTITLE_CODE_RE = re.compile(
    r"(?i)(?<![a-z])(?:chs|sc|gb|jpsc)(?![a-z])"
)
_TRADITIONAL_SUBTITLE_CODE_RE = re.compile(
    r"(?i)(?<![a-z])(?:cht|tc|big5|jptc)(?![a-z])"
)


def _is_chinese_subtitle_value(item_val: str) -> bool:
    """条目字幕值是否属于中文 (简/繁、中文/中字, 或 CHS/CHT 等字幕代码)。"""
    if ("简" in item_val or "簡" in item_val or "繁" in item_val
            or "中文" in item_val or "中字" in item_val):
        return True
    return bool(_CHINESE_SUBTITLE_CODE_RE.search(item_val))


def _is_simplified_subtitle_value(item_val: str) -> bool:
    """条目字幕值是否含简体 (简/簡, 或 CHS/SC/GB/JPSC 等字幕代码)。"""
    if "简" in item_val or "簡" in item_val:
        return True
    return bool(_SIMPLIFIED_SUBTITLE_CODE_RE.search(item_val))


def _is_traditional_subtitle_value(item_val: str) -> bool:
    """条目字幕值是否含繁体 (繁/繁體, 或 CHT/TC/BIG5/JPTC 等字幕代码)。"""
    if "繁" in item_val:
        return True
    return bool(_TRADITIONAL_SUBTITLE_CODE_RE.search(item_val))


def _match_subtitle(rule_val, item_val) -> bool:
    """字幕语言匹配: 整值精确匹配, 并支持「中文」「简体」「繁体」通用目标。"""
    if not rule_val or not str(rule_val).strip():
        return True
    if not item_val:
        return False
    item_norm = str(item_val).strip()
    item_lower = item_norm.lower()
    for target in rule_targets(str(rule_val)):
        t = target.strip()
        if not t:
            continue
        tl = t.lower()
        if tl in CHINESE_SUBTITLE_TARGETS:
            if _is_chinese_subtitle_value(item_norm):
                return True
        elif tl in SIMPLIFIED_SUBTITLE_TARGETS:
            if _is_simplified_subtitle_value(item_norm):
                return True
        elif tl in TRADITIONAL_SUBTITLE_TARGETS:
            if _is_traditional_subtitle_value(item_norm):
                return True
        elif tl == item_lower:
            return True
    return False


def _norm_tokens(s: str, seps: str) -> list:
    return [normalize_token(t) for t in re.split(seps, s) if t.strip()]


def _token_ngrams(tokens: list) -> set:
    return {" ".join(tokens[i:j + 1])
            for i in range(len(tokens))
            for j in range(i, min(i + 3, len(tokens)))}


def match_field(rule_val, item_val, strategy: str = "exact") -> bool:
    """单字段匹配。规则值为空 -> 不限制; 规则有值而条目为空 -> 不匹配。"""
    if not rule_val or not str(rule_val).strip():
        return True
    if not item_val:
        return False

    rule_val = str(rule_val)
    if strategy == "subtitle":
        return _match_subtitle(rule_val, item_val)

    if strategy == "exact":
        targets = [t.lower() for t in rule_targets(rule_val)]
        return str(item_val).strip().lower() in targets

    if strategy == "fuzzy":
        item_norm = normalize_token(str(item_val))
        return any(normalize_token(t) == item_norm for t in rule_targets(rule_val))

    seps = r'[.\s]+' if strategy == "composite" else r'\s+'
    ngrams = _token_ngrams(_norm_tokens(str(item_val), seps))
    return any(" ".join(_norm_tokens(t, seps)) in ngrams for t in rule_targets(rule_val))


def check_conditions(conditions: dict, item: dict) -> bool:
    """按 FIELD_MATCH_STRATEGY 逐字段检查 conditions (键与 item 键同名)。"""
    conditions = conditions or {}
    for key, strategy in FIELD_MATCH_STRATEGY.items():
        if not match_field(conditions.get(key), item.get(key), strategy):
            return False
    return True

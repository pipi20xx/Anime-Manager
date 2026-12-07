from typing import List, Dict, Any, Optional, Union
import logging

from rss_core.field_match import check_conditions

logger = logging.getLogger(__name__)

# 识别解析匹配条件键（资源级规格字段，与 field_match.FIELD_MATCH_STRATEGY 一致）
SPEC_CRITERIA_KEYS = {
    "resolution", "team", "source", "video_encode",
    "audio_encode", "subtitle", "video_effect", "platform",
}

class TmdbFullClassifier:
    """
    专门负责“二级分类”逻辑计算的处理器。
    已增强：自动适配 PostgreSQL JSONB 数据类型和字段别名。
    """

    @staticmethod
    def empty_features() -> Dict[str, Any]:
        """空特征模板：档案缺失/未命中时使用，保证 _check_rule_match 键齐全、按不匹配处理。"""
        return {
            "title": "", "titles": [], "genres": set(), "companies": set(), "keywords": set(),
            "lang": None, "countries": set(), "year": "",
        }

    @staticmethod
    def build_features(data: Dict[str, Any]) -> Dict[str, Any]:
        """从档案数据构建分类特征（流派/公司/关键词/国家/语言/年份/标题）。

        二级分类计算与 TMDB 屏蔽的档案级条件共用此口径，保证语义一致。
        """
        # 核心增强：全方位提取特征
        def _to_set(val):
            if not val: return set()
            # 如果是列表 (JSONB 直接解析出来的)
            if isinstance(val, list):
                res = set()
                for x in val:
                    if isinstance(x, dict): # 处理 [{'id': 16, 'name': '...'}]
                        res.add(str(x.get('id') or x.get('iso_3166_1') or ""))
                    else:
                        res.add(str(x))
                return {s for s in res if s}
            # 如果是字符串 (16,35)
            return set(str(x).strip() for x in str(val).split(",") if str(x).strip())

        # 智能获取字段 (支持新旧字段名别名)
        def _get_field(keys: List[str]):
            for k in keys:
                if data.get(k): return data[k]
            return None

        # 名称匹配候选：锁定名 → 官方标题 → 原始标题 → name（任一子串命中即可）
        def _get_titles():
            out: List[str] = []
            for k in ["custom_title", "title", "original_title", "name"]:
                v = data.get(k)
                if v and str(v).strip():
                    s = str(v).strip()
                    if s not in out:
                        out.append(s)
            return out

        meta_feat = {
            "title": str(_get_field(["custom_title", "title", "original_title", "name"]) or ""),
            "titles": _get_titles(),
            "genres": _to_set(_get_field(["genre_ids", "genres"])),
            "companies": _to_set(_get_field(["company_ids", "production_companies"])),
            "keywords": _to_set(_get_field(["keyword_ids", "keywords"])),
            "lang": _get_field(["original_language", "lang"]),
            "countries": _to_set(_get_field(["origin_country", "original_country"])),
            "year": str(_get_field(["first_air_date", "release_date", "year"]) or "")[:4]
        }

        # 额外加权：从 full_data 提取中文国家名（如：日本）
        if data.get("full_data") and isinstance(data["full_data"], dict):
            fd = data["full_data"]
            # 提取 production_countries 里的名称
            pcs = fd.get("production_countries", [])
            if isinstance(pcs, list):
                for pc in pcs:
                    if isinstance(pc, dict) and pc.get("name"):
                        meta_feat["countries"].add(pc["name"])

        return meta_feat

    @staticmethod
    async def calculate_with_data(
        tmdb_id: str,
        media_type: str,
        secondary_rules: List[Dict[str, Any]],
        data: Dict[str, Any],
        resource: Optional[Dict[str, Any]] = None,
    ) -> str:
        if not data or not secondary_rules:
            return ""

        meta_feat = TmdbFullClassifier.build_features(data)

        matched_names = []
        for rule in secondary_rules:
            if not rule.get("enabled", True): continue
            target = rule.get("target", "all")
            if target != "all" and target != media_type: continue
            
            # 兼容规则定义的字段名
            criteria = rule.get("criteria", {})
            if not criteria: continue

            # 拆分：档案级条件（作品属性）与识别解析条件（资源规格字段）
            archive_criteria = {k: v for k, v in criteria.items() if k not in SPEC_CRITERIA_KEYS}
            spec_criteria = {k: v for k, v in criteria.items() if k in SPEC_CRITERIA_KEYS}

            if archive_criteria and not TmdbFullClassifier._check_rule_match(archive_criteria, meta_feat):
                continue
            if spec_criteria and (resource is None or not check_conditions(spec_criteria, resource)):
                continue
            if not archive_criteria and not spec_criteria:
                continue

            matched_names.append(rule["name"])

        return "/".join(matched_names)

    @staticmethod
    def _check_rule_match(criteria: Dict[str, Any], meta: Dict[str, Any]) -> bool:
        if not any(v for v in criteria.values() if v):
            return False

        # 定义匹配映射
        mapping = {
            "genre_ids": "genres",
            "origin_country": "countries",
            "original_country": "countries", # 兼容旧规则
            "company_ids": "companies",
            "keyword_ids": "keywords",
            "original_language": "lang"
        }

        for crit_key, meta_key in mapping.items():
            val = criteria.get(crit_key)
            if val:
                rule_set = set(str(x).strip() for x in val.replace(" ", "").split(",") if x)
                # 特殊处理语言 (字符串匹配)
                if meta_key == "lang":
                    if meta["lang"] not in rule_set: return False
                # 其他字段 (集合交集匹配)
                elif not (rule_set & meta[meta_key]):
                    return False
        
        # 年份匹配
        if criteria.get("year"):
            ry = str(criteria["year"]).strip()
            if "-" in ry:
                try:
                    start, end = map(int, ry.split("-"))
                    if not (start <= int(meta["year"]) <= end): return False
                except: return False
            elif meta["year"] != ry:
                return False

        # [NEW] 标题/名称匹配 (支持多个关键词，逗号分隔，命中任意一个即可)
        # 候选标题：锁定名(custom_title) → 官方标题(title) → 原始标题(original_title) → name，任一子串命中即算匹配
        if criteria.get("title"):
            keywords = [k.strip() for k in criteria["title"].replace("，", ",").split(",") if k.strip()]
            candidates = meta.get("titles")
            if not candidates:
                candidates = [meta.get("title") or ""]
            lows = [str(c).lower() for c in candidates if c]
            if not any(k.lower() in c for k in keywords for c in lows):
                return False

        return True

    @staticmethod
    async def calculate(tmdb_id: str, media_type: str, secondary_rules: List[Dict[str, Any]], deep_meta: Optional[Union[Dict, Any]], resource: Optional[Dict[str, Any]] = None) -> str:
        # 复用 data 计算逻辑
        data = deep_meta if isinstance(deep_meta, dict) else (deep_meta.model_dump() if deep_meta else {})
        return await TmdbFullClassifier.calculate_with_data(tmdb_id, media_type, secondary_rules, data, resource=resource)

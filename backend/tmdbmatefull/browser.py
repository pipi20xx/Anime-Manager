from typing import Dict, Any, List, Optional
import logging
from datetime import datetime
from sqlmodel import select, col, or_
from sqlalchemy import func, not_, and_, cast, Text
from sqlalchemy.dialects.postgresql import array as pg_array, ARRAY as PG_ARRAY
from .models import TmdbDeepMeta, RefGenre, RefCompany, RefKeyword
from .database import TmdbFullDB

logger = logging.getLogger("TmdbFullBrowser")

class TmdbFullBrowser:
    """
    专门负责从 PostgreSQL 超级表中检索和展示数据的处理器
    """

    @staticmethod
    def _parse_id_list(val) -> list:
        """把 '16,10749' / [16,10749] 这类来源归一为 int 列表（非法项丢弃）"""
        if not val:
            return []
        raw = val if isinstance(val, (list, tuple)) else str(val).split(",")
        out = []
        for x in raw:
            try:
                out.append(int(str(x).strip()))
            except (TypeError, ValueError):
                pass
        return out

    @staticmethod
    async def browse(
        page: int = 1,
        page_size: int = 20,
        search: str = None,
        media_type: str = None,
        genre_ids=None,
        company_ids=None,
        keyword_ids=None,
        origin_country=None,
        original_language=None,
        title=None,
        year_from: int = None,
        year_to: int = None,
        title_lang: str = None,
    ) -> Dict[str, Any]:
        """分页浏览并支持全字段搜索 + 结构化筛选

        筛选口径与「二级分类规则 / 添加屏蔽条目-档案条件」完全一致
        （见 TmdbFullClassifier._check_rule_match）：流派/公司/关键词/国家 为集合交集，
        语言为精确多值，年份为单值/区间，名称为多关键词子串任一命中（锁定名/官方标题/原始标题任一）。
        """
        try:
            async with await TmdbFullDB.get_session() as session:
                # 1. 字典预查 (找出匹配搜索词的 ID)
                matching_ids = {"genres": [], "companies": [], "keywords": []}
                if search:
                    g_res = await session.execute(select(RefGenre.id).where(or_(col(RefGenre.name_zh).contains(search), col(RefGenre.name_en).contains(search))))
                    matching_ids["genres"] = g_res.scalars().all()
                    
                    c_res = await session.execute(select(RefCompany.id).where(col(RefCompany.name).contains(search)))
                    matching_ids["companies"] = c_res.scalars().all()
                    
                    k_res = await session.execute(select(RefKeyword.id).where(col(RefKeyword.name_en).contains(search)))
                    matching_ids["keywords"] = k_res.scalars().all()

                # 2. 构建主表查询
                stmt = select(TmdbDeepMeta)
                if search:
                    term = f"%{search}%"
                    conditions = [
                        TmdbDeepMeta.title.ilike(term),
                        TmdbDeepMeta.original_title.ilike(term),
                        TmdbDeepMeta.custom_title.ilike(term),
                        TmdbDeepMeta.tmdb_id.ilike(term),
                        TmdbDeepMeta.original_language.ilike(term)
                    ]
                    
                    for gid in matching_ids["genres"]: conditions.append(TmdbDeepMeta.genre_ids.contains([int(gid)]))
                    for cid in matching_ids["companies"]: conditions.append(TmdbDeepMeta.company_ids.contains([int(cid)]))
                    for kid in matching_ids["keywords"]: conditions.append(TmdbDeepMeta.keyword_ids.contains([int(kid)]))
                    stmt = stmt.where(or_(*conditions))

                # 2.1 结构化筛选（与搜索之间为 AND；流派/关键词内部为「任一命中」）
                if media_type in ("movie", "tv"):
                    stmt = stmt.where(TmdbDeepMeta.media_type == media_type)

                gid_list = TmdbFullBrowser._parse_id_list(genre_ids)
                if gid_list:
                    # 数组有交集即命中（genre_ids && ARRAY[...]），可走 GIN 索引
                    stmt = stmt.where(TmdbDeepMeta.genre_ids.op("&&")(pg_array(gid_list)))

                kid_list = TmdbFullBrowser._parse_id_list(keyword_ids)
                if kid_list:
                    stmt = stmt.where(TmdbDeepMeta.keyword_ids.op("&&")(pg_array(kid_list)))

                cid_list = TmdbFullBrowser._parse_id_list(company_ids)
                if cid_list:
                    stmt = stmt.where(TmdbDeepMeta.company_ids.op("&&")(pg_array(cid_list)))

                # 国家：代码数组交集，或 full_data 里 production_countries[].name 命中（兼容中文国家名）
                if origin_country:
                    c_vals = [x.strip() for x in str(origin_country).split(",") if x.strip()]
                    if c_vals:
                        # 两侧统一转 text[]，避免列在个别库为 varchar[] / text[] 时 && 类型不匹配
                        c_arr = cast(pg_array(c_vals), PG_ARRAY(Text))
                        country_conds = [cast(TmdbDeepMeta.origin_country, PG_ARRAY(Text)).op("&&")(c_arr)]
                        for v in c_vals:
                            country_conds.append(
                                cast(TmdbDeepMeta.full_data["production_countries"], Text).ilike(f'%"{v}"%')
                            )
                        stmt = stmt.where(or_(*country_conds))

                # 语言：精确多值（任一命中）
                if original_language:
                    l_vals = [x.strip() for x in str(original_language).split(",") if x.strip()]
                    if l_vals:
                        stmt = stmt.where(TmdbDeepMeta.original_language.in_(l_vals))

                # 名称：多关键词逗号分隔，任一子串命中（字符大小写不敏感）；
                # 候选标题：锁定名(custom_title) → 官方标题(title) → 原始标题(original_title)
                if title:
                    kws = [k.strip() for k in str(title).replace("，", ",").split(",") if k.strip()]
                    if kws:
                        title_cols = [TmdbDeepMeta.custom_title, TmdbDeepMeta.title, TmdbDeepMeta.original_title]
                        stmt = stmt.where(or_(*[c.ilike(f"%{k}%") for k in kws for c in title_cols]))

                if year_from is not None:
                    stmt = stmt.where(col(TmdbDeepMeta.first_air_date) >= str(year_from))
                if year_to is not None:
                    stmt = stmt.where(col(TmdbDeepMeta.first_air_date) <= f"{year_to}-12-31")

                # 标题语言：只判断锁定名称（custom_title，入库即锁定），不看 title / original_language
                # zh     = 锁定名含汉字且不含假名
                # non_zh = 不满足「含汉字且不含假名」
                # ja     = 锁定名含日文假名（平假名/片假名）
                if title_lang in ("zh", "non_zh", "ja"):
                    locked = func.coalesce(TmdbDeepMeta.custom_title, "")
                    han = locked.regexp_match("[\u3400-\u4dbf\u4e00-\u9fff]")
                    kana = locked.regexp_match("[\u3040-\u30ff\uff66-\uff9d]")
                    if title_lang == "ja":
                        lang_cond = kana
                    elif title_lang == "zh":
                        lang_cond = and_(han, not_(kana))
                    else:  # non_zh
                        lang_cond = not_(and_(han, not_(kana)))
                    stmt = stmt.where(lang_cond)

                # 3. 计算总数
                count_stmt = select(func.count()).select_from(stmt.subquery())
                total = (await session.execute(count_stmt)).scalar() or 0

                # 4. 分页获取记录
                stmt = stmt.order_by(TmdbDeepMeta.updated_at.desc()).offset((page - 1) * page_size).limit(page_size)
                records = (await session.execute(stmt)).scalars().all()

                # 5. 批量解析名称
                resolved_items = await TmdbFullBrowser._resolve_names(session, records)

                return {"total": total, "items": resolved_items}
        except Exception as e:
            logger.error(f"数据库浏览查询失败: {e}")
            return {"total": 0, "items": []}

    @staticmethod
    async def export_dictionary() -> Dict[str, List[str]]:
        """导出全量 ID 字典 (简化版)"""
        async with await TmdbFullDB.get_session() as session:
            # 1. 导出流派
            g_res = await session.execute(select(RefGenre).order_by(RefGenre.id))
            genres = [f"{x.id}:{x.name_zh or x.name_en}" for x in g_res.scalars().all()]
            
            # 2. 导出公司
            c_res = await session.execute(select(RefCompany).order_by(RefCompany.name))
            companies = [f"{x.id}:{x.name}" for x in c_res.scalars().all()]
            
            # 3. 导出关键词
            k_res = await session.execute(select(RefKeyword).order_by(RefKeyword.name_en))
            keywords = [f"{x.id}:{x.name_en}" for x in k_res.scalars().all()]

            # 4. 导出已有语言
            lang_res = await session.execute(select(TmdbDeepMeta.original_language).distinct())
            languages = sorted([x for x in lang_res.scalars().all() if x])

            # 5. 导出已有国家
            country_res = await session.execute(select(TmdbDeepMeta.origin_country))
            countries_all = set()
            for c_list in country_res.scalars().all():
                if c_list: countries_all.update(c_list)
            countries = sorted(list(countries_all))

            return {
                "genres": genres,
                "companies": companies,
                "keywords": keywords,
                "languages_in_db": languages,
                "countries_in_db": countries,
                "exported_at": str(datetime.now())
            }

    @staticmethod
    async def _resolve_names(session, records: List[TmdbDeepMeta]) -> List[Dict]:
        """内部方法：将记录中的 ID 集合转换为名称列表"""
        all_g = set(); all_c = set(); all_k = set()
        for r in records:
            if r.genre_ids: all_g.update(str(i) for i in r.genre_ids)
            if r.company_ids: all_c.update(str(i) for i in r.company_ids)
            if r.keyword_ids: all_k.update(str(i) for i in r.keyword_ids)

        g_map = {}; c_map = {}; k_map = {}
        if all_g:
            res = await session.execute(select(RefGenre).where(col(RefGenre.id).in_([int(i) for i in all_g if i.isdigit()])))
            for x in res.scalars().all(): g_map[str(x.id)] = x.name_zh or x.name_en
        if all_c:
            res = await session.execute(select(RefCompany).where(col(RefCompany.id).in_([int(i) for i in all_c if i.isdigit()])))
            for x in res.scalars().all(): c_map[str(x.id)] = x.name
        if all_k:
            res = await session.execute(select(RefKeyword).where(col(RefKeyword.id).in_([int(i) for i in all_k if i.isdigit()])))
            for x in res.scalars().all(): k_map[str(x.id)] = x.name_en

        results = []
        for r in records:
            # 统一使用 model_dump 以匹配后端标准数据流
            item = r.model_dump()
            item["id"] = r.tmdb_id
            # 解析 ID 到名称
            item["genres"] = [g_map.get(str(i), str(i)) for i in (r.genre_ids or [])]
            item["companies"] = [c_map.get(str(i), str(i)) for i in (r.company_ids or [])]
            item["keywords"] = [k_map.get(str(i), str(i)) for i in (r.keyword_ids or [])]
            
            # 合并锁定标题逻辑
            if r.custom_title:
                item["title"] = r.custom_title
                item["manual"] = True
            
            results.append(item)
        return results
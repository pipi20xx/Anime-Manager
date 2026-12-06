from typing import Dict, Any, List, Optional
import logging
from datetime import datetime, timedelta
from sqlmodel import select, col, or_
from sqlalchemy import func, not_, and_, cast, Text
from sqlalchemy.dialects.postgresql import array as pg_array, ARRAY as PG_ARRAY
from .models import TmdbDeepMeta, RefGenre, RefCompany, RefKeyword
from .database import TmdbFullDB

logger = logging.getLogger("TmdbFullBrowser")

# 汉字 / 日文假名字母（假名排除 ・(U+30FB)、ー(U+30FC)、゠(U+30A0) 等符号，避免中文误判）
HAN_PATTERN = r"[\u3400-\u4dbf\u4e00-\u9fff]"
KANA_PATTERN = r"[\u3041-\u3096\u30a1-\u30fa\u30fd-\u30ff\uff66-\uff9d]"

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
    async def _build_conditions(
        session,
        *,
        search: str = None,
        media_type: str = None,
        tmdb_id: str = None,
        genre_ids=None,
        company_ids=None,
        keyword_ids=None,
        origin_country=None,
        original_language=None,
        title=None,
        year_from: int = None,
        year_to: int = None,
        title_lang: str = None,
        older_than_days: int = None,
        airing_filter: str = None,
    ) -> list:
        """构建「浏览」与「全量刷新」共用的 WHERE 条件列表，保证两处筛选口径完全一致。"""
        conds = []

        # 搜索：全字段模糊 + 反查流派/公司/关键词名
        if search:
            g_res = await session.execute(select(RefGenre.id).where(or_(col(RefGenre.name_zh).contains(search), col(RefGenre.name_en).contains(search))))
            genre_hits = g_res.scalars().all()
            c_res = await session.execute(select(RefCompany.id).where(col(RefCompany.name).contains(search)))
            company_hits = c_res.scalars().all()
            k_res = await session.execute(select(RefKeyword.id).where(col(RefKeyword.name_en).contains(search)))
            keyword_hits = k_res.scalars().all()

            term = f"%{search}%"
            search_conds = [
                TmdbDeepMeta.title.ilike(term),
                TmdbDeepMeta.original_title.ilike(term),
                TmdbDeepMeta.custom_title.ilike(term),
                TmdbDeepMeta.tmdb_id.ilike(term),
                TmdbDeepMeta.original_language.ilike(term),
            ]
            for gid in genre_hits: search_conds.append(TmdbDeepMeta.genre_ids.contains([int(gid)]))
            for cid in company_hits: search_conds.append(TmdbDeepMeta.company_ids.contains([int(cid)]))
            for kid in keyword_hits: search_conds.append(TmdbDeepMeta.keyword_ids.contains([int(kid)]))
            conds.append(or_(*search_conds))

        if tmdb_id:
            conds.append(TmdbDeepMeta.tmdb_id == str(tmdb_id))

        if media_type in ("movie", "tv"):
            conds.append(TmdbDeepMeta.media_type == media_type)

        gid_list = TmdbFullBrowser._parse_id_list(genre_ids)
        if gid_list:
            conds.append(TmdbDeepMeta.genre_ids.op("&&")(pg_array(gid_list)))

        kid_list = TmdbFullBrowser._parse_id_list(keyword_ids)
        if kid_list:
            conds.append(TmdbDeepMeta.keyword_ids.op("&&")(pg_array(kid_list)))

        cid_list = TmdbFullBrowser._parse_id_list(company_ids)
        if cid_list:
            conds.append(TmdbDeepMeta.company_ids.op("&&")(pg_array(cid_list)))

        # 国家：代码数组交集，或 full_data 里 production_countries[].name 命中（兼容中文国家名）
        if origin_country:
            c_vals = [x.strip() for x in str(origin_country).split(",") if x.strip()]
            if c_vals:
                c_arr = cast(pg_array(c_vals), PG_ARRAY(Text))
                country_conds = [cast(TmdbDeepMeta.origin_country, PG_ARRAY(Text)).op("&&")(c_arr)]
                for v in c_vals:
                    country_conds.append(cast(TmdbDeepMeta.full_data["production_countries"], Text).ilike(f'%"{v}"%'))
                conds.append(or_(*country_conds))

        if original_language:
            l_vals = [x.strip() for x in str(original_language).split(",") if x.strip()]
            if l_vals:
                conds.append(TmdbDeepMeta.original_language.in_(l_vals))

        # 名称：候选标题 锁定名 → 官方标题 → 原始标题，任一子串命中
        if title:
            kws = [k.strip() for k in str(title).replace("，", ",").split(",") if k.strip()]
            if kws:
                title_cols = [TmdbDeepMeta.custom_title, TmdbDeepMeta.title, TmdbDeepMeta.original_title]
                conds.append(or_(*[c.ilike(f"%{k}%") for k in kws for c in title_cols]))

        if year_from is not None:
            conds.append(col(TmdbDeepMeta.first_air_date) >= str(year_from))
        if year_to is not None:
            conds.append(col(TmdbDeepMeta.first_air_date) <= f"{year_to}-12-31")

        # 标题语言：只判断锁定名称（custom_title）
        if title_lang in ("zh", "non_zh", "ja"):
            locked = func.coalesce(TmdbDeepMeta.custom_title, "")
            han = locked.regexp_match(HAN_PATTERN)
            kana = locked.regexp_match(KANA_PATTERN)
            if title_lang == "ja":
                lang_cond = kana
            elif title_lang == "zh":
                lang_cond = and_(han, not_(kana))
            else:  # non_zh
                lang_cond = not_(and_(han, not_(kana)))
            conds.append(lang_cond)

        # 以下为「全量刷新」额外维度（浏览页面不传）
        if older_than_days:
            conds.append(TmdbDeepMeta.updated_at < (datetime.now() - timedelta(days=int(older_than_days))))
        if airing_filter:
            conds.append(TmdbDeepMeta.media_type == "tv")
            nea_text = TmdbDeepMeta.full_data["next_episode_to_air"].astext
            conds.append(nea_text.is_(None) if airing_filter == "ended" else nea_text.isnot(None))

        return conds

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
                # 1. 构建共用筛选条件（与「全量刷新」同口径）
                conds = await TmdbFullBrowser._build_conditions(
                    session,
                    search=search, media_type=media_type, genre_ids=genre_ids,
                    company_ids=company_ids, keyword_ids=keyword_ids,
                    origin_country=origin_country, original_language=original_language,
                    title=title, year_from=year_from, year_to=year_to, title_lang=title_lang,
                )
                stmt = select(TmdbDeepMeta)
                if conds:
                    stmt = stmt.where(*conds)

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
    async def select_targets(**filters) -> list:
        """按筛选条件返回待刷新目标 [(tmdb_id, media_type, title), ...]。
        与 browse 共用 _build_conditions，保证「全量刷新」作用于当前筛选结果。"""
        async with await TmdbFullDB.get_session() as session:
            conds = await TmdbFullBrowser._build_conditions(session, **filters)
            stmt = select(TmdbDeepMeta.tmdb_id, TmdbDeepMeta.media_type, TmdbDeepMeta.title)
            if conds:
                stmt = stmt.where(*conds)
            return (await session.execute(stmt)).all()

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
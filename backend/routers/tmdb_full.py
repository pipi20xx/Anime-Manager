from fastapi import APIRouter, HTTPException, Query, BackgroundTasks, Body
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta
from tmdbmatefull.manager import TmdbMateFullManager
from tmdbmatefull.database import TmdbFullDB
from tmdbmatefull.models import TmdbDeepMeta, RefGenre, RefCompany, RefKeyword
from sqlmodel import or_, col, select
from logger import log_audit

router = APIRouter(prefix="/tmdb_full", tags=["数据中心"])

async def task_refresh_all_metadata(
    older_than_days: Optional[int] = None,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    media_type: Optional[str] = None,
    tmdb_id: Optional[str] = None,
    search: Optional[str] = None,
    genre_ids: Optional[str] = None,
    company_ids: Optional[str] = None,
    keyword_ids: Optional[str] = None,
    origin_country: Optional[str] = None,
    original_language: Optional[str] = None,
    title: Optional[str] = None,
    title_lang: Optional[str] = None,
    airing_filter: Optional[str] = None
):
    """
    后台执行全量刷新逻辑（筛选口径与「元数据浏览」完全一致，
    因此可以直接把当前页面的筛选条件原样带进来，刷新「当前筛选结果」）。

    Args:
        older_than_days: 只更新 N 天前更新的记录
        year_from / year_to: 首播年份区间
        media_type: movie / tv
        tmdb_id: 只更新指定 TMDB ID（单条刷新）
        search: 与浏览页一致的全文搜索
        genre_ids / company_ids / keyword_ids / origin_country / original_language / title: 档案条件
        title_lang: 标题语言(只判断锁定名) zh / non_zh / ja
        airing_filter: 连载状态筛选 (airing / ended)
    """
    filters = []
    if tmdb_id:
        filters.append(f"TMDB ID {tmdb_id}")
    if search:
        filters.append(f"搜索 {search}")
    if older_than_days:
        filters.append(f"更新时间早于 {older_than_days} 天")
    if year_from:
        filters.append(f"首播年份 >= {year_from}")
    if year_to:
        filters.append(f"首播年份 <= {year_to}")
    if media_type:
        filters.append(f"类型 {media_type}")
    if genre_ids:
        filters.append(f"流派 {genre_ids}")
    if company_ids:
        filters.append(f"公司 {company_ids}")
    if keyword_ids:
        filters.append(f"关键词 {keyword_ids}")
    if origin_country:
        filters.append(f"国家 {origin_country}")
    if original_language:
        filters.append(f"语言 {original_language}")
    if title:
        filters.append(f"名称 {title}")
    if title_lang:
        filters.append(f"标题语言 {title_lang}")
    if airing_filter:
        filters.append("仅连载中" if airing_filter == "airing" else "仅已完结")

    filter_desc = " | ".join(filters) if filters else "全部"
    log_audit("离线库", "全量刷新", f"开始执行全量元数据同步任务 [{filter_desc}]...")

    items = await TmdbMateFullManager.select_refresh_targets(
        search=search, media_type=media_type, tmdb_id=tmdb_id,
        genre_ids=genre_ids, company_ids=company_ids, keyword_ids=keyword_ids,
        origin_country=origin_country, original_language=original_language,
        title=title, year_from=year_from, year_to=year_to, title_lang=title_lang,
        older_than_days=older_than_days, airing_filter=airing_filter,
    )

    total = len(items)
    log_audit("离线库", "筛选完成", f"共筛选出 {total} 条待更新记录")

    count = 0
    for idx, (tid, mtype, title_) in enumerate(items, 1):
        try:
            await TmdbMateFullManager.fetch_and_ingest(tid, mtype, force=True)
            count += 1
            if idx % 10 == 0:
                log_audit("离线库", "刷新进度", f"[{idx}/{total}] 已处理 {count} 条")
        except Exception as e:
            print(f"[离线刷新] ID {tid} ({title_}) 失败: {e}")

    log_audit("离线库", "刷新完成", f"已成功强制更新 {count}/{total} 条元数据")

@router.get("/rules/export", summary="导出二级分类规则")
async def export_secondary_rules():
    """导出当前所有二级分类规则"""
    return await TmdbMateFullManager.load_secondary_rules()

@router.post("/rules/import", summary="导入二级分类规则")
async def import_secondary_rules(rules: List[Dict[str, Any]], mode: str = Query("append", enum=["append", "replace"])):
    """
    导入二级分类规则
    - mode=append: 追加模式（默认）
    - mode=replace: 覆盖模式（先清空现有规则）
    """
    count = await TmdbMateFullManager.import_secondary_rules(rules, mode)
    return {"status": "success", "count": count}

@router.get("/rules", summary="获取二级分类规则")
async def get_secondary_rules():
    """
    获取系统中定义的二级分拣逻辑规则（从数据库加载）。
    """
    return await TmdbMateFullManager.load_secondary_rules()

@router.post("/rules", summary="保存二级分类规则列表")
async def save_secondary_rules(rules: List[Dict[str, Any]]):
    """
    批量更新所有规则（支持排序更新）。
    """
    for r in rules:
        # 保存每一条规则（如果是新增，Manager 会自动生成 ID）
        await TmdbMateFullManager.save_secondary_rule(r)
    
    # 重新加载一遍数据库里的规则（它们现在已经有了正确的 ID）
    latest_rules = await TmdbMateFullManager.load_secondary_rules()
    
    # 获取最新的 ID 列表（保持前端传来的顺序）
    # 我们根据名称来匹配前端传来的顺序，或者直接按前端传来的顺序重新计算优先级
    ordered_rule_ids = []
    # 建立一个查找映射 (name -> id)
    db_mapping = {r["name"]: r["id"] for r in latest_rules}
    
    for r in rules:
        rid = r.get("id") or db_mapping.get(r["name"])
        if rid:
            ordered_rule_ids.append(rid)
    
    # 执行物理重排
    if ordered_rule_ids:
        await TmdbMateFullManager.reorder_rules(ordered_rule_ids)
        
    return {"status": "success"}

@router.post("/rules/reorder", summary="保存二级分类规则排序")
async def reorder_secondary_rules(payload: Dict[str, Any] = Body(...)):
    """仅按前端拖拽后的顺序更新 priority，轻量，不重载全部规则。"""
    ids = [int(i) for i in (payload.get("ids") or [])]
    if ids:
        await TmdbMateFullManager.reorder_rules(ids)
    return {"status": "success"}

@router.delete("/rules/{rule_id}", summary="删除规则")
async def delete_secondary_rule(rule_id: int):
    success = await TmdbMateFullManager.delete_secondary_rule(rule_id)
    if success: return {"status": "success"}
    raise HTTPException(404, "规则未找到")

@router.post("/refresh_all", summary="全量强制刷新离线库")
async def refresh_all_metadata(
    background_tasks: BackgroundTasks,
    older_than_days: Optional[int] = Body(None, description="只更新 N 天前更新的记录"),
    year_from: Optional[int] = Body(None, description="只更新首播年份 >= 该年份的记录"),
    year_to: Optional[int] = Body(None, description="只更新首播年份 <= 该年份的记录"),
    media_type: Optional[str] = Body(None, description="只更新指定类型 (movie/tv)"),
    tmdb_id: Optional[str] = Body(None, description="只更新指定的 TMDB ID（单个刷新）"),
    search: Optional[str] = Body(None, description="与浏览页一致的全文搜索"),
    genre_ids: Optional[str] = Body(None, description="流派 ID，逗号分隔，交集命中"),
    company_ids: Optional[str] = Body(None, description="公司 ID，逗号分隔，交集命中"),
    keyword_ids: Optional[str] = Body(None, description="关键词 ID，逗号分隔，交集命中"),
    origin_country: Optional[str] = Body(None, description="国家代码/名称，逗号分隔，交集命中"),
    original_language: Optional[str] = Body(None, description="原始语言代码，逗号分隔，任一命中"),
    title: Optional[str] = Body(None, description="名称关键词，逗号分隔，任一子串命中"),
    title_lang: Optional[str] = Body(None, description="标题语言(只判断锁定名): zh / non_zh / ja"),
    airing_filter: Optional[str] = Body(None, description="连载状态筛选: airing=仅连载中 / ended=仅已完结")
):
    """
    触发后台异步任务，对库中条目强制与 TMDB 云端同步。

    筛选口径与 GET /list（元数据浏览）完全一致，因此可把当前页面的筛选条件原样传入，
    直接刷新「当前筛选结果」。不传任何参数则刷新全部。
    """
    background_tasks.add_task(
        task_refresh_all_metadata,
        older_than_days=older_than_days,
        year_from=year_from,
        year_to=year_to,
        media_type=media_type,
        tmdb_id=tmdb_id,
        search=search,
        genre_ids=genre_ids,
        company_ids=company_ids,
        keyword_ids=keyword_ids,
        origin_country=origin_country,
        original_language=original_language,
        title=title,
        title_lang=title_lang,
        airing_filter=airing_filter
    )

    filters = []
    if tmdb_id: filters.append(f"TMDB ID {tmdb_id}")
    if search: filters.append(f"搜索 {search}")
    if older_than_days: filters.append(f"更新时间早于 {older_than_days} 天")
    if year_from: filters.append(f"首播年份 >= {year_from}")
    if year_to: filters.append(f"首播年份 <= {year_to}")
    if media_type: filters.append(f"类型 {media_type}")
    if genre_ids: filters.append(f"流派 {genre_ids}")
    if company_ids: filters.append(f"公司 {company_ids}")
    if keyword_ids: filters.append(f"关键词 {keyword_ids}")
    if origin_country: filters.append(f"国家 {origin_country}")
    if original_language: filters.append(f"语言 {original_language}")
    if title: filters.append(f"名称 {title}")
    if title_lang: filters.append(f"标题语言 {title_lang}")
    if airing_filter: filters.append("仅连载中" if airing_filter == "airing" else "仅已完结")

    filter_desc = " | ".join(filters) if filters else "全部"
    return {"status": "success", "message": f"全量刷新任务已在后台启动 [{filter_desc}]，请关注系统日志"}

@router.get("/list", summary="浏览离线库元数据")
async def list_full_meta(
    page: int = Query(1),
    page_size: int = Query(20),
    search: str = Query(None),
    media_type: Optional[str] = Query(None, description="媒体类型: movie / tv"),
    genre_ids: Optional[str] = Query(None, description="流派 ID，逗号分隔，交集命中"),
    company_ids: Optional[str] = Query(None, description="公司 ID，逗号分隔，交集命中"),
    keyword_ids: Optional[str] = Query(None, description="关键词 ID，逗号分隔，交集命中"),
    origin_country: Optional[str] = Query(None, description="国家代码/名称，逗号分隔，交集命中"),
    original_language: Optional[str] = Query(None, description="原始语言代码，逗号分隔，任一命中"),
    title: Optional[str] = Query(None, description="名称关键词，逗号分隔，任一子串命中"),
    year_from: Optional[int] = Query(None, description="首播年份起（含）"),
    year_to: Optional[int] = Query(None, description="首播年份止（含）"),
    title_lang: Optional[str] = Query(None, description="标题语言(只判断锁定名): zh=仅中文 / non_zh=仅非中文 / ja=仅日语"),
):
    """
    分页并支持搜索 + 档案条件（流派/公司/关键词/国家/语言/名称/年份）+ 媒体类型/标题语言 筛选地查看本地 FullDB。
    """
    return await TmdbMateFullManager.browse_deep_meta(
        page, page_size, search,
        media_type=media_type,
        genre_ids=genre_ids,
        company_ids=company_ids,
        keyword_ids=keyword_ids,
        origin_country=origin_country,
        original_language=original_language,
        title=title,
        year_from=year_from,
        year_to=year_to,
        title_lang=title_lang,
    )

@router.get("/export_dict", summary="导出映射字典")
async def export_reference_dictionary():
    """
    导出所有流派、公司、关键字的 ID 映射表，用于规则编写参考。
    """
    return await TmdbMateFullManager.browse_deep_meta_export()

@router.get("/search_ref", summary="离线字典快速搜索")
async def search_reference(q: str = Query(..., min_length=1), type: str = Query("all")):
    """
    在本地 FullDB 的参考表中搜索名称，获取其对应的 ID（支持流派、制作公司、关键字）。
    """
    results = []

    async with await TmdbFullDB.get_session() as session:

        # 1. 搜流派

        if type in ["all", "genre"]:

            stmt = select(RefGenre).where(or_(

                col(RefGenre.name_zh).contains(q),

                col(RefGenre.name_en).contains(q)

            ))

            res = await session.execute(stmt)

            for item in res.scalars().all():

                results.append({"id": str(item.id), "name": item.name_zh or item.name_en, "type": "流派"})



        # 2. 搜公司

        if type in ["all", "company"]:

            stmt = select(RefCompany).where(col(RefCompany.name).contains(q))

            res = await session.execute(stmt)

            for item in res.scalars().all():

                results.append({"id": str(item.id), "name": item.name, "type": "公司"})



        # 3. 搜关键词

        if type in ["all", "keyword"]:

            stmt = select(RefKeyword).where(col(RefKeyword.name_en).contains(q))

            res = await session.execute(stmt)

            for item in res.scalars().all():

                results.append({"id": str(item.id), "name": item.name_en, "type": "关键词"})



    return results

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import List, Optional, Any
from sqlmodel import select
from recognition.data_provider.bangumi.client import BangumiProvider
from config_manager import ConfigManager
from logger import log_audit
from database import db
from models import BgmUserMark

router = APIRouter(prefix="/api/bangumi", tags=["Bangumi 二次元数据"])

@router.get("/calendar", summary="获取每日放送表")
async def get_calendar():
    """
    获取 Bangumi (番组计划) 的每日新番放送表，支持本地缓存。
    """
    return await BangumiProvider.get_calendar()

@router.get("/calendar_local", summary="获取本地日历（基于 bangumi_data_item 表）")
async def get_calendar_local():
    """
    基于 bangumi_data_item 表生成本地日历，不调用 BGM /calendar API。
    按今天起未来7天分组，海报和评分按需从 subject 详情获取。
    """
    return await BangumiProvider.get_calendar_from_local()

@router.get("/seasonal", summary="获取季度番剧列表（基于 bangumi_data_item 表）")
async def get_seasonal(year: int, season: str):
    """
    基于本地 bangumi_data_item 表按季度返回番剧列表。
    - year: 年份，如 2026
    - season: 季度 WINTER / SPRING / SUMMER / FALL
    - 筛选依据：begin 字段年月落在该季度月份范围
    - 海报/评分/集数/标签按需从 subject 详情获取（带 7 天缓存）
    - 结果按播出星期升序、再按播出时间排序
    """
    return await BangumiProvider.get_seasonal_anime(year=year, season=season)

@router.get("/calendar/full", summary="获取增强版追剧日历")
async def get_calendar_full():
    """
    获取带订阅状态的每日放送表。
    """
    from database import db
    from models import Subscription, SubscriptionEpisodeState
    from sqlmodel import select
    from sqlalchemy import func

    # 1. 获取原始日历数据
    calendar_data = await BangumiProvider.get_calendar()
    if not calendar_data or "data" not in calendar_data:
        return calendar_data

    async with db.session_scope():
        # 2. 获取所有已订阅的番剧 (按 bangumi_id 索引)
        sub_stmt = select(Subscription).where(Subscription.bangumi_id != None)
        subscriptions = await db.all(Subscription, sub_stmt)
        sub_map = {str(s.bangumi_id): s for s in subscriptions}

        # 3. 获取下载进度
        # 我们按 tmdb_id 聚合已下载的剧集数量
        ep_stmt = select(SubscriptionEpisodeState.tmdb_id, func.count(SubscriptionEpisodeState.id).label("count")).group_by(SubscriptionEpisodeState.tmdb_id)
        ep_results = await db.execute(ep_stmt)
        ep_count_map = {row[0]: row[1] for row in ep_results.all()}

        # 4. 组装增强数据
        for day in calendar_data["data"]:
            for item in day["items"]:
                bgm_id = str(item["id"])
                if bgm_id in sub_map:
                    sub = sub_map[bgm_id]
                    item["is_subscribed"] = True
                    item["subscription_id"] = sub.id
                    item["tmdb_id"] = sub.tmdb_id
                    item["local_episodes"] = ep_count_map.get(sub.tmdb_id, 0)
                    item["total_episodes"] = sub.end_episode
                else:
                    item["is_subscribed"] = False
                    item["local_episodes"] = 0

    return calendar_data

@router.get("/subject/{subject_id}", summary="获取条目详情")
async def get_subject(subject_id: int):
    """
    获取 Bangumi 指定条目（动画、电影）的详细元数据。
    """
    result = await BangumiProvider.get_subject_details(subject_id, include_cast=True)
    if not result:
        raise HTTPException(status_code=404, detail="Bangumi 条目未找到")
    return result

@router.get("/subject/{subject_id}/episodes", summary="获取条目章节列表")
async def get_subject_episodes(subject_id: int, type: int = 0):
    """
    获取 Bangumi 指定条目的章节列表。
    :param type: 0=正片, 1=特别篇, 2=OP, 3=ED, 4=预告, 6=其它
    """
    result = await BangumiProvider.get_episodes(subject_id, episode_type=type)
    if not result:
        raise HTTPException(status_code=404, detail="未获取到章节列表")
    return result

@router.get("/match_tmdb/{subject_id}", summary="Bangumi 匹配 TMDB")
async def match_tmdb(subject_id: int):
    """
    根据 Bangumi ID 自动寻找对应的 TMDB 条目，并计算季号和集数。
    用于前端“订阅此番”时的自动填充。
    """
    import logging
    logger = logging.getLogger("BGM-Link")

    logger.info(f"🔍 开始匹配 TMDB: Bangumi ID={subject_id}")

    # 1. 获取 BGM 详情
    bgm_item = await BangumiProvider.get_subject_details(subject_id)
    if not bgm_item:
        logger.warning(f"❌ 匹配失败 Bangumi ID={subject_id}: 未获取到 Bangumi 条目")
        raise HTTPException(status_code=404, detail="Bangumi 条目未找到")
    
    config = ConfigManager.get_config()
    tmdb_key = config.get("tmdb_api_key")
    
    logger.info(f"正在为《{bgm_item.get('title')}》寻找 TMDB 关联...")

    tmdb_item = None
    if tmdb_key:
        # 2. 调用已有的映射逻辑
        # 将级别设为 info，确保实时日志控制台能看到匹配细节
        class RemoteLogger:
            def log(self, msg):
                logger.info(msg)

        tmdb_item = await BangumiProvider.map_to_tmdb(bgm_item, tmdb_key, logs=RemoteLogger())
    else:
        logger.warning("TMDB API Key 未配置，无法进行匹配")
    
    # 3. 提取季号 (使用指定的 utils.py)
    from recognition_engine.bgm_matcher.utils import extract_season_from_name
    bgm_title = bgm_item.get('title') or bgm_item.get('original_title')
    season = extract_season_from_name(bgm_title)
    
    # 4. 集数使用 BGM 的
    total_episodes = bgm_item.get('total_episodes') or 0
    
    # 5. 海报回退逻辑：如果匹配不到 TMDB 或 TMDB 没海报，用 BGM 的
    final_poster = bgm_item.get('poster_path')
    if tmdb_item and tmdb_item.get('poster_path'):
        final_poster = tmdb_item.get('poster_path')

    if not tmdb_item:
        return {
            "success": False, 
            "message": "未能自动建立 TMDB 映射",
            "bgm_info": {
                "title": bgm_title,
                "subject_id": subject_id,
                "poster_path": bgm_item.get('poster_path'),
                "total_episodes": total_episodes
            }
        }

    return {
        "success": True,
        "tmdb_id": str(tmdb_item['id']),
        "media_type": tmdb_item['type'],
        "title": tmdb_item['title'],
        "year": tmdb_item.get('year'),
        "season": season,
        "total_episodes": total_episodes,
        "poster_path": final_poster,
        "bgm_info": {
            "title": bgm_title,
            "subject_id": subject_id
        }
    }

def _bgm_info_from_detail(bgm_item: dict, subject_id: int) -> dict:
    """从 Bangumi 条目详情构造 bgm 身份订阅所需信息。"""
    release_date = bgm_item.get("release_date") or bgm_item.get("date") or ""
    return {
        "title": bgm_item.get("title") or bgm_item.get("original_title") or "",
        "subject_id": subject_id,
        "poster_path": bgm_item.get("poster_path"),
        "total_episodes": bgm_item.get("total_episodes") or 0,
        "year": (str(release_date)[:4] or None) if release_date else None,
    }


@router.post("/one_click_subscribe/{subject_id}", summary="一键快速订阅")
async def one_click_subscribe(subject_id: int, template_id: Optional[int] = None, mode: str = "auto"):
    # ... (前置逻辑)
    # 3. 准备订阅模型
    # 获取默认客户端 (如果模板没指定)
    from rss_core.subscription_manager import SubscriptionManager
    from clients.manager import ClientManager
    from models import Subscription, SubscriptionTemplate
    from notification import notification_manager
    from database import db
    from sqlmodel import select

    # 1. 执行匹配逻辑
    import logging
    logger = logging.getLogger("BGM-Link")
    
    logger.info(f"📌 开始订阅 Bangumi ID={subject_id} (模式={mode})" + (f" (模板ID: {template_id})" if template_id else " (默认模板)"))
    
    mode = (mode or "auto").lower()
    if mode not in ("auto", "tmdb", "bgm"):
        mode = "auto"

    # 去重：同一 Bangumi 条目已存在订阅时直接跳过，避免「一键订阅 / 批量订阅」重复创建。
    # 仅按 Bangumi ID 判重（其他入口的重复不受影响）。
    async with db.session_scope():
        _existing_bgm = await db.first(
            Subscription, select(Subscription).where(Subscription.bangumi_id == str(subject_id))
        )
    if _existing_bgm:
        logger.info(f"⏭️ 已存在订阅，跳过 Bangumi ID={subject_id}: 《{_existing_bgm.title}》")
        return {
            "success": True,
            "skipped": True,
            "already_exists": True,
            "message": f"《{_existing_bgm.title}》已存在订阅，已跳过",
            "subscription_id": _existing_bgm.id,
        }

    if mode == "bgm":
        bgm_item = await BangumiProvider.get_subject_details(subject_id)
        if not bgm_item:
            logger.warning(f"❌ 订阅失败 Bangumi ID={subject_id}: Bangumi 条目未找到")
            raise HTTPException(status_code=404, detail="Bangumi 条目未找到")
        match_res = {"success": False, "bgm_info": _bgm_info_from_detail(bgm_item, subject_id)}
    else:
        match_res = await match_tmdb(subject_id)

    is_bgm_only = not match_res.get("success")
    if is_bgm_only and mode == "tmdb":
        logger.warning(f"❌ 订阅失败 Bangumi ID={subject_id}: 未匹配到 TMDB（模式=仅 TMDB）")
        return {"success": False, "message": "未匹配到 TMDB 条目，无法按 TMDB 订阅（可换用 BGMID 订阅）"}

    # 2. 获取配置模板
    target_tmpl = None
    async with db.session_scope():
        if template_id:
            target_tmpl = await db.get(SubscriptionTemplate, template_id)
        else:
            stmt = select(SubscriptionTemplate).where(SubscriptionTemplate.is_default == True)
            target_tmpl = await db.first(SubscriptionTemplate, stmt)

    default_client = ClientManager.get_client()
    default_client_id = default_client.config.get('id') if default_client else None

    # 模板/默认值字段，TMDB 与 BGM 两条路径共用
    tmpl_fields = dict(
        target_client_id=target_tmpl.target_client_id if target_tmpl else default_client_id,
        save_path=target_tmpl.save_path if target_tmpl else None,
        category=target_tmpl.category if target_tmpl else "Anime",
        tags=target_tmpl.tags if target_tmpl else None,
        auto_fill=target_tmpl.auto_fill if target_tmpl else True,
        filter_res=target_tmpl.filter_res if target_tmpl else None,
        filter_team=target_tmpl.filter_team if target_tmpl else None,
        filter_source=target_tmpl.filter_source if target_tmpl else None,
        filter_codec=target_tmpl.filter_codec if target_tmpl else None,
        filter_audio=target_tmpl.filter_audio if target_tmpl else None,
        filter_sub=target_tmpl.filter_sub if target_tmpl else None,
        filter_effect=target_tmpl.filter_effect if target_tmpl else None,
        filter_platform=target_tmpl.filter_platform if target_tmpl else None,
        include_keywords=target_tmpl.include_keywords if target_tmpl else None,
        exclude_keywords=target_tmpl.exclude_keywords if target_tmpl else None,
    )

    if is_bgm_only:
        # 回退：以 BGM 身份直接订阅（tmdb_id 置空、季号锁定 1；仅 AniBT/bgm 源可匹配追更）
        bgm_info = match_res.get("bgm_info") or {}
        title = bgm_info.get("title") or ""
        if not title:
            logger.warning(f"❌ 订阅失败 Bangumi ID={subject_id}: 无法解析 Bangumi 条目信息")
            return {"success": False, "message": "Bangumi 条目信息不完整，请手动添加"}

        sub = Subscription(
            tmdb_id="",
            media_type="tv",
            title=title,
            year=bgm_info.get("year"),
            poster_path=bgm_info.get("poster_path"),
            season=1,
            start_episode=1,
            end_episode=bgm_info.get("total_episodes") or 0,
            bangumi_id=str(subject_id),
            enabled=True,
            **tmpl_fields,
        )

        await SubscriptionManager.save_subscription(sub)
        await notification_manager.notify_sub_added(sub)
        logger.info(
            f"✅ 一键订阅成功(BGM身份): {sub.title} (BGM={subject_id}, S1 E1-{sub.end_episode or '不限'})"
        )
        log_audit("订阅", "一键订阅", f"已按 BGM 身份订阅 Bangumi:{subject_id}: {sub.title}")
        return {
            "success": True,
            "message": f"已按 BGM 身份订阅《{title}》（未匹配到 TMDB，仅 AniBT 源可自动追更）",
        }

    sub = Subscription(
        tmdb_id=match_res['tmdb_id'],
        media_type=match_res['media_type'],
        title=match_res['title'],
        year=match_res.get('year'), # [Fix] 保存年份
        poster_path=match_res['poster_path'],
        season=match_res['season'],
        start_episode=1,
        end_episode=match_res['total_episodes'],
        bangumi_id=str(subject_id),
        enabled=True,
        **tmpl_fields,
    )

    # 4. 保存订阅
    await SubscriptionManager.save_subscription(sub)
    await notification_manager.notify_sub_added(sub)
    
    # 集数范围: E1-12 / E1+ / 空（电影）
    _start_ep = sub.start_episode or 0
    _end_ep = sub.end_episode or 0
    _ep_range = f"E{_start_ep}-{_end_ep}" if _end_ep > 0 else (f"E{_start_ep}+" if _start_ep > 0 else "")
    _season_ep = f"S{sub.season}" + (f" {_ep_range}" if _ep_range else "")
    logger.info(f"✅ 一键订阅成功: {sub.title} ({_season_ep}, 使用模板: {target_tmpl.name if target_tmpl else '系统默认'})")
    log_audit("订阅", "一键订阅", f"已自动为 Bangumi:{subject_id} 创建订阅: {sub.title} {_season_ep}")

    return {"success": True, "message": f"已成功订阅 {sub.title}"}

class BatchSubRequest(BaseModel):
    subject_ids: List[int]
    template_id: Optional[int] = None
    mode: str = "auto"

@router.post("/batch_subscribe", summary="批量订阅每日放送")
async def batch_subscribe(req: BatchSubRequest):
    """
    批量执行 Bangumi 订阅任务。mode: auto=自动（TMDB 优先，失败回退 BGMID）/ tmdb=仅 TMDB / bgm=仅 BGMID
    """
    import logging
    logger = logging.getLogger("BGM-Link")
    
    results = {"success": 0, "skipped": 0, "failed": 0, "details": []}
    logger.info(f"📦 批量订阅开始，共 {len(req.subject_ids)} 个番剧 (模式={req.mode})" + (f" (模板ID: {req.template_id})" if req.template_id else " (默认模板)"))
    for sid in req.subject_ids:
        try:
            res = await one_click_subscribe(sid, template_id=req.template_id, mode=req.mode)
            if res.get("skipped"):
                results["skipped"] += 1
            elif res.get("success"):
                results["success"] += 1
            else:
                results["failed"] += 1
                logger.warning(f"❌ 批量订阅单项失败 Bangumi ID={sid}: {res.get('message')}")
            results["details"].append({
                "id": sid,
                "success": res.get("success"),
                "skipped": bool(res.get("skipped")),
                "message": res.get("message"),
            })
        except Exception as e:
            results["failed"] += 1
            logger.error(f"❌ 批量订阅异常 Bangumi ID={sid}: {e}", exc_info=True)
            results["details"].append({"id": sid, "success": False, "skipped": False, "message": str(e)})
    
    logger.info(f"📦 批量订阅完成: 成功 {results['success']} 个, 跳过 {results['skipped']} 个, 失败 {results['failed']} 个")
    return results

@router.get("/mapping/stats", summary="获取 BangumiData 表统计")
async def get_mapping_stats():
    """
    获取 BangumiData 条目表的统计信息。
    """
    from recognition.data_provider.bangumi.service import bangumi_data_service
    return await bangumi_data_service.get_stats()

@router.post("/mapping/sync", summary="从 bangumi-data 同步映射")
async def sync_mapping(force: bool = False):
    """
    从 bangumi-data 项目同步 BangumiData 条目数据。
    数据源: https://github.com/bangumi-data/bangumi-data
    
    :param force: 是否强制同步（忽略7天间隔检查）
    """
    from recognition.data_provider.bangumi.service import bangumi_data_service
    result = await bangumi_data_service.sync_from_remote(force=force)
    log_audit("BangumiData", "同步", result.get("message", ""))
    return result

@router.post("/mapping/warmup", summary="预热 Bangumi Subject 缓存")
async def warmup_raw_cache(force: bool = False):
    """
    后台预热 Bangumi 原始缓存：遍历 bangumi_data_item 表所有 bgm_id，
    逐一请求 /v0/subjects/{id} 并写入 bangumi_raw_cache（完结番剧永久缓存）。
    任务在后台执行，立即返回，可通过 /mapping/warmup/status 查看进度。

    :param force: True 时强制重新拉取（忽略已有缓存）
    """
    import asyncio
    from recognition.data_provider.bangumi.service import bangumi_data_service, BangumiDataItemService

    # 已在运行则拒绝
    if BangumiDataItemService._warmup_running:
        return {"success": False, "message": "预热任务正在运行中", "running": True}

    # 后台执行，不阻塞响应
    async def _run():
        result = await bangumi_data_service.warmup_raw_cache(force=force)
        log_audit("BangumiData", "缓存预热", result.get("message", ""))

    asyncio.create_task(_run())
    return {
        "success": True,
        "message": "预热任务已在后台启动，可通过实时日志或状态接口查看进度",
        "running": True
    }

@router.get("/mapping/warmup/status", summary="查询缓存预热进度")
async def warmup_status():
    """查询 Bangumi Subject 缓存预热任务的运行状态和进度。"""
    from recognition.data_provider.bangumi.service import BangumiDataItemService
    return BangumiDataItemService.get_warmup_status()

@router.get("/mapping/lookup/{bgm_id}", summary="查询映射")
async def lookup_mapping(bgm_id: int):
    """
    查询指定 Bangumi ID 的 TMDB 映射。
    """
    from recognition.data_provider.bangumi.service import bangumi_data_service
    mapping = await bangumi_data_service.lookup(bgm_id)
    if mapping:
        return {"success": True, "mapping": mapping}
    return {"success": False, "message": "未找到映射"}

@router.get("/mark", summary="获取全部用户标记")
async def get_marks():
    """返回 bgm_user_mark 表全部标记（表小，一次全量）。"""
    async with db.session_scope():
        rows = await db.all(BgmUserMark, select(BgmUserMark))
        return {
            "success": True,
            "data": [
                {"bgm_id": r.bgm_id, "status": r.status, "updated_at": r.updated_at}
                for r in rows
            ],
        }

class _MarkBody(BaseModel):
    status: Optional[str] = None

@router.post("/mark/{bgm_id}", summary="设置/取消用户标记")
async def set_mark(bgm_id: int, body: _MarkBody):
    """
    status 传 "organized" 等非空值则设置标记，传 null 则取消标记。
    """
    async with db.session_scope():
        stmt = select(BgmUserMark).where(BgmUserMark.bgm_id == bgm_id)
        existing = await db.first(BgmUserMark, stmt)
        if body.status:
            if existing:
                existing.status = body.status
                from datetime import datetime as _dt
                existing.updated_at = _dt.now()
                await db.save(existing)
                action = "更新标记"
            else:
                await db.save(BgmUserMark(bgm_id=bgm_id, status=body.status))
                action = "添加标记"
            log_audit("Bangumi标记", action, f"bgm_id={bgm_id}, status={body.status}")
            return {"success": True, "bgm_id": bgm_id, "status": body.status}
        else:
            if existing:
                await db.delete(existing)
                log_audit("Bangumi标记", "取消标记", f"bgm_id={bgm_id}")
            return {"success": True, "bgm_id": bgm_id, "status": None}

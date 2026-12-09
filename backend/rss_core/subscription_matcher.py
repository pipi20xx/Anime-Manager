import asyncio
import logging
from typing import List, Dict, Any, Optional, Tuple
from sqlmodel import select, and_
from models import Subscription, Rule, FeedItem, DownloadHistory, Feed, FilterRule, QualityProfile, SubscriptionEpisodeState
from recognition.recognizer import MovieRecognizer
from rss_core.field_match import check_conditions, ARCHIVE_CONDITION_KEYS
from config_manager import ConfigManager
from rss_core.subscription_manager import SubscriptionManager
from subscription_history import SubscriptionHistoryService
from rss_core.manager import RssManager
from rss_core.matcher import Matcher
from logger import log_audit
from database import db
from notification import notification_manager
from task_history import log_task
import re

logger = logging.getLogger("SubscriptionMatcher")

class SubscriptionMatcher:
    _TRANSIENT_ERROR_HINTS = (
        "connection reset", "connection aborted", "connection reset by peer",
        "sslerror", "ssl", "unexpected_eof", "eof occurred",
        "max retries exceeded", "timed out", "timeout", "temporary failure",
        "remotedisconnected", "connectionerror", "read timed out",
        "bad gateway", "service unavailable", "too many requests",
    )

    @staticmethod
    def _is_transient_network_error(error_msg: Optional[str]) -> bool:
        """判断是否为可重试的瞬时网络错误（不累计失败/不拉黑）。"""
        if not error_msg:
            return False
        low = str(error_msg).lower()
        return any(h in low for h in SubscriptionMatcher._TRANSIENT_ERROR_HINTS)

    @staticmethod
    def _check_rule_match(item: Dict, rule: FilterRule) -> bool:
        """
        检查条目是否符合某个 FilterRule。
        媒体规格字段走 recognition_engine.field_match 的统一策略匹配,
        这里只处理规则特有的 must_contain / must_not_contain 正则。
        """
        c = rule.conditions
        if not c: return True

        if not check_conditions(c, item): return False

        # 优先使用原始标题进行正则匹配，如果不存在则回退到 tmdb_title
        match_title = item.get("rss_title") or item.get("title", "")
        
        # 2. 正则/关键词 (模糊匹配)
        if c.get("must_contain"):
            try:
                if not re.search(c["must_contain"], match_title, re.I):
                    return False
            except: pass
            
        if c.get("must_not_contain"):
            try:
                if re.search(c["must_not_contain"], match_title, re.I):
                    return False
            except: pass
                
        return True

    @staticmethod
    def _calculate_score(item_data: Dict, profile: QualityProfile, rules_map: Dict[int, FilterRule]) -> int:
        """根据策略计算分数 (返回匹配到的最高洗版分数)"""
        if not profile or not profile.rules_config:
            return 0
        
        # rules_config 是有序列表，靠前的优先级高
        for rule_config in profile.rules_config:
            rule_id = rule_config.get("rule_id")
            score = rule_config.get("score", 0)
            
            rule = rules_map.get(rule_id)
            if not rule: continue
            
            if SubscriptionMatcher._check_rule_match(item_data, rule):
                return score
                
        return 0

    @staticmethod
    async def load_tmdb_block_map() -> Tuple[Dict[Tuple[str, str], Dict[str, Any]], List[Dict[str, Any]]]:
        """
        一次性载入 TMDB 屏蔽列表，供单轮任务内逐条目查表，避免每条目一次数据库查询。
        返回 (精确表, 全局条件表)：
        - 精确表键为 (tmdb_id, media_type)，锚定具体作品；
        - tmdb_id 留空的条目进入全局条件表，对所有作品按规格条件匹配（如屏蔽某制作组全部发布）。
        negate=True 的条目为反向匹配（条件不满足才命中，白名单写法），随 payload 一起带出。
        均为普通 dict/list，不受会话生命周期影响。
        """
        from models import TmdbBlocklist
        block_map: Dict[Tuple[str, str], Dict[str, Any]] = {}
        global_blocks: List[Dict[str, Any]] = []
        async with db.session_scope():
            entries = await db.all(TmdbBlocklist, select(TmdbBlocklist))
        for e in entries:
            payload = {
                "id": e.id,
                "tmdb_id": str(e.tmdb_id or "").strip(),
                "media_type": e.media_type or "tv",
                "conditions": e.conditions or {},
                "negate": bool(getattr(e, "negate", False)),
                "title": str(getattr(e, "title", "") or "").strip(),
                "reason": str(getattr(e, "reason", "") or "").strip(),
            }
            if payload["tmdb_id"]:
                block_map[(payload["tmdb_id"], payload["media_type"])] = payload
            else:
                global_blocks.append(payload)
        return block_map, global_blocks

    @staticmethod
    def blocklist_needs_archive(block_map: Dict[Tuple[str, str], Dict[str, Any]],
                                global_blocks: List[Dict[str, Any]]) -> bool:
        """是否有屏蔽条目使用档案级条件（流派/公司/关键词等，见 ARCHIVE_CONDITION_KEYS）"""
        entries = list(block_map.values()) + list(global_blocks or [])
        return any(
            any(k in ARCHIVE_CONDITION_KEYS for k in (e.get("conditions") or {}))
            for e in entries
        )

    @staticmethod
    async def resolve_archive_features(tmdb_id: str, media_type: str,
                                       cache: Dict[Tuple[str, str], Dict[str, Any]]) -> Dict[str, Any]:
        """按 TMDB ID + 类型查数据中心档案，构建分类特征（流派/公司/关键词/国家/语言/年份/标题）。

        与二级分类规则同一套特征口径（TmdbFullClassifier），保证语义一致；
        无档案返回空 dict，档案条件按"特征缺失不匹配"处理。
        """
        key = (str(tmdb_id), media_type)
        if key in cache:
            return cache[key]
        feats: Dict[str, Any] = {}
        try:
            from tmdbmatefull.models import TmdbDeepMeta
            from tmdbmatefull.classifier import TmdbFullClassifier
            async with db.session_scope():
                meta_row = await db.get(TmdbDeepMeta, key)
            if meta_row:
                feats = TmdbFullClassifier.build_features(meta_row.model_dump()) or {}
        except Exception as e:
            logger.warning(f"[屏蔽匹配] 档案特征解析失败 (tmdb_id={tmdb_id}): {e}")
        cache[key] = feats or TmdbFullClassifier.empty_features()
        return cache[key]

    @staticmethod
    def _entry_conditions_met(entry: Dict[str, Any], meta: Dict[str, Any]) -> bool:
        """
        屏蔽条目条件评估，按两级分流：
        - 资源规格键（team/resolution 等 8 项）走 field_match.check_conditions；
        - 档案级键（genre_ids/company_ids/keyword_ids/origin_country/original_language/year/title，
          同二级分类规则 criteria 语义）走 TmdbFullClassifier._check_rule_match，
          对 meta["_archive"]（作品档案特征，由 resolve_archive_features 注入）评估。
        """
        conditions = entry.get("conditions") or {}
        spec = {k: v for k, v in conditions.items() if k not in ARCHIVE_CONDITION_KEYS}
        if spec and not check_conditions(spec, meta or {}):
            return False
        archive = {k: v for k, v in conditions.items() if k in ARCHIVE_CONDITION_KEYS}
        if archive:
            from tmdbmatefull.classifier import TmdbFullClassifier
            # 档案特征缺失时用空模板兜底（按"不匹配"处理），避免缺键异常
            feats = (meta or {}).get("_archive") or TmdbFullClassifier.empty_features()
            if not TmdbFullClassifier._check_rule_match(archive, feats):
                return False
        return True

    @staticmethod
    def _entry_hit(entry: Dict[str, Any], meta: Dict[str, Any]) -> bool:
        """
        条目是否命中屏蔽（含反向匹配）：
        - 无条件 -> 恒命中（整部作品级屏蔽）；
        - negate=False（默认）-> 条件满足即命中；
        - negate=True（反向）-> 条件【不】满足才命中，用于"只放行某类作品"的白名单写法，
          如 {genre_ids:"16"} + 反向 = 不含动画流派的作品全部屏蔽。
        档案特征缺失时 _entry_conditions_met 按"不满足"处理，反向匹配下即视为命中
        （无档案 = 无法证明它属于白名单，按拦下处理）。
        """
        conditions = entry.get("conditions") or {}
        if not conditions:
            return True
        met = SubscriptionMatcher._entry_conditions_met(entry, meta)
        return (not met) if entry.get("negate") else met

    @staticmethod
    def match_tmdb_block(block_map: Dict[Tuple[str, str], Dict[str, Any]],
                         global_blocks: List[Dict[str, Any]],
                         tmdb_id: Optional[str], media_type: str, meta: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        查找命中的屏蔽条目。优先查精确表（锚定作品）；未命中再过全局条件表
        （tmdb_id 留空的条目，media_type=all 时对剧集/电影都生效）。
        带 conditions 的条目按 _entry_hit 判定（含反向匹配），条件不满足视为未命中。
        """
        if tmdb_id:
            entry = block_map.get((str(tmdb_id), media_type))
            if entry and SubscriptionMatcher._entry_hit(entry, meta):
                return entry
        for entry in global_blocks or []:
            if entry.get("media_type") not in (None, "", "all", media_type):
                continue
            # 全局条目必须有条件（接口层已校验），无条件条目不应拦下一切
            if not (entry.get("conditions") or {}):
                continue
            if SubscriptionMatcher._entry_hit(entry, meta):
                return entry
        return None

    @staticmethod
    def describe_block_conditions(entry: Dict[str, Any]) -> str:
        conditions = entry.get("conditions") or {}
        cond = ", ".join(f"{k}={v}" for k, v in conditions.items() if str(v or "").strip())
        if not cond:
            return ""
        prefix = "全局" if not entry.get("tmdb_id") else ""
        label = f"{prefix}反向条件" if entry.get("negate") else f"{prefix}条件"
        return f"{label}: {cond}"

    @staticmethod
    def _media_type_label(media_type: Optional[str]) -> str:
        """媒体类型中文标签（日志展示用）。"""
        if media_type == "tv":
            return "剧集"
        if media_type == "movie":
            return "电影"
        if media_type in (None, "", "all"):
            return "全部"
        return str(media_type)

    @staticmethod
    def describe_block_entry(entry: Dict[str, Any]) -> str:
        """屏蔽条目身份描述（日志用）：优先备注名，其次条件摘要（全局条目补全局类型名），再退化为锚定 TMDB ID。"""
        name = str(entry.get("title") or "").strip()
        cond = SubscriptionMatcher.describe_block_conditions(entry)
        if name:
            return f"{name}（{cond}）" if cond else name
        if cond:
            if not entry.get("tmdb_id"):
                kind = "全局反向屏蔽" if entry.get("negate") else "全局条件屏蔽"
                return f"{kind}（{cond}）"
            return cond
        if entry.get("tmdb_id"):
            return f"TMDB {entry['tmdb_id']}"
        return "全局反向屏蔽" if entry.get("negate") else "全局条件屏蔽"

    @staticmethod
    def describe_block_hit(entry: Dict[str, Any], tmdb_title: Optional[str],
                           tmdb_id: Optional[str], media_type: Optional[str],
                           season: Optional[Any] = None, episode: Optional[Any] = None) -> str:
        """统一构造屏蔽命中描述（logger 与任务日志复用）：
        条目身份 + 识别出的作品名称、TMDB ID、类型，附带 S/E（剧集）。"""
        title = str(tmdb_title or "").strip() or "未识别标题"
        media_label = SubscriptionMatcher._media_type_label(media_type)
        ep = ""
        _has_season = season is not None and str(season).strip() not in ("", "None")
        _has_episode = episode is not None and str(episode).strip() not in ("", "None")
        if _has_season and _has_episode:
            ep = f" S{season}E{episode}"
        return f"[{SubscriptionMatcher.describe_block_entry(entry)}]《{title}》(tmdb_id={tmdb_id or '-'}, 类型={media_label}){ep}"

    @staticmethod
    async def apply_tmdb_block(entry: Dict[str, Any], meta: Dict[str, Any], guid: str, title: str,
                               feed_id: Optional[int] = None, description: Optional[str] = None):
        """
        屏蔽命中后的统一动作（幂等，已有 TmdbBlocked 记录则跳过）：
        - 无规格条件（整部作品级）：同步把启用订阅的对应集标记已下载，订阅不再追；
        - 带规格条件（资源级，含反向匹配条目——反向必须带条件）：只拦本条资源，
          同作品其他组的资源照常匹配；
        最后写 state=TmdbBlocked 的下载历史（rule_id 为空 = 全局），
        使后续订阅匹配与规则匹配两个阶段都按"已下载"跳过。
        """
        from models import DownloadHistory
        async with db.session_scope():
            dup_stmt = select(DownloadHistory).where(
                DownloadHistory.guid == guid,
                DownloadHistory.state == "TmdbBlocked"
            )
            if await db.first(DownloadHistory, dup_stmt) is not None:
                return

        if not (entry.get("conditions") or {}) and entry.get("tmdb_id"):
            # 仅整部作品级屏蔽（锚定具体作品且无规格条件）才标记订阅；
            # 全局条件条目与带条件的条目都是资源级，不动订阅状态。
            _tmdb = entry["tmdb_id"]
            _mtype = entry["media_type"]
            _season = meta.get("season")
            _episode = meta.get("episode")
            async with db.session_scope():
                _sub_stmt = select(Subscription).where(
                    Subscription.tmdb_id == _tmdb,
                    Subscription.media_type == _mtype,
                    Subscription.enabled == True
                )
                _subs = await db.all(Subscription, _sub_stmt)
                for _sub in _subs:
                    if _mtype == "tv":
                        try:
                            _ep_num = int(_episode)
                            if _sub.season != 0 and _sub.season != _season:
                                continue
                            if _sub.start_episode > 0 and _ep_num < _sub.start_episode:
                                continue
                            if _sub.end_episode > 0 and _ep_num > _sub.end_episode:
                                continue
                        except:
                            continue
                        await SubscriptionHistoryService.record(
                            "tmdb_blocked",
                            subscription=_sub,
                            recognition=meta,
                            item={"title": title, "guid": guid, "feed_id": feed_id},
                            trigger="rss",
                            season=_season,
                            episode=_ep_num,
                            download_state="blocked",
                        )
                        if _sub.end_episode > 0:
                            await SubscriptionManager.check_and_complete_subscription(_sub.id)
                    else:
                        await SubscriptionHistoryService.record(
                            "tmdb_blocked",
                            subscription=_sub,
                            recognition=meta,
                            item={"title": title, "guid": guid, "feed_id": feed_id},
                            trigger="rss",
                            season=0, episode=0,
                            download_state="blocked",
                        )

        async with db.session_scope():
            hist = DownloadHistory(
                guid=guid,
                title=title,
                description=description,
                feed_id=feed_id,
                download_client_id=None,
                info_hash=None,
                state="TmdbBlocked"
            )
            await RssManager.add_history(hist)

    @staticmethod
    async def recognize_items(entries: List[Dict], retry_failed: bool = False, task_id: str = None) -> int:
        """
        对条目进行识别。
        返回本次成功新识别的条目数量。
        """
        config = ConfigManager.get_config()
        # AniBT 站点直填不依赖 TMDB key；其余来源仍需 TMDB key 才能联网识别
        can_recognize = bool(config.get("tmdb_api_key"))

        global_anime_prio = config.get("anime_priority", True)
        bgm_prio = config.get("bangumi_priority", False)
        bgm_failover = config.get("bangumi_failover", True)

        # 缓存 feeds 配置，减少数据库查询
        feeds_cache = {}
        # 屏蔽列表整轮载入一次（全局，不受订阅源开关控制）
        block_map, global_blocks = await SubscriptionMatcher.load_tmdb_block_map()
        # 档案级条件：轮内档案特征缓存（无条目用到时零开销）
        need_archive = SubscriptionMatcher.blocklist_needs_archive(block_map, global_blocks)
        archive_cache: Dict[Tuple[str, str], Dict[str, Any]] = {}
        recognized_count = 0

        for entry in entries:
            guid = entry['guid']
            title = entry['title']
            
            # [Fix] 1. 查询阶段：使用短事务
            db_item = None
            feed_anime_prio = global_anime_prio
            feed_check_emby = False
            feed_batch_enhance = False
            feed_force_ai = None
            
            async with db.session_scope():
                stmt = select(FeedItem).where(FeedItem.guid == guid)
                db_item = await db.first(FeedItem, stmt)
                
                if db_item:
                    if db_item.feed_id:
                        if db_item.feed_id not in feeds_cache:
                            feed = await db.get(Feed, db_item.feed_id)
                            feeds_cache[db_item.feed_id] = {
                                'anime_priority': feed.anime_priority if feed else global_anime_prio,
                                'check_emby_exists': feed.check_emby_exists if feed else False,
                                'batch_enhance': feed.batch_enhance if feed else False,
                                'force_ai': feed.force_ai if feed else None
                            }
                        feed_anime_prio = feeds_cache[db_item.feed_id]['anime_priority']
                        feed_check_emby = feeds_cache[db_item.feed_id]['check_emby_exists']
                        feed_batch_enhance = feeds_cache[db_item.feed_id]['batch_enhance']
                        feed_force_ai = feeds_cache[db_item.feed_id].get('force_ai')

            if not db_item: continue

            # AniBT 站点标签直填：站点事实为准（每次刷新幂等覆盖；首次填充才算“新识别”）
            site_facts = entry.get('site_facts')
            if site_facts:
                first_fill = not db_item.recognition_done or not db_item.bgm_id
                try:
                    await RssManager.update_item_recognition(db_item.id, site_facts)
                    if first_fill:
                        recognized_count += 1
                        if task_id:
                            from task_history import log_task as _log_task
                            await _log_task(
                                task_id,
                                f"🧩 AniBT 站点标签直填: {title} → {site_facts.get('bgm_title')} (BGM: {site_facts.get('bgm_id')})"
                            )
                except Exception as e:
                    logger.error(f"AniBT 站点标签直填失败: {title} - {e}")
                continue

            # 逻辑拆分
            is_failed = (
                db_item.recognition_done
                and (not db_item.tmdb_id or str(db_item.tmdb_id).lower() == "none")
                and not db_item.bgm_id
            )
            
            should_process = False
            if retry_failed:
                if is_failed: should_process = True
            else:
                if not db_item.recognition_done: should_process = True
            
            if not should_process: continue

            if not can_recognize:
                continue

            try:
                result, recog_logs = await MovieRecognizer.recognize_full(
                    title, force_filename=True,
                    anime_priority=feed_anime_prio, bangumi_priority=bgm_prio,
                    bangumi_failover=bgm_failover,
                    batch_enhancement=True,
                    force_ai=feed_force_ai,
                    entry="subscription",
                    description=db_item.description if feed_batch_enhance else None
                )
                
                recog_task_id = None
                try:
                    from task_history import start_task as _start_task, log_task as _log_task, finish_task as _finish_task
                    import uuid as _uuid
                    recog_task_id = f"recog_{_uuid.uuid4().hex[:12]}"
                    await _start_task(recog_task_id, "识别", f"[识别] {title}")
                    for log_msg in recog_logs:
                        level = "ERROR" if "❌" in log_msg or "[ERROR]" in log_msg else "WARN" if "⚠️" in log_msg else "INFO"
                        await _log_task(recog_task_id, log_msg, level)
                except Exception:
                    recog_task_id = None
                
                if result.get("success") and result.get("final_result"):
                    final_result = result["final_result"]
                    await RssManager.update_item_recognition(db_item.id, final_result)
                    recognized_count += 1
                    
                    _title = final_result.get('title', '')
                    _season = final_result.get('season', '')
                    _episode = final_result.get('episode', '')
                    _tmdb = final_result.get('tmdb_id', '')
                    ep_info = f"S{_season}E{_episode}" if _season and _episode else ""
                    
                    if task_id:
                        from task_history import log_task as _log_task
                        await _log_task(task_id, f"🧠 识别: {title}")
                        await _log_task(task_id, f"   → {_title} {ep_info} (TMDB: {_tmdb})")
                    
                    if recog_task_id:
                        try:
                            stats = {"success": 1, "title": _title, "tmdb_id": _tmdb, "category": final_result.get("category"), "season": _season, "episode": _episode}
                            await _finish_task(recog_task_id, "completed", stats=stats)
                        except Exception:
                            pass

                    # TMDB 主动屏蔽检查（全局，不受订阅源开关控制）：
                    # 用户手动填入 tmdb_id + 类型（可选规格条件如制作组），识别命中后直接标记已下载，
                    # 阻止后续追剧订阅与下载规则处理；标记 state=TmdbBlocked 以区别于 Emby。
                    # 带规格条件的条目为资源级屏蔽：只拦满足条件的资源，不标记订阅；
                    # 无条件为整部作品级屏蔽：同时标记订阅对应集已下载。
                    _tmdb_blocked = False
                    if final_result.get("tmdb_id"):
                        _block_type = final_result.get("category")
                        _block_media = "tv" if _block_type == "剧集" else "movie"
                        # 档案特征挂在匹配专用副本上，避免随 final_result 流入持久化
                        _block_meta = dict(final_result)
                        if need_archive:
                            _block_meta["_archive"] = await SubscriptionMatcher.resolve_archive_features(
                                str(final_result.get("tmdb_id")), _block_media, archive_cache
                            )
                        _block_entry = SubscriptionMatcher.match_tmdb_block(
                            block_map, global_blocks, final_result.get("tmdb_id"), _block_media, _block_meta
                        )
                        if _block_entry:
                            _tmdb_blocked = True
                            _hit_desc = SubscriptionMatcher.describe_block_hit(
                                _block_entry, final_result.get("title"), final_result.get("tmdb_id"),
                                _block_media, season=final_result.get("season"), episode=final_result.get("episode")
                            )
                            logger.debug(f"TMDB屏蔽列表命中: {_hit_desc} (RSS: {title})")
                            if task_id:
                                from task_history import log_task as _log_task
                                await _log_task(task_id, f"🚫 TMDB屏蔽列表命中 {_hit_desc}，标记已下载")
                            await SubscriptionMatcher.apply_tmdb_block(
                                _block_entry, final_result, guid, title,
                                feed_id=db_item.feed_id, description=entry.get('description')
                            )

                    # Emby 库存在检查（受订阅源开关控制）：开启时若 Emby 已有则标记已下载，
                    # 阻止后续追剧订阅与下载规则重复处理；未命中或开关关闭则放行。
                    if not _tmdb_blocked and feed_check_emby and final_result.get("tmdb_id"):
                        from emby_client import get_emby_client, EmbyAPIError
                        from emby_index_service import wrap_emby_with_index
                        from task_history import log_task as _log_task
                        _emby_client = get_emby_client()
                        if _emby_client:
                            try:
                                _emby_tmdb = final_result.get("tmdb_id")
                                _emby_type = final_result.get("category")
                                _emby_season = final_result.get("season")
                                _emby_episode = final_result.get("episode")

                                _cleanup = await wrap_emby_with_index(_emby_client, _emby_tmdb, _emby_type)
                                _emby_exists = False
                                try:
                                    if _emby_type == "剧集":
                                        if _emby_season is not None and _emby_episode:
                                            _emby_exists = await asyncio.to_thread(_emby_client.check_episode_exists, _emby_tmdb, _emby_season, _emby_episode)
                                    elif _emby_type == "电影":
                                        _emby_exists = await asyncio.to_thread(_emby_client.check_movie_exists, _emby_tmdb)
                                except EmbyAPIError as e:
                                    logger.warning(f"Emby API 不可用，无法确认库状态，按未入库继续处理: {e}")
                                finally:
                                    await _cleanup()

                                if _emby_exists:
                                    logger.debug(f"Emby 已存在，标记已下载: {final_result.get('title')} S{_emby_season}E{_emby_episode}")
                                    if task_id:
                                        await _log_task(task_id, f"✅ Emby已存在，标记已下载: {final_result.get('title')} S{_emby_season}E{_emby_episode}")

                                    # 标记订阅已下载 + 写下载历史，阻止追剧订阅与下载规则重复处理
                                    async with db.session_scope():
                                        from models import Subscription
                                        _sub_stmt = select(Subscription).where(
                                            Subscription.tmdb_id == str(_emby_tmdb),
                                            Subscription.media_type == ("tv" if _emby_type == "剧集" else "movie"),
                                            Subscription.enabled == True
                                        )
                                        _emby_subs = await db.all(Subscription, _sub_stmt)
                                        for _emby_sub in _emby_subs:
                                            if _emby_type == "剧集":
                                                try:
                                                    _ep_num = int(_emby_episode)
                                                    if _emby_sub.season != 0 and _emby_sub.season != _emby_season:
                                                        continue
                                                    if _emby_sub.start_episode > 0 and _ep_num < _emby_sub.start_episode:
                                                        continue
                                                    if _emby_sub.end_episode > 0 and _ep_num > _emby_sub.end_episode:
                                                        continue
                                                except:
                                                    continue
                                                await SubscriptionHistoryService.record(
                                                    "emby_exists",
                                                    subscription=_emby_sub,
                                                    recognition=final_result,
                                                    item={"title": title, "guid": guid, "feed_id": db_item.feed_id},
                                                    trigger="rss",
                                                    season=_emby_season,
                                                    episode=_ep_num,
                                                    download_state="emby_exists",
                                                )
                                                if _emby_sub.end_episode > 0:
                                                    await SubscriptionManager.check_and_complete_subscription(_emby_sub.id)
                                            elif _emby_type == "电影":
                                                await SubscriptionHistoryService.record(
                                                    "emby_exists",
                                                    subscription=_emby_sub,
                                                    recognition=final_result,
                                                    item={"title": title, "guid": guid, "feed_id": db_item.feed_id},
                                                    trigger="rss",
                                                    season=0, episode=0,
                                                    download_state="emby_exists",
                                                )

                                    from models import DownloadHistory
                                    async with db.session_scope():
                                        _emby_hist = DownloadHistory(
                                            guid=guid,
                                            title=title,
                                            description=entry.get('description'),
                                            feed_id=db_item.feed_id,
                                            download_client_id=None,
                                            info_hash=None,
                                            state="EmbyExists"
                                        )
                                        await RssManager.add_history(_emby_hist)
                                else:
                                    logger.debug(f"Emby 未找到: {final_result.get('title')} S{_emby_season}E{_emby_episode}")
                                    if task_id:
                                        await _log_task(task_id, f"❌ Emby未找到，继续后续流程: {final_result.get('title')} S{_emby_season}E{_emby_episode}")
                            except Exception as e:
                                logger.error(f"Emby 检查异常: {e}")
                                import traceback
                                logger.error(traceback.format_exc())
                                if task_id:
                                    await _log_task(task_id, f"⚠️ Emby检查异常: {final_result.get('title')} - {str(e)}", "WARN")
                        else:
                            logger.warning("⚠️ Emby 客户端未初始化，跳过检查")
                            if task_id:
                                await _log_task(task_id, "⚠️ Emby 客户端未初始化，跳过检查", "WARN")
                else:
                    if recog_task_id:
                        try:
                            await _finish_task(recog_task_id, "error", stats={"errors": 1})
                        except Exception:
                            pass
            except Exception as e:
                logger.error(f"识别条目 '{title}' 失败: {e}")
                if task_id:
                    from task_history import log_task as _log_task
                    await _log_task(task_id, f"⚠️ 识别失败: {title}", "WARN")
                if recog_task_id:
                    try:
                        await _log_task(recog_task_id, f"❌ 识别异常: {str(e)}", "ERROR")
                        await _finish_task(recog_task_id, "error", stats={"errors": 1, "message": str(e)})
                    except Exception:
                        pass
        
        return recognized_count

    @staticmethod
    async def match_and_download(entries: List[Dict], subscriptions: List[Subscription], task_id: str = None) -> int:
        """
        基于识别结果进行订阅匹配 (支持优先级与洗版)
        """
        if not subscriptions: return 0

        # 屏蔽列表整轮载入一次，用于回溯拦截"识别之后才加入屏蔽"的条目
        block_map, global_blocks = await SubscriptionMatcher.load_tmdb_block_map()
        # 档案级条件：轮内档案特征缓存（无条目用到时零开销）
        need_archive = SubscriptionMatcher.blocklist_needs_archive(block_map, global_blocks)
        archive_cache: Dict[Tuple[str, str], Dict[str, Any]] = {}

        rules_map = {}
        profiles_map = {}
        async with db.session_scope():
            all_rules = await db.all(FilterRule)
            rules_map = {r.id: r for r in all_rules}
            
            all_profiles = await db.all(QualityProfile)
            profiles_map = {p.id: p for p in all_profiles}

        matched_count = 0
        skipped_count = 0
        feeds_cache = {}
        
        for entry in entries:
            guid = entry['guid']
            title = entry['title']
            
            if await RssManager.is_blacklisted(guid, title=title):
                logger.debug(f"订阅模块：跳过黑名单条目: {title}")
                skipped_count += 1
                continue

            # 已下载（含 TMDB 屏蔽/Emby 标记，state!=Failed）也跳过，避免追剧订阅重复处理；
            # 失败记录不计入（is_downloaded 已排除 Failed），不影响失败重试
            if await RssManager.is_downloaded(guid, title=title):
                logger.debug(f"订阅模块：跳过已下载条目: {title}")
                skipped_count += 1
                continue
            
            # [Fix] 2. 获取条目数据 (使用短事务)
            db_item = None
            async with db.session_scope():
                stmt = select(FeedItem).where(FeedItem.guid == guid)
                db_item = await db.first(FeedItem, stmt)
                
                if db_item and (db_item.tmdb_id or db_item.bgm_id):
                    item_data = {
                        "tmdb_id": db_item.tmdb_id,
                        "bgm_id": db_item.bgm_id,
                        "bgm_title": db_item.bgm_title,
                        "tmdb_title": db_item.tmdb_title,
                        "title": db_item.title,
                        "media_type": db_item.media_type,
                        "season": db_item.season,
                        "episode": db_item.episode,
                        "resolution": db_item.resolution,
                        "team": db_item.team,
                        "source": db_item.source,
                        "video_encode": db_item.video_encode,
                        "audio_encode": db_item.audio_encode,
                        "video_effect": db_item.video_effect,
                        "subtitle": db_item.subtitle,
                        "platform": db_item.platform,
                        "feed_id": db_item.feed_id,
                        "id": db_item.id
                    }
                    db_item = type('obj', (object,), item_data)
                else:
                    db_item = None

            if not db_item or not (db_item.tmdb_id or db_item.bgm_id):
                continue

            # TMDB 屏蔽回溯检查：仅 tmdb_id 存在时适用（bgm-only 条目不参与 TMDB 屏蔽）
            if db_item.tmdb_id:
                if need_archive:
                    item_data["_archive"] = await SubscriptionMatcher.resolve_archive_features(
                        str(db_item.tmdb_id), db_item.media_type, archive_cache
                    )
                _block_entry = SubscriptionMatcher.match_tmdb_block(
                    block_map, global_blocks, str(db_item.tmdb_id), db_item.media_type, item_data
                )
                if _block_entry:
                    _hit_desc = SubscriptionMatcher.describe_block_hit(
                        _block_entry, db_item.tmdb_title, db_item.tmdb_id, db_item.media_type,
                        season=db_item.season, episode=db_item.episode
                    )
                    logger.debug(f"TMDB屏蔽列表命中(回溯): {_hit_desc} (RSS: {title})")
                    if task_id:
                        await log_task(task_id, f"🚫 TMDB屏蔽列表命中 {_hit_desc}，标记已下载")
                    await SubscriptionMatcher.apply_tmdb_block(
                        _block_entry, item_data, guid, title,
                        feed_id=db_item.feed_id, description=entry.get('description')
                    )
                    skipped_count += 1
                    continue

            current_feed_id = str(db_item.feed_id)

            # 查询该条目所属订阅源是否开启 Emby 检查
            feed_check_emby = False
            if db_item.feed_id:
                if db_item.feed_id not in feeds_cache:
                    async with db.session_scope():
                        _feed = await db.get(Feed, db_item.feed_id)
                        feeds_cache[db_item.feed_id] = _feed.check_emby_exists if _feed else False
                feed_check_emby = feeds_cache[db_item.feed_id]

            recognition_data = {
                "tmdb_id": db_item.tmdb_id, "bgm_id": db_item.bgm_id,
                "title": db_item.tmdb_title,
                "rss_title": title,
                "category": "电影" if db_item.media_type == "movie" else "剧集",
                "season": db_item.season, "episode": db_item.episode,
                "resolution": db_item.resolution, "team": db_item.team,
                "source": db_item.source, "video_encode": db_item.video_encode,
                "audio_encode": db_item.audio_encode, "video_effect": db_item.video_effect,
                "subtitle": db_item.subtitle, "platform": db_item.platform
            }

            tmdb_id = str(db_item.tmdb_id) if db_item.tmdb_id else None
            bgm_id = str(db_item.bgm_id) if db_item.bgm_id else None
            m_type = db_item.media_type
            
            try:
                season = db_item.season if db_item.season is not None else 1
                ep_raw = str(db_item.episode or "")
                if "-" in ep_raw:
                    episode, is_batch, end_ep = int(ep_raw.split("-")[0]), True, int(ep_raw.split("-")[1])
                else:
                    episode, is_batch, end_ep = (int(ep_raw) if ep_raw else None), False, None
            except: continue

            for sub in subscriptions:
                if sub.target_feeds and sub.target_feeds.strip():
                    target_ids = [fid.strip() for fid in sub.target_feeds.split(',') if fid.strip()]
                    if current_feed_id not in target_ids:
                        continue

                matched_by = None
                if sub.media_type == m_type:
                    if sub.tmdb_id and tmdb_id and str(sub.tmdb_id) == tmdb_id:
                        matched_by = "tmdb"
                    elif sub.bangumi_id and bgm_id and str(sub.bangumi_id) == bgm_id:
                        matched_by = "bgm"

                if matched_by:
                    err = ""
                    if sub.media_type == "tv":
                        if episode is None: 
                            err = "未识别到集号"
                        elif sub.season != 0 and sub.season != season: 
                            err = f"季号 S{season} 不匹配(订阅 S{sub.season})"
                        elif sub.start_episode > 0 and episode < sub.start_episode and not is_batch: 
                            err = f"集号 {episode} 低于订阅范围(起: {sub.start_episode})"
                        elif sub.end_episode > 0 and episode > sub.end_episode: 
                            err = f"集号 {episode} 超过订阅范围(止: {sub.end_episode})"
                    
                    if err:
                        continue
                        
                    should_download = False
                    current_score = 0
                    is_upgrade = False
                    
                    profile = profiles_map.get(sub.quality_profile_id)
                    if profile:
                        current_score = SubscriptionMatcher._calculate_score(recognition_data, profile, rules_map)
                    
                    if sub.media_type == "tv":
                        prev_record = await SubscriptionManager.get_episode_record(sub.tmdb_id, sub.media_type, season, episode, bgm_id=bgm_id)
                    else:
                        prev_record = await SubscriptionManager.get_episode_record(sub.tmdb_id, sub.media_type, 0, 0, bgm_id=bgm_id)
                        
                    if prev_record:
                        if profile and profile.upgrade_allowed:
                            prev_score = prev_record.quality_score or 0
                            cutoff = profile.cutoff_score or 999999
                            
                            if prev_score >= cutoff:
                                logger.info(f"[{sub.title}] 旧资源得分 {prev_score} 已达标(cutoff={cutoff})，跳过洗版: {title}")
                                continue
                            
                            if current_score > prev_score:
                                is_upgrade = True
                                should_download = True
                                logger.info(f"[{sub.title}] 触发洗版! 新分({current_score}) > 旧分({prev_score}) - {title}")
                            else:
                                logger.info(f"[{sub.title}] 新资源得分 {current_score} 不高于旧资源 {prev_score}，不洗版: {title}")
                                skipped_count += 1
                                continue
                        else:
                            skipped_count += 1
                            continue
                    else:
                        should_download = True

                    if not should_download:
                        continue

                    filter_ok, filter_err = SubscriptionManager.check_subscription_filter(sub, recognition_data, title)
                    if not filter_ok:
                        logger.info(f"订阅 '{sub.title}' 过滤未命中: {title} (原因: {filter_err})")
                        continue

                    # Emby 库存在检查（受订阅源开关控制；仅 tmdb_id 存在时可查）
                    if feed_check_emby and tmdb_id:
                        from emby_client import get_emby_client, EmbyAPIError
                        from emby_index_service import wrap_emby_with_index
                        emby_client = get_emby_client()
                        if emby_client:
                            try:
                                cleanup = await wrap_emby_with_index(emby_client, tmdb_id, m_type)
                                try:
                                    exists_in_emby = False
                                    if m_type == "tv":
                                        exists_in_emby = await asyncio.to_thread(emby_client.check_episode_exists, tmdb_id, season, episode)
                                    elif m_type == "movie":
                                        exists_in_emby = await asyncio.to_thread(emby_client.check_movie_exists, tmdb_id)
                                except EmbyAPIError as e:
                                    logger.warning(f"Emby API 不可用，无法确认库状态，按未入库继续处理: {e}")
                                finally:
                                    await cleanup()
                                if exists_in_emby:
                                    logger.info(f"订阅 '{sub.title}' Emby已存在，跳过下载: {title} S{season}E{episode}")
                                    await SubscriptionHistoryService.record(
                                        "emby_exists",
                                        subscription=sub,
                                        recognition=recognition_data,
                                        item={"title": title, "guid": guid, "feed_id": db_item.feed_id},
                                        trigger="rss",
                                        season=(season if sub.media_type == "tv" else 0),
                                        episode=(episode if sub.media_type == "tv" else 0),
                                        download_state="emby_exists",
                                    )
                                    # 记录历史防止后续重复处理
                                    async with db.session_scope():
                                        history = DownloadHistory(
                                            guid=guid, title=title,
                                            description=entry.get('description'),
                                            feed_id=db_item.feed_id,
                                            download_client_id=None, info_hash=None,
                                            state="EmbyExists"
                                        )
                                        await RssManager.add_history(history)

                                    if sub.media_type == "tv" and sub.end_episode > 0:
                                        await SubscriptionManager.check_and_complete_subscription(sub.id)

                                    continue
                            except Exception as e:
                                logger.warning(f"订阅 '{sub.title}' Emby检查异常，继续下载: {e}")

                    temp_rule = Rule(
                        name=f"Sub:{sub.title}", target_client_id=sub.target_client_id,
                        save_path=sub.save_path, category=sub.category,
                        tags=getattr(sub, "tags", None), enabled=True
                    )
                    
                    action_log = "洗版" if is_upgrade else "命中"
                    logger.info(f"订阅{action_log}: [{sub.title}] (Score: {current_score}) -> {title}")
                    
                    success, info_hash, error_msg = await Matcher.download(
                        {'title': title, 'link': entry['link'], 'guid': guid, 'fallback_link': entry.get('fallback_link')},
                        temp_rule,
                        task_id=task_id,
                        feed_id=db_item.feed_id if db_item else None
                    )
                    
                    if success:
                        matched_count += 1
                        event_type = "upgrade" if is_upgrade else "download"
                        item_ctx = {
                            "title": title,
                            "guid": guid,
                            "feed_id": getattr(db_item, "feed_id", None),
                            "pub_date": entry.get("pub_date"),
                        }
                        if sub.media_type == "tv":
                            ep_list = list(range(episode, end_ep + 1)) if (is_batch and end_ep) else [episode]
                            eff_season = season
                            eff_end = end_ep if (is_batch and end_ep) else None
                        else:
                            ep_list = [0]
                            eff_season = 0
                            eff_end = None
                        for _ep in ep_list:
                            await SubscriptionHistoryService.record(
                                event_type,
                                subscription=sub,
                                recognition=recognition_data,
                                item=item_ctx,
                                trigger="rss",
                                task_id=task_id,
                                matched_by=matched_by,
                                season=eff_season,
                                episode=_ep,
                                is_batch=bool(is_batch and sub.media_type == "tv"),
                                end_episode=eff_end,
                                info_hash=info_hash,
                                quality_score=current_score,
                                quality_profile_id=sub.quality_profile_id,
                                client_id=sub.target_client_id,
                                save_path=sub.save_path,
                                download_state="pushed",
                            )
                        
                        log_audit("订阅", action_log, f"订阅 '{sub.title}' 匹配并推送成功: {title} (Score: {current_score})")
                        
                        if task_id:
                            action_icon = "🔄" if is_upgrade else "📺"
                            await log_task(task_id, f"    {action_icon} [{sub.title}] → {title}")
                        
                        await notification_manager.notify_sub_matched(
                            sub=sub,
                            item=db_item 
                        )
                        
                        if sub.media_type == "tv" and sub.end_episode > 0:
                            await SubscriptionManager.check_and_complete_subscription(sub.id)

                        break
                    else:
                        logger.error(f"订阅匹配成功但推送失败: {title} - {error_msg}")
                        log_audit("订阅", "推送失败", f"订阅 '{sub.title}' 推送至客户端失败: {title}", level="ERROR")
                        if task_id:
                            await log_task(task_id, f"    ❌ [{sub.title}] 推送失败: {title} - {error_msg}", "ERROR")

                        # 记录「推送失败」事件（不改状态，仍可在历史页排查）
                        try:
                            await SubscriptionHistoryService.record(
                                "download_failed",
                                subscription=sub,
                                recognition=recognition_data,
                                item={"title": title, "guid": guid,
                                      "feed_id": getattr(db_item, "feed_id", None),
                                      "pub_date": entry.get("pub_date")},
                                trigger="rss",
                                task_id=task_id,
                                matched_by=matched_by,
                                season=(season if sub.media_type == "tv" else 0),
                                episode=(episode if sub.media_type == "tv" else 0),
                                is_batch=bool(is_batch and sub.media_type == "tv"),
                                end_episode=(end_ep if is_batch else None),
                                error_message=error_msg,
                                download_state="failed",
                            )
                        except Exception as _he:
                            logger.warning(f"[订阅历史] 失败事件写入失败: {_he}")
                        
                        from datetime import datetime
                        config = ConfigManager.get_config()
                        max_fail_count = config.get("download_max_fail_count", 3)

                        # 瞬时网络错误（连接重置/SSL/超时等）不累计失败次数、不拉黑，等下次刷新重试
                        _transient = SubscriptionMatcher._is_transient_network_error(error_msg)
                        if _transient:
                            logger.info(f"🌐 瞬时报错，跳过失败累计: {title} - {error_msg}")
                            if task_id:
                                await log_task(task_id, f"    🌐 [{sub.title}] 瞬时报错，下次重试: {title}")
                        else:
                            async with db.session_scope():
                                existing = await RssManager.get_fail_history(guid, None)
                                if existing:
                                    existing.fail_count += 1
                                    existing.fail_reason = error_msg
                                    existing.updated_at = datetime.now()
                                    await db.save(existing)

                                    if existing.fail_count >= max_fail_count:
                                        from models import Blacklist
                                        bl_entry = Blacklist(
                                            guid=guid,
                                            title=title,
                                            reason=f"download_failed_{existing.fail_count}_times: {error_msg}"
                                        )
                                        await db.save(bl_entry)
                                        logger.info(f"🚫 资源 {title} 失败 {existing.fail_count} 次，已加入黑名单")
                                        if task_id:
                                            await log_task(task_id, f"    🚫 [{sub.title}] 失败 {existing.fail_count} 次，已拉黑: {title} - {error_msg}")
                                else:
                                    fail_history = DownloadHistory(
                                        guid=guid,
                                        title=title,
                                        feed_id=db_item.feed_id if db_item else None,
                                        state="Failed",
                                        fail_count=1,
                                        fail_reason=error_msg
                                    )
                                    await RssManager.add_history(fail_history)
                                    logger.info(f"❌ 下载失败 (1/{max_fail_count}): {title} - {error_msg}")
                                    if task_id:
                                        await log_task(task_id, f"    ❌ [{sub.title}] 下载失败 (1/{max_fail_count}): {title} - {error_msg}")
        
        if task_id and skipped_count > 0:
            await log_task(task_id, f"    ⏩ 跳过 {skipped_count} 个已下载/黑名单订阅资源")
            
        return matched_count

import asyncio
import feedparser
import logging
import requests
import httpx
import time
import uuid
from datetime import datetime
from typing import List, Dict, Tuple, Any
from sqlmodel import select, delete
from database import db
from models import Feed, FeedItem, Rule, DownloadHistory, Blacklist, SubscriptionEpisodeState
from rss_core.manager import RssManager
from rss_core.subscription_manager import SubscriptionManager
from rss_core.subscription_matcher import SubscriptionMatcher
from rss_core.field_match import check_conditions
from .matcher import Matcher
from logger import log_audit
from notification import notification_manager
from task_history import start_task, log_task, finish_task

logger = logging.getLogger("RssScheduler")

_last_auto_clear_time = 0

def normalize_guid(guid: str) -> str:
    """如果 GUID 过长（超过 500 字符），则使用 MD5 摘要以避免数据库索引溢出"""
    if not guid:
        return ""
    if len(guid) > 500:
        import hashlib
        return hashlib.md5(guid.encode()).hexdigest()
    return guid


# 下载规则的识别字段条件（键为 Rule.filter_*，值为识别字段名，与 field_match 对齐）
RULE_FIELD_MAP = {
    "filter_res": "resolution",
    "filter_team": "team",
    "filter_source": "source",
    "filter_codec": "video_encode",
    "filter_audio": "audio_encode",
    "filter_sub": "subtitle",
    "filter_effect": "video_effect",
    "filter_platform": "platform",
}


def rule_field_conditions(rule) -> Dict[str, Any]:
    """提取规则里填写的识别字段条件；全部留空返回 {}。"""
    return {
        field: getattr(rule, key)
        for key, field in RULE_FIELD_MAP.items()
        if getattr(rule, key)
    }

async def clear_rss_cache() -> int:
    """清空 RSS 订阅项缓存 (FeedItem)，返回删除条数。作为独立定时任务由调度器触发。"""
    async with db.session_scope() as session:
        logger.info("Scheduler: 定时清空 RSS 订阅项缓存...")
        result = await session.execute(delete(FeedItem))
        await session.commit()
        deleted = result.rowcount or 0
    logger.info(f"Scheduler: RSS 缓存清空完成，共删除 {deleted} 条")
    return deleted

async def refresh_all_feeds():
    from config_manager import ConfigManager
    config = ConfigManager.get_config()

    logger.info("Scheduler: 开始 RSS 刷新任务...")
    
    task_id = f"rss_{uuid.uuid4().hex[:8]}"
    await start_task(task_id, "RSS", "RSS 全量刷新")
    await log_task(task_id, "🚀 开始执行 RSS 全量刷新")
    
    feeds = await RssManager.get_feeds()
    active_feeds = [f for f in feeds if f.enabled]
    if not active_feeds:
        logger.info("Scheduler: 没有启用的订阅源。")
        await log_task(task_id, "⚠️ 没有启用的订阅源")
        await finish_task(task_id, "completed", 0)
        return

    await log_task(task_id, f"📋 共 {len(active_feeds)} 个活跃订阅源")

    subscriptions = await SubscriptionManager.get_subscriptions(enabled_only=True)

    # AniBT 季度目录缓存（组号跨季自动回卷 + year 填充用）：本次刷新只拉/读一次
    anibt_catalog = {}
    if any(getattr(f, 'provider', 'generic') == 'anibt' for f in active_feeds):
        from anibt import ensure_catalog
        anibt_catalog = await ensure_catalog()

    total_new_items = 0
    total_matched = 0
    # [Fix] 3. 循环处理：每一步操作（保存、识别、匹配）内部均有独立事务管理，不再包裹大 session
    for feed in active_feeds:
        try:
            feed_name = feed.title or feed.url
            logger.debug(f"正在刷新: {feed_name}")
            
            # AniBT 站点源走独立 anibt 代理开关，其余普通 RSS 走 rss 开关
            _url_lower = (getattr(feed, "url", "") or "").lower()
            _is_anibt_feed = (
                getattr(feed, "provider", "generic") == "anibt"
                or "/rss/anime.xml" in _url_lower
                or "/rss/magnets.xml" in _url_lower
            )
            proxy = ConfigManager.get_proxy("anibt" if _is_anibt_feed else "rss")
            proxy_log = f" (使用代理: {proxy})" if proxy else ""
            await log_task(task_id, f"🔄 刷新: {feed_name}{proxy_log}")
            
            from anibt import resolve_feed_url, parse_entries as parse_anibt_entries, PROVIDER as ANIBT_PROVIDER

            feed_url = resolve_feed_url(feed) or feed.url
            async with httpx.AsyncClient(proxy=proxy, timeout=30.0, follow_redirects=True) as client:
                resp = await client.get(feed_url)
                resp.raise_for_status()
                content = resp.content

            if getattr(feed, 'provider', 'generic') == ANIBT_PROVIDER:
                # AniBT 站点源：结构化标签解析（含 site_facts），不经过 feedparser
                raw_entries = await parse_anibt_entries(content, catalog=anibt_catalog)
                raw_count = len(raw_entries)
                entries = []
                filtered_count = 0
                for raw in raw_entries:
                    if not Matcher.check_match(
                        raw['title'],
                        feed.include_keywords,
                        feed.exclude_keywords,
                        False
                    ):
                        filtered_count += 1
                        continue
                    entries.append(raw)
            else:
                parsed_feed = feedparser.parse(content)

                entries = []
                filtered_count = 0
                raw_count = len(parsed_feed.entries)

                for entry in parsed_feed.entries:
                    item_title = entry.get('title', 'No Title')

                    if not Matcher.check_match(
                        item_title, 
                        feed.include_keywords, 
                        feed.exclude_keywords, 
                        False
                    ):
                        filtered_count += 1
                        continue

                    link = entry.get('link', '')
                    for enc in entry.get('enclosures', []):
                        if enc.get('href'):
                            link = enc.get('href')
                            break
                    
                    raw_guid = entry.get('id', link)
                    fallback_link = None
                    if raw_guid and raw_guid.startswith('http') and '.torrent' in raw_guid:
                        fallback_link = raw_guid
                    
                    entries.append({
                        'title': item_title,
                        'link': link,
                        'fallback_link': fallback_link,
                        'description': entry.get('summary', entry.get('description', '')),
                        'guid': normalize_guid(raw_guid),
                        'pub_date': entry.get('published', entry.get('updated', ''))
                    })
            
            await RssManager.save_feed_items(feed.id, entries)
            total_new_items += len(entries)
            
            info_msg = f"  📥 发现 {len(entries)} 条可用资源"
            if filtered_count > 0:
                info_msg += f" (过滤了 {filtered_count} 条)"
            await log_task(task_id, info_msg)
            
            recog_count = await SubscriptionMatcher.recognize_items(entries, task_id=task_id)
            if recog_count > 0:
                await log_task(task_id, f"  🧠 智能识别: 成功识别 {recog_count} 个新项目")
            
            sub_count = 0
            if subscriptions and getattr(feed, 'for_subscription', True):
                sub_count = await SubscriptionMatcher.match_and_download(entries, subscriptions, task_id)
                if sub_count > 0:
                    await log_task(task_id, f"  📬 订阅匹配: 推送 {sub_count} 条")
            elif not getattr(feed, 'for_subscription', True):
                logger.debug(f"源 {feed_name} 已禁用订阅匹配，跳过。")
            
            rule_count = 0
            if getattr(feed, 'for_rules', True):
                rule_count = await run_auto_match_for_feed(feed.id, entries, task_id)
                if rule_count > 0:
                    await log_task(task_id, f"  📋 规则匹配: 推送 {rule_count} 条")
            else:
                logger.debug(f"源 {feed_name} 已禁用规则匹配，跳过。")
            
        except Exception as e:
            logger.error(f"刷新源 {getattr(feed, 'url', None) or feed.title} 失败: {e}")
            log_audit("RSS", "刷新失败", f"源 '{feed.title or getattr(feed, 'url', None)}' 刷新出错", level="ERROR")
            await log_task(task_id, f"❌ 刷新失败: {feed.title or getattr(feed, 'url', None)}", "ERROR")

    await log_task(task_id, f"🏁 完成，共处理 {total_new_items} 个条目")
    
    # 构建统计信息
    stats = {
        "total_feeds": len(active_feeds),
        "total_items": total_new_items,
        "total_matched": total_matched
    }
    
    await finish_task(task_id, "completed", total_new_items, stats)
    log_audit("RSS", "完成", f"共处理 {total_new_items} 个条目")
    logger.info("Scheduler: RSS 刷新任务结束。")

async def run_auto_match_for_feed(feed_id: int, entries: List[Dict], task_id: str = None):
    """对单个 Feed 的当前新鲜条目运行所有规则"""
    if not entries:
        return 0

    from config_manager import ConfigManager
    config = ConfigManager.get_config()
    max_fail_count = config.get("download_max_fail_count", 3)

    async with db.session_scope():
        rules = await RssManager.get_rules()
        enabled_rules = [r for r in rules if r.enabled]
        if not enabled_rules:
            return 0

        check_list = entries
        matched_count = 0
        skipped_count = 0
        # TMDB 屏蔽列表整轮载入一次（列表为空时无额外开销）
        block_map, global_blocks = await SubscriptionMatcher.load_tmdb_block_map()
        # 档案级条件：轮内档案特征缓存（无条目用到时零开销）
        need_archive = SubscriptionMatcher.blocklist_needs_archive(block_map, global_blocks)
        archive_cache: Dict[Tuple[str, str], Dict[str, Any]] = {}
        # 是否有规则配置了识别字段条件（需要按条目读取识别字段）
        need_fields = any(rule_field_conditions(r) for r in enabled_rules)

        for entry in check_list:
            guid = entry['guid']
            entry_title = entry.get('title')

            # 一次性取条目识别字段（TMDB 屏蔽回溯与规则字段匹配共用）
            _fi = None
            _fi_meta = None
            if block_map or global_blocks or need_fields:
                _fi = await db.first(FeedItem, select(FeedItem).where(FeedItem.guid == guid))
                if _fi:
                    _fi_meta = {
                        "season": _fi.season, "episode": _fi.episode,
                        "resolution": _fi.resolution, "team": _fi.team, "source": _fi.source,
                        "video_encode": _fi.video_encode, "audio_encode": _fi.audio_encode,
                        "video_effect": _fi.video_effect, "subtitle": _fi.subtitle, "platform": _fi.platform,
                    }

            # TMDB 屏蔽回溯检查（仅 tmdb_id 存在且配置了屏蔽时适用）
            if _fi and _fi.tmdb_id and (block_map or global_blocks):
                if need_archive:
                    _fi_meta["_archive"] = await SubscriptionMatcher.resolve_archive_features(
                        str(_fi.tmdb_id), _fi.media_type, archive_cache
                    )
                _block_entry = SubscriptionMatcher.match_tmdb_block(
                    block_map, global_blocks, str(_fi.tmdb_id), _fi.media_type, _fi_meta
                )
                if _block_entry:
                    _hit_desc = SubscriptionMatcher.describe_block_hit(
                        _block_entry, _fi.tmdb_title, _fi.tmdb_id, _fi.media_type,
                        season=_fi.season, episode=_fi.episode
                    )
                    logger.info(f"TMDB屏蔽列表命中: {_hit_desc} (RSS: {entry_title})")
                    if task_id:
                        await log_task(task_id, f"🚫 TMDB屏蔽列表命中 {_hit_desc}，跳过规则匹配: {entry_title}")
                    await SubscriptionMatcher.apply_tmdb_block(
                        _block_entry, _fi_meta, guid, entry_title,
                        feed_id=feed_id, description=entry.get('description')
                    )
                    skipped_count += 1
                    continue

            is_new_for_any_rule = False
            for rule in enabled_rules:
                if await RssManager.is_downloaded(guid, title=entry_title, rule_id=rule.id):
                    continue

                is_new_for_any_rule = True
                
                if rule.target_feeds:
                    target_ids = rule.target_feeds.split(',')
                    if str(feed_id) not in target_ids:
                        continue
                
                title_ok = Matcher.check_match(entry_title, rule.must_contain, rule.must_not_contain, rule.use_regex)
                if title_ok:
                    conds = rule_field_conditions(rule)
                    if conds and _fi_meta is not None:
                        title_ok = check_conditions(conds, _fi_meta)
                    elif conds:
                        title_ok = False

                if title_ok:
                    logger.info(f"匹配成功: [{rule.name}] -> {entry_title}")
                    success, info_hash, error_msg = await Matcher.download(entry, rule, task_id=task_id, feed_id=feed_id)
                    if success:
                        matched_count += 1
                        from clients.manager import ClientManager
                        client = ClientManager.get_client(rule.target_client_id)
                        client_name = client.name if client else "未知下载客户端"
                        
                        if task_id:
                            await log_task(task_id, f"📌 [{rule.name}] → {entry_title} -> {client_name}")

                        await notification_manager.notify_rule_matched(
                            title=entry_title,
                            rule_name=rule.name,
                            client_name=client_name
                        )

                        history = DownloadHistory(
                            guid=guid,
                            title=entry_title,
                            description=entry.get('description'),
                            feed_id=feed_id,
                            rule_id=rule.id,
                            download_client_id=rule.target_client_id,
                            info_hash=info_hash,
                            state="Success"
                        )
                        await RssManager.add_history(history)
                        break
                    else:
                        existing = await RssManager.get_fail_history(guid, rule.id)
                        if existing:
                            existing.fail_count += 1
                            existing.fail_reason = error_msg
                            existing.updated_at = datetime.now()
                            await db.save(existing)
                            
                            if existing.fail_count >= max_fail_count:
                                bl_entry = Blacklist(
                                    guid=guid,
                                    title=entry_title,
                                    reason=f"download_failed_{existing.fail_count}_times: {error_msg}"
                                )
                                await db.save(bl_entry)
                                logger.info(f"🚫 资源 {entry_title} 失败 {existing.fail_count} 次，已加入黑名单")
                                if task_id:
                                    await log_task(task_id, f"    🚫 [{rule.name}] 失败 {existing.fail_count} 次，已拉黑: {entry_title} - {error_msg}")
                        else:
                            fail_history = DownloadHistory(
                                guid=guid,
                                title=entry_title,
                                description=entry.get('description'),
                                feed_id=feed_id,
                                rule_id=rule.id,
                                download_client_id=rule.target_client_id,
                                state="Failed",
                                fail_count=1,
                                fail_reason=error_msg
                            )
                            await RssManager.add_history(fail_history)
                            logger.info(f"❌ 下载失败 (1/{max_fail_count}): {entry_title} - {error_msg}")
                            if task_id:
                                await log_task(task_id, f"    ❌ [{rule.name}] 下载失败 (1/{max_fail_count}): {entry_title} - {error_msg}")
                        break
            
            if not is_new_for_any_rule:
                skipped_count += 1
        
        if task_id and skipped_count > 0:
            await log_task(task_id, f"    ⏩ 跳过 {skipped_count} 个已下载项目")
            
        return matched_count

async def check_stalled_downloads():
    """定期检查下载客户端中的死种任务，并在超时后自动清理并拉黑"""
    from config_manager import ConfigManager
    from clients.manager import ClientManager
    from rss_core.subscription_manager import SubscriptionManager
    from recognition.recognizer import MovieRecognizer
    
    config = ConfigManager.get_config()
    timeout_minutes = float(config.get("stalled_timeout_minutes", 0))
    if timeout_minutes <= 0:
        return

    task_id = f"stalled_{uuid.uuid4().hex[:8]}"
    await start_task(task_id, "死种清理", "死种超时检查")
    await log_task(task_id, f"🚀 开始检查死种下载")
    await log_task(task_id, f"⏱️ 超时阈值: {timeout_minutes} 分钟")
    await log_task(task_id, "──────────────────")
    
    logger.info(f"✨ [死种清理] 开始: 超时阈值 {timeout_minutes}m")
    
    client_configs = ClientManager.get_all_clients()
    now = time.time()
    total_stalled = 0
    
    for conf in client_configs:
        try:
            client = ClientManager.get_client(conf.get('id'))
            if not client: continue
            
            from clients.qbittorrent import QBClient
            if not isinstance(client, QBClient):
                continue
            
            torrents = await asyncio.to_thread(client.get_torrents) 
            if not torrents:
                await log_task(task_id, f"📁 {client.name}: 无任务")
                continue
            
            await log_task(task_id, f"📁 检查 {client.name}: {len(torrents)} 个任务")
            stalled_count = 0
            for t in torrents:
                name = t.get('name')
                state = t.get('state', '')
                progress = t.get('progress', 0)
                added_on = t.get('added_on', now)
                elapsed_minutes = (now - added_on) / 60
                
                if progress >= 1.0:
                    await log_task(task_id, f"  ✅ {name} (已完成 {progress*100:.0f}%)")
                    continue
                
                await log_task(task_id, f"  ⏳ {name} | 进度 {progress*100:.0f}% | 状态 {state} | 已运行 {elapsed_minutes:.0f}m")
                
                if elapsed_minutes > timeout_minutes:
                    hash_str = str(t.get('hash', '')).lower()
                    await log_task(task_id, f"💀 发现死种: {name} (已运行 {elapsed_minutes:.0f}m, 进度 {progress*100:.0f}%)")
                    
                    async with db.session_scope() as session:
                        stmt_sub_find = select(SubscriptionEpisodeState).where(SubscriptionEpisodeState.info_hash == hash_str)
                        sub_item = await db.first(SubscriptionEpisodeState, stmt_sub_find)
                        
                        final_guid = None
                        final_title = sub_item.title if sub_item else name

                        bl_entry = Blacklist(
                            info_hash=hash_str,
                            guid=final_guid,
                            title=final_title, 
                            reason=f"stalled_at_{elapsed_minutes:.1f}m"
                        )
                        await db.save(bl_entry, audit=False)
                        
                        await session.execute(delete(SubscriptionEpisodeState).where(SubscriptionEpisodeState.info_hash == hash_str))
                        
                        logger.debug(f"已将死种 '{final_title}' 移至黑名单并重置订阅状态 (Hash: {hash_str})")
                        await log_task(task_id, f"🚫 加入黑名单: {final_title} (Hash: {hash_str[:8]}...)")
                        await log_task(task_id, f"🔄 重置订阅状态: {final_title}")
                        await session.commit()

                    try:
                        await asyncio.to_thread(client.delete_torrent, hash_str, delete_files=True)
                        stalled_count += 1
                        total_stalled += 1
                        await log_task(task_id, f"🗑️ 已删除: {name}")
                    except Exception as e:
                        logger.error(f"删除死种失败: {e}")
                        await log_task(task_id, f"❌ 删除失败: {name} - {str(e)}", "ERROR")
                    
                    await notification_manager.notify_client_error(name, client.name, f"该资源被判定为死种 (超时 {elapsed_minutes:.1f}m 未完成)，已自动清理并重置订阅。")

            if stalled_count == 0:
                await log_task(task_id, f"✅ {client.name}: 未发现死种")
            else:
                await log_task(task_id, f"🗑️ {client.name}: 清理 {stalled_count} 个死种")

        except Exception as e:
            logger.error(f"检查客户端 {conf.get('name', '未知')} 失败: {e}")
            await log_task(task_id, f"❌ 检查 {conf.get('name', '未知')} 失败: {str(e)}", "ERROR")

    await log_task(task_id, "──────────────────")
    await log_task(task_id, f"🏁 死种清理完成，共清理 {total_stalled} 个")
    
    stats = {
        "total_stalled": total_stalled,
        "total_clients": len(client_configs)
    }
    
    await finish_task(task_id, "completed", total_stalled, stats)
    
    logger.info(f"✨ [死种清理] 完成: 共清理 {total_stalled} 个死种")

"""AniBT 直取补全 — 纯 BGMID 直通订阅的缺失集补全。

与 Jackett 补全（search_service.run_subscription_fill）不同：
- 不搜索、不做识别；
- 直接从「订阅所选监控源」里的 AniBT 源拼接出该番的 anime 订阅地址
  （<源地址所在主机>/rss/anime.xml?bgmId=<bangumi_id>），拉取结构化条目；
- 用站点结构化标签（site_facts）按 bgm 身份补缺、推送下载。

适用对象：tmdb_id 为空、仅以 bangumi_id 为身份的订阅（纯 BGMID 直通）。
其余订阅仍走原 Jackett 补全，互不影响。
"""
import asyncio
import logging
from typing import Any, Awaitable, Callable, Dict, List, Optional

import httpx

from anibt import build_anime_feed_url, lookup_by_bgm, parse_entries
from config_manager import ConfigManager
from database import db
from logger import log_audit
from models import Feed, Rule, Subscription
from notification import notification_manager
from rss_core.matcher import Matcher
from rss_core.subscription_manager import SubscriptionManager
from subscription_history import SubscriptionHistoryService
from task_history import log_task

logger = logging.getLogger("AniBTFill")

ProgressLogger = Callable[[Dict[str, Any]], Awaitable[None]]


def _feed_is_anibt(feed: Feed) -> bool:
    """是否可作为 AniBT 基址来源：来源类型为 anibt，或地址形如 AniBT 的 rss 路径。"""
    if getattr(feed, "provider", "generic") == "anibt":
        return True
    url = (getattr(feed, "url", "") or "").lower()
    return "/rss/anime.xml" in url or "/rss/magnets.xml" in url


async def resolve_anibt_fill_feed(sub: Subscription) -> Optional[Feed]:
    """按订阅所选「监控订阅源」挑选用于拼接的 AniBT 源。

    - sub.target_feeds 非空：只在这些源里找 AniBT 源；
    - 为空（= 监控所有）：在所有启用的源里找 AniBT 源。
    """
    from rss_core.manager import RssManager

    feeds = await RssManager.get_feeds()
    enabled = [f for f in feeds if getattr(f, "enabled", True)]
    targets = {
        t.strip()
        for t in str(getattr(sub, "target_feeds", "") or "").split(",")
        if t.strip()
    }
    candidates = [f for f in enabled if str(f.id) in targets] if targets else enabled
    for feed in candidates:
        if _feed_is_anibt(feed) and (getattr(feed, "url", "") or "").strip():
            return feed
    return None


async def run_anibt_direct_fill(
    sub: Subscription,
    logger_func: Optional[ProgressLogger] = None,
    task_id: Optional[str] = None,
) -> int:
    """按订阅的 BGM 身份从 AniBT anime 源补全缺失集，返回本次推送的条目数。"""

    async def _log(msg: str, l_type: str = "info", extra: Optional[Dict[str, Any]] = None):
        if logger_func:
            await logger_func({"type": l_type, "message": msg, **(extra or {})})
        if task_id:
            try:
                level = "ERROR" if l_type == "error" else "WARN" if l_type == "warn" else "INFO"
                await log_task(task_id, msg, level)
            except Exception:
                pass

    bgm_raw = str(getattr(sub, "bangumi_id", "") or "").strip()
    if not bgm_raw.isdigit():
        await _log("BGM 直通订阅缺少有效的 Bangumi ID，无法补全", "error")
        return 0
    bgm_id = int(bgm_raw)

    feed = await resolve_anibt_fill_feed(sub)
    if feed is None:
        await _log("未在订阅所选监控源中找到 AniBT 源，无法拼接补全地址", "warn")
        return 0

    base_url = getattr(feed, "url", "") or ""
    anime_url = build_anime_feed_url(base_url, bgm_id)

    await _log(f"AniBT 直取补全: {sub.title}（BGM: {bgm_id}）", l_type="start")
    await _log(f"补全地址: {anime_url}", l_type="info")

    proxy = ConfigManager.get_proxy("anibt")
    try:
        async with httpx.AsyncClient(proxy=proxy, timeout=30.0, follow_redirects=True) as client:
            resp = await client.get(anime_url)
            resp.raise_for_status()
            content = resp.content
    except Exception as exc:  # noqa: BLE001
        await _log(f"拉取 AniBT 补全源失败: {exc}", l_type="error")
        return 0

    catalog = None
    try:
        info = await lookup_by_bgm(bgm_id)
        if info:
            catalog = {bgm_id: info}
    except Exception:  # noqa: BLE001
        catalog = None

    try:
        entries = await parse_entries(content, catalog=catalog)
    except Exception as exc:  # noqa: BLE001
        await _log(f"解析 AniBT 补全源失败: {exc}", l_type="error")
        return 0

    if not entries:
        await _log("AniBT 补全源未返回条目", l_type="warn")
        return 0

    async def _is_completed() -> bool:
        if sub.media_type == "movie":
            return await SubscriptionManager.is_episode_downloaded(
                "", "movie", 0, 0, bgm_id=bgm_id
            )
        end_ep = int(getattr(sub, "end_episode", 0) or 0)
        if end_ep > 0:
            start_ep = int(getattr(sub, "start_episode", 1) or 1)
            season = int(sub.season or 1)
            for ep in range(start_ep, end_ep + 1):
                if not await SubscriptionManager.is_episode_downloaded(
                    "", sub.media_type, season, ep, bgm_id=bgm_id
                ):
                    return False
            return True
        return False

    async def _push(entry: Dict[str, Any], facts: Dict[str, Any], *,
                    movie: bool, season: int = 1,
                    episodes: Optional[List[int]] = None) -> bool:
        temp_rule = Rule(
            name=f"Sub:{sub.title}",
            target_client_id=sub.target_client_id,
            save_path=sub.save_path,
            category=sub.category,
            tags=getattr(sub, "tags", None),
            enabled=True,
        )
        item = {
            "title": entry.get("title"),
            "link": entry.get("link"),
            "guid": entry.get("guid"),
            "fallback_link": entry.get("fallback_link"),
        }
        success, info_hash, error_msg = await Matcher.download(
            item, temp_rule, task_id=task_id, feed_id=feed.id, facts=facts,
            proxy_service="anibt",
        )
        if not success:
            await _log(f"推送失败: {entry.get('title')} - {error_msg}", l_type="warn")
            try:
                await SubscriptionHistoryService.record(
                    "download_failed", subscription=sub, recognition=facts,
                    item={"title": entry.get("title"), "guid": entry.get("guid"), "feed_id": feed.id},
                    trigger="anibt_fill",
                    season=(0 if movie else season),
                    episode=(0 if movie else (episodes[0] if episodes else 0)),
                    error_message=error_msg, download_state="failed",
                )
            except Exception:
                pass
            return False

        title = entry.get("title")
        item_ctx = {"title": title, "guid": entry.get("guid"), "feed_id": feed.id}
        if movie:
            await SubscriptionHistoryService.record(
                "fill", subscription=sub, recognition=facts, item=item_ctx,
                trigger="anibt_fill", season=0, episode=0, info_hash=info_hash,
                client_id=sub.target_client_id, save_path=sub.save_path,
                download_state="pushed",
            )
        else:
            for ep in (episodes or []):
                await SubscriptionHistoryService.record(
                    "fill", subscription=sub, recognition=facts, item=item_ctx,
                    trigger="anibt_fill", season=season, episode=ep, info_hash=info_hash,
                    client_id=sub.target_client_id, save_path=sub.save_path,
                    download_state="pushed",
                )
        return True

    pushed = 0
    total = len(entries)
    pushed_records: list = []   # 补全逐集记录，循环结束后合并成一条通知

    for idx, entry in enumerate(entries):
        if await _is_completed():
            await _log("检测到订阅已全部补全，跳过后续条目。", l_type="info")
            break

        title = entry.get("title") or ""
        facts = entry.get("site_facts")
        if not facts:
            continue
        try:
            entry_bgm = int(facts.get("bgm_id"))
        except (TypeError, ValueError):
            continue
        if entry_bgm != bgm_id:
            continue

        await _log(title, l_type="process", extra={"index": idx, "total": total, "title": title})

        filter_ok, filter_err = SubscriptionManager.check_subscription_filter(sub, facts, title)
        if not filter_ok:
            await _log(f"过滤: {title} ({filter_err})", l_type="warn")
            continue

        if sub.media_type == "movie":
            if (facts.get("media_type") or "tv") != "movie":
                continue
            if await SubscriptionManager.is_episode_downloaded("", "movie", 0, 0, bgm_id=bgm_id):
                await _log("电影已存在，跳过", l_type="info")
                continue
            if await _push(entry, facts, movie=True):
                pushed += 1
                await _log(f"成功补全推送: {title}", l_type="hit")
                await notification_manager.notify_sub_matched(sub=sub, item=facts)
                if await _is_completed():
                    break
            await asyncio.sleep(0.05)
            continue

        # ---- 剧集 ----
        season_raw = facts.get("season")
        season = int(season_raw) if season_raw is not None else 1
        if sub.season not in (0, season):
            await _log(f"季度不匹配 (S{season})，跳过", l_type="info")
            continue

        ep_raw = str(facts.get("episode") or "").strip()
        if not ep_raw:
            await _log("未识别到集号，跳过", l_type="info")
            continue
        if "-" in ep_raw:
            try:
                ep_start, ep_end = int(ep_raw.split("-")[0]), int(ep_raw.split("-")[1])
            except (ValueError, IndexError):
                await _log(f"集数解析失败，跳过: {title}", l_type="warn")
                continue
            episodes = list(range(ep_start, ep_end + 1))
            is_batch = True
        else:
            try:
                episodes = [int(ep_raw)]
            except ValueError:
                await _log(f"集数解析失败，跳过: {title}", l_type="warn")
                continue
            is_batch = False

        start_ep = int(getattr(sub, "start_episode", 0) or 0)
        end_ep = int(getattr(sub, "end_episode", 0) or 0)
        if is_batch:
            if start_ep > 0 and episodes[-1] < start_ep:
                await _log("合集范围早于订阅起始集数，跳过", l_type="info")
                continue
            if end_ep > 0 and episodes[0] > end_ep:
                await _log("合集范围晚于订阅结束集数，跳过", l_type="info")
                continue
        else:
            if start_ep > 0 and episodes[0] < start_ep:
                await _log(f"早于起始集数 (E{episodes[0]})，跳过", l_type="info")
                continue
            if end_ep > 0 and episodes[0] > end_ep:
                await _log(f"晚于结束集数 (E{episodes[0]})，跳过", l_type="info")
                continue

        missing = [
            ep for ep in episodes
            if not await SubscriptionManager.is_episode_downloaded(
                "", sub.media_type, season, ep, bgm_id=bgm_id
            )
        ]
        if not missing:
            ep_label = f"{episodes[0]}-{episodes[-1]}" if is_batch else str(episodes[0])
            await _log(f"集数已存在 (S{season}E{ep_label})，跳过", l_type="info")
            continue

        if await _push(entry, facts, movie=False, season=season, episodes=episodes):
            pushed += 1
            await _log(f"成功补全推送: {title}", l_type="hit")
            # [Notify] 先累积，循环结束后合并成一条汇总通知（避免逐集刷屏）
            pushed_records.append({
                "season": season or 1,
                "episodes": list(episodes),
                "resolution": facts.get("resolution") or "",
                "team": facts.get("team") or "",
                "title": title,
            })
            if await _is_completed():
                await _log("补全圆满结束。", l_type="finish")
                break

        await asyncio.sleep(0.05)

    await _log(f"任务完成，共推送 {pushed} 个集数", l_type="finish", extra={"pushed": pushed})

    # 批量补全汇总通知：一次任务只发一条，避免逐集刷屏
    if pushed_records:
        try:
            await notification_manager.notify_sub_fill_summary(sub=sub, records=pushed_records)
        except Exception as e:
            logger.warning(f"[AniBTFill] 补全汇总通知发送失败 ({sub.title}): {e}")

    if await _is_completed():
        log_audit("订阅", "自动完结", f"检测到订阅 '{sub.title}' 已全部完成，自动清理任务")
        await notification_manager.notify_sub_completed(sub)
        async with db.session_scope():
            await db.delete(sub)

    return pushed

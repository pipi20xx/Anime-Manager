"""推送成功后写表门面（由订阅源开关 parse_torrent_manifest 控制）。"""
import logging
import os
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

from .parser import parse_torrent
from .store import TorrentManifestStore
from . import facts as manifest_facts


def _auto_fill_file_episodes(files: List[Dict[str, Any]], facts: Optional[Dict[str, Any]]) -> None:
    """推送写清单时自动把每个视频文件的集号解析出来存进 files[].episode。

    - 单集种子：只有一个视频文件时，直接写 facts.episode（权威值）；
    - 合集：按文件名解析集号，且必须落在 [episode, end_episode] 内；
    - 手改/已指定的文件（已有 episode）不覆盖；对不上区间/解析不到则留空，交回整理侧回退。
    """
    if not files or not facts:
        return
    try:
        from recognition_engine.tag_extractor import TagExtractor
    except Exception:  # noqa: BLE001
        return

    is_batch = bool(facts.get("is_batch"))
    begin = manifest_facts._int_or_none(facts.get("episode"))
    end = manifest_facts._int_or_none(facts.get("end_episode"))
    videos = [f for f in files if f.get("kind") == "video"]

    if not is_batch:
        # 单集：仅当只有一个视频文件时按 facts.episode 填，避免多视频（花絮等）被误标同一集
        if len(videos) == 1 and begin is not None and videos[0].get("episode") is None and not videos[0].get("skip"):
            videos[0]["episode"] = int(begin)
        return

    def _parse(file_entry: Dict[str, Any]) -> Optional[int]:
        try:
            name = os.path.basename(str(file_entry.get("rel_path") or ""))
            guess = TagExtractor._extract_tail_episode(name)
            return int(guess) if guess is not None else None
        except Exception:  # noqa: BLE001
            return None

    # 优先「自动顺序对齐」：所有视频都能解析、且是连续序列时，把序列整体映射到合集区间。
    # 例：标题区间 17-35，文件名解析为 1..19（连续、数量 19）→ 整体 +16 → 17..35。
    if begin is not None and end is not None and videos:
        auto_ok = True
        guesses: List[int] = []
        for file_entry in videos:
            if file_entry.get("episode") is not None or file_entry.get("skip"):
                auto_ok = False
                break
            guess = _parse(file_entry)
            if guess is None:
                auto_ok = False
                break
            guesses.append(guess)
        if auto_ok and guesses:
            lo, hi = min(guesses), max(guesses)
            if hi - lo + 1 == len(guesses):
                shift = begin - lo
                for file_entry, guess in zip(videos, guesses):
                    file_entry["episode"] = guess + shift
                return

    # 退而求其次：逐个文件按文件名解析，只填落在区间内的
    for file_entry in videos:
        if file_entry.get("episode") is not None or file_entry.get("skip"):
            continue
        guess = _parse(file_entry)
        if guess is None:
            continue
        if begin is not None and end is not None and not (begin <= guess <= end):
            continue  # 与合集区间不符，留空（整理侧会回退，或由用户偏移/手改指定）
        file_entry["episode"] = guess


def _apply_file_overrides(files: List[Dict[str, Any]], overrides: Optional[List[Dict[str, Any]]]) -> None:
    """把「单文件集号/跳过」覆盖合并进清单文件条目（按相对路径，兜底按文件名）。

    写入后整理侧 resolve 会优先使用文件自带的 episode/skip，越过文件名猜测。
    """
    if not overrides or not files:
        return
    by_rel: Dict[str, Dict[str, Any]] = {}
    by_base: Dict[str, Dict[str, Any]] = {}
    for item in overrides:
        rel = str(item.get("rel_path") or "").replace("\\", "/").strip()
        if not rel:
            continue
        by_rel[rel] = item
        by_base[os.path.basename(rel)] = item
    for file_entry in files:
        rel = str(file_entry.get("rel_path") or "").replace("\\", "/")
        override = by_rel.get(rel) or by_base.get(os.path.basename(rel))
        if not override:
            continue
        episode = override.get("episode")
        if episode is not None:
            try:
                file_entry["episode"] = int(episode)
            except (TypeError, ValueError):
                pass
        if override.get("skip"):
            file_entry["skip"] = True


class TorrentManifestWriter:
    @staticmethod
    async def write_from_push(
        *,
        torrent_content: Optional[bytes],
        info_hash: Optional[str],
        save_path: Optional[str],
        client_id: Optional[str] = None,
        title: Optional[str] = None,
        guid: Optional[str] = None,
        feed_id: Optional[int] = None,
        facts: Optional[Dict[str, Any]] = None,
        task_id: Optional[str] = None,
        force: bool = False,
        file_overrides: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        """RSS 推送成功后调用；磁力链（无字节）或开关关闭时静默跳过。

        任何失败只记日志，绝不影响下载主流程。task_id 提供时同步写入任务日志，
        便于在任务中心直接看到「为什么没写/写了什么」。

        force=True：无条件写入（用于「一次性下载」这类没有订阅源开关的场景）。
        """

        async def _task_log(message: str, level: str = "INFO") -> None:
            if not task_id:
                return
            try:
                from task_history import log_task
                await log_task(task_id, message, level)
            except Exception:  # noqa: BLE001
                pass

        if not torrent_content or not info_hash:
            await _task_log(f"🧩 种子清单: 磁力链/无种子字节，跳过写入清单库: {title}", "INFO")
            return  # 磁力链 / 无哈希：不写表
        if feed_id is None and not force:
            await _task_log(f"🧩 种子清单: 缺少订阅源 ID，跳过写入: {title}", "WARN")
            return

        try:
            from models import Feed, FeedItem
            from sqlmodel import select
            from database import db

            feed = None
            if feed_id is not None:
                async with db.session_scope():
                    feed = await db.get(Feed, feed_id)
            if not force and (not feed or not getattr(feed, "parse_torrent_manifest", False)):
                await _task_log(f"🧩 种子清单: 订阅源未开启「种子清单复用」，跳过: {title}", "INFO")
                return

            doc = parse_torrent(torrent_content)
            if doc is None:
                await _task_log(f"🧩 种子清单: .torrent 解析失败，跳过: {title}", "WARN")
                return

            _apply_file_overrides(doc.files, file_overrides)

            norm_facts = manifest_facts.normalize_facts(facts)
            if norm_facts is None and guid:
                async with db.session_scope():
                    item = await db.first(
                        FeedItem, select(FeedItem).where(FeedItem.guid == guid)
                    )
                if item:
                    norm_facts = manifest_facts.facts_from_feed_item(item)

            if norm_facts is None:
                await _task_log(f"🧩 种子清单: 未找到冻结识别事实，仅写文件清单: {title}", "WARN")

            # 自动解析每个视频文件的集号并填充（手改过的保留，不覆盖）
            _auto_fill_file_episodes(doc.files, norm_facts)

            await TorrentManifestStore.upsert(
                info_hash=doc.info_hash.lower(),
                root_name=doc.root_name,
                single_file=doc.single_file,
                files=doc.files,
                facts=norm_facts,
                save_path=save_path,
                client_id=client_id,
                title=title,
                guid=guid,
            )
            logger.info(
                f"[torrent_manifest] 已写入清单: {title} (hash={doc.info_hash}) 文件数={len(doc.files)}"
            )
            await _task_log(
                f"🧩 种子清单: 已写入 {doc.info_hash}，{len(doc.files)} 个文件（根目录: {doc.root_name}）",
                "INFO",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[torrent_manifest] 写清单失败（忽略）: {exc}")
            await _task_log(f"🧩 种子清单: 写清单失败（已忽略，不影响下载）: {exc}", "WARN")

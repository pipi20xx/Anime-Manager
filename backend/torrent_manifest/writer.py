"""推送成功后写表门面（由订阅源开关 parse_torrent_manifest 控制）。"""
import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

from .parser import parse_torrent
from .store import TorrentManifestStore
from . import facts as manifest_facts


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

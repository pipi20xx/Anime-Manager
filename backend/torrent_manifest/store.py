"""torrent_manifest 的数据库读写。"""
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from database import db
from models import TorrentManifest

logger = logging.getLogger(__name__)


class TorrentManifestStore:
    @staticmethod
    async def upsert(
        info_hash: str,
        root_name: Optional[str],
        single_file: bool,
        files: List[Dict[str, Any]],
        facts: Optional[Dict[str, Any]],
        save_path: Optional[str],
        client_id: Optional[str],
        title: Optional[str],
        guid: Optional[str],
    ) -> None:
        async with db.session_scope():
            row = await db.get(TorrentManifest, info_hash)
            if row is None:
                row = TorrentManifest(info_hash=info_hash)
            row.root_name = root_name
            row.single_file = single_file
            row.files = files
            row.facts = facts
            row.save_path = save_path
            row.client_id = client_id
            row.title = title
            row.guid = guid
            row.state = "ready"
            row.updated_at = datetime.now()
            await db.save(row, audit=False)

    @staticmethod
    async def find_by_infohash(info_hash: Optional[str]) -> Optional[TorrentManifest]:
        if not info_hash:
            return None
        async with db.session_scope():
            return await db.get(TorrentManifest, str(info_hash).lower())

    @staticmethod
    def _norm(path: Optional[str]) -> str:
        if not path:
            return ""
        return os.path.normpath(os.path.abspath(path)).replace("\\", "/")

    @staticmethod
    async def find_by_path(
        v_path: str, extra_info_hash: Optional[str] = None
    ) -> Optional[Tuple[TorrentManifest, str]]:
        """返回 (命中的清单行, 命中方式)；命中方式为 info_hash / save_path / basename，未命中返回 None。

        优先级：info_hash 精确 → save_path + 相对路径精确 → basename 唯一兜底。
        """
        row = await TorrentManifestStore.find_by_infohash(extra_info_hash)
        if row is not None:
            return row, "info_hash"

        v_norm = TorrentManifestStore._norm(v_path)
        if not v_norm:
            return None

        async with db.session_scope():
            rows = await db.all(TorrentManifest)

        for candidate in rows:
            files = candidate.files or []
            if not files:
                continue
            rels = [str(f.get("rel_path") or "").replace("\\", "/") for f in files]
            rels = [r for r in rels if r]

            # 方式一：save_path 前缀 + 相对路径精确相等
            sp = TorrentManifestStore._norm(candidate.save_path)
            if sp:
                try:
                    rel = os.path.relpath(v_norm, sp).replace("\\", "/")
                except ValueError:
                    rel = ""
                if rel and not rel.startswith("..") and rel in rels:
                    return candidate, "save_path"

            # 方式二：整理源目录可能就是种子根目录，按文件 basename 唯一匹配兜底
            base = os.path.basename(v_norm)
            matched = [candidate for r in rels if os.path.basename(r) == base]
            if len(matched) == 1:
                return candidate, "basename"

        return None

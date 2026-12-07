"""torrent_manifest 的数据库读写。"""
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from database import db
from models import TorrentManifest

logger = logging.getLogger(__name__)


def _file_size(file_entry: Dict[str, Any]) -> int:
    try:
        return int(file_entry.get("size") or 0)
    except (TypeError, ValueError):
        return 0


def _identity_key(facts: Optional[Dict[str, Any]]) -> Tuple:
    """同一身份 = (tmdb_id 或 bgm_id) + season + episode 区间一致；facts 缺失视为一个独立身份。"""
    if not facts:
        return ("", None, None, None)
    return (
        str(facts.get("tmdb_id") or facts.get("bgm_id") or ""),
        facts.get("season"),
        facts.get("episode"),
        facts.get("end_episode"),
    )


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
        v_path: str,
        extra_info_hash: Optional[str] = None,
        v_size: Optional[int] = None,
    ) -> Optional[Tuple[TorrentManifest, str]]:
        """返回 (命中的清单行, 命中方式)；未命中返回 None。

        命中方式：info_hash / save_path / basename_size / basename。
        优先级：info_hash 精确 → save_path+相对路径精确（有大小则校验）→
        文件名兜底（有大小则校验，多候选时要求身份共识，歧义放弃）。
        """
        row = await TorrentManifestStore.find_by_infohash(extra_info_hash)
        if row is not None:
            return row, "info_hash"

        v_norm = TorrentManifestStore._norm(v_path)
        if not v_norm:
            return None

        async with db.session_scope():
            rows = await db.all(TorrentManifest)

        base = os.path.basename(v_norm)
        base_candidates: List[Tuple[TorrentManifest, Dict[str, Any]]] = []

        for candidate in rows:
            files = candidate.files or []

            # 方式一：save_path 前缀 + 相对路径精确相等（有大小则同时校验）
            sp = TorrentManifestStore._norm(candidate.save_path)
            if sp:
                try:
                    rel = os.path.relpath(v_norm, sp).replace("\\", "/")
                except ValueError:
                    rel = ""
                if rel and not rel.startswith(".."):
                    for file_entry in files:
                        f_rel = str(file_entry.get("rel_path") or "").replace("\\", "/")
                        if f_rel == rel and (v_size is None or _file_size(file_entry) == v_size):
                            return candidate, "save_path"

            # 方式二：文件名兜底候选收集（有大小则同时校验）
            for file_entry in files:
                f_rel = str(file_entry.get("rel_path") or "").replace("\\", "/")
                if os.path.basename(f_rel) == base:
                    if v_size is None or _file_size(file_entry) == v_size:
                        base_candidates.append((candidate, file_entry))

        if not base_candidates:
            return None

        # 身份共识：所有候选必须指向同一个 tmdb_id+season+episode，否则判歧义放弃
        identities: Dict[Tuple, TorrentManifest] = {}
        for candidate, _file_entry in base_candidates:
            identities.setdefault(_identity_key(candidate.facts), candidate)

        if len(identities) == 1:
            method = "basename_size" if v_size is not None else "basename"
            return next(iter(identities.values())), method

        logger.warning(
            f"[torrent_manifest] 文件名命中多个不同番剧，判为歧义放弃复用: {v_path} "
            f"(候选身份数={len(identities)})"
        )
        return None

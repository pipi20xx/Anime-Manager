"""下载 .torrent 并解析为文件清单。

文件清单与「种子清单模式」写入的是同一份解析结果，保证预览所见即清单所写。
与 AniBT 无关：直接使用全局 torrent_manifest.parser，不 import anibt。
"""
import logging
import os
from typing import Any, Dict, List

import httpx

from config_manager import ConfigManager
from torrent_manifest.parser import parse_torrent

logger = logging.getLogger(__name__)

_MAX_BYTES = 10 * 1024 * 1024


def _fill_episode_guess(files: List[Dict[str, Any]]) -> None:
    """给视频文件预填一个「猜的集号」（与整理侧解析逻辑一致，供前端可编辑）。"""
    try:
        from recognition_engine.tag_extractor import TagExtractor
    except Exception:  # noqa: BLE001
        return

    for file_entry in files:
        if file_entry.get("kind") != "video":
            continue
        try:
            name = os.path.basename(str(file_entry.get("rel_path") or ""))
            guess = TagExtractor._extract_tail_episode(name)
            file_entry["episode_guess"] = int(guess) if guess is not None else None
        except Exception:  # noqa: BLE001
            file_entry["episode_guess"] = None


async def expand_torrent(link: str) -> Dict[str, Any]:
    """下载并解析 .torrent，返回文件清单 DTO。解析失败抛 ValueError。"""
    if not link:
        raise ValueError("缺少种子链接")
    if str(link).startswith("magnet:"):
        raise ValueError("磁力链无法解析文件清单")

    proxy = ConfigManager.get_proxy("rss")
    async with httpx.AsyncClient(proxy=proxy, timeout=30.0, follow_redirects=True) as client:
        resp = await client.get(link)
        resp.raise_for_status()
        content = resp.content

    if not content:
        raise ValueError("种子内容为空")
    if len(content) > _MAX_BYTES:
        raise ValueError("种子体积异常，已拒绝解析")

    doc = parse_torrent(content)
    if doc is None:
        raise ValueError("种子解析失败，可能不是有效的 .torrent")

    files = doc.files or []
    _fill_episode_guess(files)
    return {
        "info_hash": doc.info_hash,
        "root_name": doc.root_name,
        "single_file": doc.single_file,
        "files": files,
        "video_count": sum(1 for f in files if f.get("kind") == "video"),
        "subtitle_count": sum(1 for f in files if f.get("kind") == "subtitle"),
        "total_size": sum(int(f.get("size") or 0) for f in files),
    }

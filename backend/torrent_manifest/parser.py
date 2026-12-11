"""解析 .torrent 字节，产出与 qB 无关的文件清单。

只做纯函数式解析：不碰数据库、不碰识别、不依赖下载客户端。
"""
import hashlib
import logging
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

VIDEO_EXTS = {
    ".mkv", ".mp4", ".avi", ".ts", ".m2ts", ".mov",
    ".wmv", ".flv", ".rmvb", ".webm", ".mpg", ".mpeg",
}
SUBTITLE_EXTS = {".ass", ".ssa", ".srt", ".sub", ".idx", ".sup", ".vtt"}
FONT_EXTS = {".ttf", ".ttc", ".otf", ".fon", ".ttx"}


@dataclass
class ManifestDoc:
    info_hash: str
    root_name: str
    single_file: bool
    files: List[Dict[str, Any]] = field(default_factory=list)


def _decode(value: Any, encoding: str = "utf-8") -> str:
    if isinstance(value, bytes):
        try:
            return value.decode(encoding)
        except (UnicodeDecodeError, AttributeError):
            return value.decode(encoding, errors="replace")
    return str(value or "")


def _file_kind(name: str) -> str:
    ext = os.path.splitext(name)[1].lower()
    if ext in VIDEO_EXTS:
        return "video"
    if ext in SUBTITLE_EXTS:
        return "subtitle"
    if ext in FONT_EXTS:
        return "font"
    return "other"


def _compute_infohash(info_dict: Dict) -> str:
    import bencodepy
    return hashlib.sha1(bencodepy.encode(info_dict)).hexdigest().lower()


def parse_torrent(content: bytes) -> Optional[ManifestDoc]:
    """解析 .torrent 字节为清单文档；任何异常返回 None（调用方忽略并继续）。"""
    if not content:
        return None
    try:
        import bencodepy
        decoded = bencodepy.decode(content)
        info = decoded.get(b"info") if isinstance(decoded, dict) else None
        if not isinstance(info, dict):
            return None

        info_hash = _compute_infohash(info)
        root_name = _decode(info.get(b"name") or info.get(b"name.utf-8")) or "unknown"

        files: List[Dict[str, Any]] = []
        single_file = False

        if b"files" in info:
            raw_files = info.get(b"files") or []
            for raw in raw_files:
                if not isinstance(raw, dict):
                    continue
                path_parts = raw.get(b"path") or raw.get(b"path.utf-8")
                if not path_parts:
                    continue
                parts = [_decode(p) for p in path_parts]
                parts = [p for p in parts if p]
                if not parts:
                    continue
                basename = parts[-1]
                # 多数种子的 files[].path 首元素就是根目录名，避免重复拼接
                rel_path = "/".join(parts) if parts[0] == root_name else "/".join([root_name] + parts)
                length = int(raw.get(b"length") or 0)
                files.append({
                    "rel_path": rel_path,
                    "size": length,
                    "ext": os.path.splitext(basename)[1].lower(),
                    "kind": _file_kind(basename),
                })
        else:
            single_file = True
            length = int(info.get(b"length") or 0)
            files.append({
                "rel_path": root_name,
                "size": length,
                "ext": os.path.splitext(root_name)[1].lower(),
                "kind": _file_kind(root_name),
            })

        if not files:
            return None
        return ManifestDoc(
            info_hash=info_hash,
            root_name=root_name,
            single_file=single_file,
            files=files,
        )
    except Exception as exc:  # noqa: BLE001 —— 坏种子只影响清单，不阻塞下载主流程
        logger.warning(f"[torrent_manifest] 解析 .torrent 失败（忽略）: {exc}")
        return None

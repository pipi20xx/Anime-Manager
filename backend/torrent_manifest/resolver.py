"""整理侧查表门面（由整理任务开关 use_recognized_manifest 控制）。"""
import logging
import os
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

from .store import TorrentManifestStore
from . import facts as manifest_facts

METHOD_LABELS = {
    "info_hash": "info_hash",
    "save_path": "保存路径",
    "basename_size": "文件名+大小兜底",
    "basename": "文件名兜底",
}


class TorrentManifestResolver:
    @staticmethod
    async def resolve(
        v_path: str,
        task: Dict[str, Any],
        v_size: Optional[int] = None,
    ) -> Optional[Tuple[Dict[str, Any], List[str]]]:
        """命中返回 (result_data, logs)；开关关/未命中/异常返回 None（调用方回退原识别）。

        v_size: 文件实际字节数（调用方已按 local/CD2 取好）；为 None 时本地再尝试一次 stat，
        仍取不到则跳过大小校验（退化为文件名兜底）。
        """
        if not task or not task.get("use_recognized_manifest"):
            return None
        try:
            info_hash = task.get("info_hash") or task.get("download_info_hash")

            if v_size is None:
                try:
                    if os.path.exists(v_path):
                        v_size = os.path.getsize(v_path)
                except OSError:
                    v_size = None

            found = await TorrentManifestStore.find_by_path(
                v_path, extra_info_hash=info_hash, v_size=v_size
            )
            if not found and task.get("source_via") == "cd2" and v_size is not None:
                # CD2 云端 size 与本地/种子声明字节数存在历史性偏差（项目内已知），
                # 精确大小匹配失败时退回到「文件名兜底」，避免 CD2 源彻底失去复用能力
                found = await TorrentManifestStore.find_by_path(
                    v_path, extra_info_hash=info_hash, v_size=None
                )
            if not found:
                return None

            row, method = found
            if row is None or not row.facts:
                return None

            facts = row.facts
            filename = os.path.basename(v_path)
            episode = manifest_facts.resolve_episode(filename, facts)
            if episode is None:
                return None

            method_label = METHOD_LABELS.get(method, method)
            final = manifest_facts.to_final_result(facts, episode, filename, v_path)
            result_data = {
                "success": True,
                "final_result": final,
                "raw_meta": {},
                "tmdb_match": {},
                # 供整理日志展示「以什么方式命中」，方便后续优化
                "_manifest_match_method": method_label,
            }
            logs = [
                f"[torrent_manifest] 命中种子清单（{method_label}）: {filename} → "
                f"S{facts.get('season')}E{episode}"
            ]
            return result_data, logs
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[torrent_manifest] 查表异常（回退原识别）: {exc}")
            return None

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


def _find_file_entry(files: Optional[List[Dict[str, Any]]], v_path: str) -> Optional[Dict[str, Any]]:
    """按磁盘路径在清单文件条目里定位对应文件（相对路径后缀优先，兜底同名文件）。"""
    if not files:
        return None
    norm = (v_path or "").replace("\\", "/")
    filename = os.path.basename(norm)
    for file_entry in files:
        rel = str(file_entry.get("rel_path") or "").replace("\\", "/")
        if rel and (norm == rel or norm.endswith("/" + rel)):
            return file_entry
    for file_entry in files:
        rel = str(file_entry.get("rel_path") or "").replace("\\", "/")
        if os.path.basename(rel) == filename:
            return file_entry
    return None


class TorrentManifestResolver:
    @staticmethod
    async def resolve(
        v_path: str,
        task: Dict[str, Any],
        v_size: Optional[int] = None,
        all_render: Optional[List[str]] = None,
        api_key: Optional[str] = None,
    ) -> Optional[Tuple[Dict[str, Any], List[str]]]:
        """命中返回 (result_data, logs)；开关关/未命中/异常返回 None（调用方回退原识别）。

        v_size: 文件实际字节数（调用方已按 local/CD2 取好）；为 None 时本地再尝试一次 stat，
        仍取不到则跳过大小校验（退化为文件名兜底）。
        all_render / api_key: 项目渲染词（含远程+分季规则）与 TMDB key；传入后清单结果也会
        像常规识别一样套用渲染词，保证「替换词改 processed_name / 修正季集号」等效果一致。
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

            # 优先使用「单文件手动集号 / 跳过」（合集人工指定），否则回退文件名解析
            file_entry = _find_file_entry(row.files, v_path)
            if file_entry and file_entry.get("skip"):
                return (
                    {"_manifest_skip": True, "final_result": {}, "raw_meta": {}, "tmdb_match": {}},
                    [f"[torrent_manifest] 清单标记跳过: {filename}"],
                )
            manual_episode = file_entry.get("episode") if file_entry else None
            if manual_episode is not None:
                try:
                    episode = int(manual_episode)
                except (TypeError, ValueError):
                    episode = manifest_facts.resolve_episode(filename, facts)
            else:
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
            # 清单直通只套用渲染词里的「纯文本替换」来美化 processed_name；
            # 季/集号、身份等一律以冻结事实为准，不执行偏移/条件/分季类规则。
            result_data, r_logs = await _apply_render_words(
                result_data, facts, filename, all_render, api_key
            )
            logs.extend(r_logs)
            return result_data, logs
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[torrent_manifest] 查表异常（回退原识别）: {exc}")
            return None


async def _apply_render_words(
    result_data: Dict[str, Any],
    facts: Dict[str, Any],
    filename: str,
    all_render: Optional[List[str]],
    api_key: Optional[str],
) -> Tuple[Dict[str, Any], List[str]]:
    """对种子清单复用结果套用渲染词里的「纯文本替换」部分，仅用于美化 processed_name。

    清单复用必须以冻结事实为准：季/集号、TMDB/BGM 身份、标题、年份等都是权威值，
    不能再被渲染词改写（普通源在 RSS 识别阶段已渲染过，重复套用会二次偏移；AniBT 直通
    的季/集号更不能动）。因此这里用 text_only 模式，只执行 `pattern => 文本` 这类替换，
    其余偏移/条件/分季/TMDB 重定向规则全部跳过；并在结束后强制回滚非 processed_name 字段。
    """
    try:
        from config_manager import ConfigManager
        cfg = ConfigManager.get_config()
        cached = ConfigManager.get_cached_rules() or {}

        base = list(all_render) if all_render else (
            list(cfg.get("custom_render_words", []))
            + [f"[REMOTE]{r}" for r in cached.get("render", [])]
        )
        split_rules: List[str] = []
        try:
            from season_split import store as season_split_store
            split_rules = list(season_split_store.as_render_words(cfg, entry="organize") or [])
        except Exception:  # noqa: BLE001
            split_rules = []

        rules = [r for r in (base + split_rules) if r and str(r).strip()]
        if not rules:
            return result_data, []

        from recognition.render.engine import RenderEngine

        final = result_data.get("final_result") or {}
        begin_ep = manifest_facts._int_or_none(final.get("episode"))
        if begin_ep is None:
            begin_ep = manifest_facts._int_or_none(facts.get("episode"))
        raw_meta = {
            "begin_season": manifest_facts._int_or_none(facts.get("season")) or 1,
            "begin_episode": begin_ep if begin_ep is not None else 0,
            # 清单整理是「按单个文件」处理的（episode 已由 resolve_episode 定位到具体集），
            # 因此渲染上下文按单集处理，避免合集规则把 episode 改写成区间字符串。
            "end_episode": None,
            "is_batch": False,
            "year": facts.get("year") or "",
            "type": facts.get("media_type") or "tv",
            "processed_name": final.get("processed_name") or os.path.splitext(filename)[0],
            "cn_name": facts.get("title") or "",
            "en_name": "",
            "tags": [],
            "resource_pix": facts.get("resolution"),
            "resource_team": facts.get("team"),
            "resource_type": facts.get("source"),
            "resource_platform": facts.get("platform"),
            "video_encode": facts.get("video_encode"),
            "audio_encode": facts.get("audio_encode"),
            "video_effect": facts.get("video_effect"),
            "subtitle_lang": facts.get("subtitle"),
        }
        tid = facts.get("tmdb_id")
        data = {
            "success": True,
            "final_result": final,
            "raw_meta": raw_meta,
            "tmdb_match": ({"id": tid} if tid else {}),
        }
        r_logs: List[str] = []
        original = dict(final) if isinstance(final, dict) else {}
        await RenderEngine.apply_rules(data, filename, rules, r_logs, api_key or "", text_only=True)
        # 安全兜底：只允许 processed_name 变化，其他字段一律恢复为冻结事实（季/集号/身份绝不受渲染词影响）
        if isinstance(final, dict):
            rendered_pn = final.get("processed_name")
            for k, v in original.items():
                if k != "processed_name":
                    final[k] = v
            if rendered_pn is not None:
                final["processed_name"] = rendered_pn
        result_data["final_result"] = final
        return result_data, r_logs
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[torrent_manifest] 渲染词应用异常（忽略）: {exc}")
        return result_data, []

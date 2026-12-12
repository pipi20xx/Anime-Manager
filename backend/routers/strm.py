from fastapi import APIRouter, HTTPException, Query, Body
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
import os
import asyncio
import uuid
import json
import logging

from strm.strm_generator import StrmGenerator
from strm.processor import StrmProcessor
from config_manager import ConfigManager
from logger import log_audit
from task_history import start_task, log_task, finish_task

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/strm", tags=["虚拟库 (STRM)"])

class StrmConfig(BaseModel):
    source_path: str
    target_path: str
    content_prefix: Optional[str] = ""
    content_suffix: Optional[str] = ""
    url_encode: bool = False
    copy_meta: bool = False
    clean_target: bool = False
    clean_empty_dirs: bool = False
    overwrite: bool = False
    overwrite_strm: bool = False
    overwrite_meta: bool = False
    sync_mode: Optional[str] = "local" # local, tree_file
    tree_file_path: Optional[str] = ""
    process_interval: Optional[float] = 0

@router.get("/tasks", summary="获取任务列表")
async def get_strm_tasks():
    """
    返回系统已配置的所有 STRM 虚拟库生成任务。
    """
    config = ConfigManager.get_config()
    return config.get("strm_tasks", [])

class StrmSortRequest(BaseModel):
    ids: List[str] = []

@router.post("/sort", summary="保存 STRM 任务排序")
async def sort_strm_tasks(req: StrmSortRequest):
    """仅重排配置里的 strm_tasks 顺序并落盘（轻量），不触发监控重载。"""
    cfg = ConfigManager.get_config()
    arr = list(cfg.get("strm_tasks", []) or [])
    by_id = {str(x.get("id")): x for x in arr}
    ordered = [by_id[i] for i in req.ids if i in by_id]
    picked = {id(x) for x in ordered}
    ordered += [x for x in arr if id(x) not in picked]   # 兜底：未列出的项保持原顺序追加
    ConfigManager.update_config({"strm_tasks": ordered})
    return {"success": True}

class StrmTestGenerateRequest(BaseModel):
    file_path: str
    config: Dict[str, Any]

@router.post("/generate_one", summary="测试生成单个 STRM（实际落盘）")
async def strm_generate_one(req: StrmTestGenerateRequest):
    """
    使用给定任务配置实际处理单个文件（真实写出 STRM/元数据），用于编辑任务时快速验证配置是否正确。
    """
    task = req.config or {}
    gen_config = {
        "source_dir": task.get("source_dir") or task.get("source_path"),
        "target_dir": task.get("target_dir") or task.get("target_path"),
        "content_prefix": task.get("content_prefix", ""),
        "content_suffix": task.get("content_suffix", ""),
        "url_encode": bool(task.get("url_encode", False)),
        "copy_meta": bool(task.get("copy_meta", False)),
        "overwrite": bool(task.get("overwrite", False)),
        "overwrite_strm": bool(task.get("overwrite_strm", True)),
        "overwrite_meta": bool(task.get("overwrite_meta", False)),
        "cd2_mapping_path": task.get("cd2_mapping_path", ""),
        "sync_mode": task.get("sync_mode", "local"),
        "tree_file_path": task.get("tree_file_path", ""),
        "target_extensions": task.get("target_extensions"),
        "meta_extensions": task.get("meta_extensions"),
    }

    if not req.file_path.strip():
        raise HTTPException(status_code=400, detail="请输入要测试的文件路径")
    if not gen_config["source_dir"] or not gen_config["target_dir"]:
        raise HTTPException(status_code=400, detail="请先填写源目录和目标目录")

    # 输入的不是源目录下的完整路径时，自动按源目录拼接（支持直接填文件名或 /xxx.mkv）
    file_path = req.file_path.strip().replace("\\", "/")
    norm_source = os.path.normpath(gen_config["source_dir"])
    if not file_path.startswith(norm_source):
        file_path = os.path.join(norm_source, file_path.lstrip("/"))

    log_audit("STRM", "测试", f"单文件生成: {file_path}")
    result = await StrmProcessor.process_single_file(file_path, gen_config)

    # 附加速览信息：实际落盘路径与 STRM 内容
    if result.get("rel_path"):
        result["written_path"] = os.path.join(gen_config["target_dir"], result["rel_path"])
    if result.get("status") == "success" and "STRM" in result.get("message", ""):
        try:
            result["content"] = StrmProcessor.calculate_strm_content(gen_config["source_dir"], file_path, gen_config)
        except Exception:
            pass
    return result

@router.post("/preview", summary="预览内容生成")
async def strm_preview(config: StrmConfig):
    """
    根据给定的前缀、路径规则，模拟生成一个 .strm 文件的内部链接。
    """
    source_dir = config.source_path or "/data/media"
    sample_file = os.path.join(source_dir, "演示目录", "test.mkv")
    preview_content = StrmGenerator.calculate_strm_content(source_dir, sample_file, config.dict())

    # 与 StrmProcessor.process_single_file 的落盘规则一致：目标目录 / 相对路径 / 同名 .strm
    rel_path = os.path.relpath(sample_file, source_dir)
    strm_path = os.path.join(config.target_path or "", os.path.splitext(rel_path)[0] + ".strm")

    return {
        "status": "success",
        "sample_file": f"[虚拟示例] {sample_file}",
        "strm_path": strm_path,
        "preview_content": preview_content
    }

@router.post("/execute", summary="执行同步任务")

async def strm_execute(config: StrmConfig):

    """

    立即开始执行 STRM 生成任务，支持流式进度返回。支持本地扫描和目录树文件两种模式。

    """

    task_dict = config.dict()

    log_audit("STRM", "手动", f"开始执行同步任务 (模式: {config.sync_mode}): {config.source_path}")

    return StreamingResponse(StrmGenerator.generate(task_dict), media_type="application/x-ndjson")



@router.post("/run/{task_id}", summary="启动特定任务")

async def run_specific_task(task_id: str):

    """

    通过任务 ID 触发一个预设的 STRM 同步任务，任务将在后台运行。

    """

    config = ConfigManager.get_config()

    tasks = config.get("strm_tasks", [])

    task = next((t for t in tasks if t.get("id") == task_id), None)

    if not task:

        raise HTTPException(status_code=404, detail="任务未找到")

    

    # 统一转换配置，确保格式正确

    gen_config = {

        "name": task.get("name"),

        "source_dir": task.get("source_dir") or task.get("source_path"),

        "target_dir": task.get("target_dir") or task.get("target_path"),

        "content_prefix": task.get("content_prefix", ""),

        "content_suffix": task.get("content_suffix", ""),

        "url_encode": bool(task.get("url_encode", False)),

        "copy_meta": bool(task.get("copy_meta", False)),

        "clean_target": bool(task.get("clean_target", False)),

        "clean_empty_dirs": bool(task.get("clean_empty_dirs", False)),

        "overwrite": bool(task.get("overwrite", False)),

        "overwrite_strm": bool(task.get("overwrite_strm", True)),

        "overwrite_meta": bool(task.get("overwrite_meta", False)),

                "cd2_mapping_path": task.get("cd2_mapping_path", ""),

                "sync_mode": task.get("sync_mode", "local"),

                "tree_file_path": task.get("tree_file_path", ""),

                "process_interval": float(task.get("process_interval", 0)),

                "force_refresh": bool(task.get("force_refresh", False))

            }

    
    config_task_id = task.get("id")
    task_id = f"strm_{uuid.uuid4().hex[:8]}"
    task_name = task.get("name", "STRM 同步")
    gen_config["task_id"] = task_id
    
    logger.info(f"✨ [STRM] 后台启动: {task_name} (模式: {gen_config['sync_mode']})")
    asyncio.create_task(_strm_background_runner(gen_config, task_id, task_name, config_task_id))
    return {"status": "success", "task_id": task_id, "message": "任务已在后台启动"}

async def _strm_background_runner(config: Dict[str, Any], task_id: str, task_name: str, biz_task_id: str = None):
    """STRM 后台任务包装器，集成任务历史记录"""
    start_time = None
    final_stats = {"strm_created": 0, "strm_skipped": 0, "meta_copied": 0, "meta_skipped": 0, "deleted": 0, "errors": 0}
    
    try:
        import time
        start_time = time.time()
        
        await start_task(task_id, "STRM", task_name, biz_task_id=biz_task_id)
        await log_task(task_id, f"🚀 开始执行 STRM 同步: {task_name}")
        from path_utils import via_tag
        sync_mode = config.get('sync_mode', 'local')
        src = config.get('source_dir') or config.get('source_path')
        tgt = config.get('target_dir') or config.get('target_path')
        await log_task(task_id, f"📁 源: {src}{via_tag(src, force_cd2=(sync_mode == 'cd2_api'))}")
        await log_task(task_id, f"📁 目标: {tgt}{via_tag(tgt)}")
        mode_label = {'local': '本地', 'cd2_api': 'CD2 API', 'webdav': 'WebDAV'}.get(sync_mode, sync_mode)
        await log_task(task_id, f"🔧 模式: {mode_label} | 覆盖: {config.get('overwrite_strm', True)}")
        await log_task(task_id, "──────────────────")
        
        logger.info(f"✨ [STRM] 开始: {task_name}")
        
        async for msg in StrmGenerator.generate(config):
            try:
                data = json.loads(msg) if isinstance(msg, str) else msg
                msg_type = data.get("type")
                if msg_type == "item":
                    status = data.get("status")
                    source = data.get("source", "")
                    message = data.get("message", "")
                    if status == "success":
                        if "STRM" in message:
                            await log_task(task_id, f"📄 生成: {os.path.basename(source)}")
                        elif "Meta" in message:
                            await log_task(task_id, f"🖼️ 同步: {os.path.basename(source)} ({message})")
                    elif status == "skip":
                        await log_task(task_id, f"⏭️ 跳过: {os.path.basename(source)}")
                    elif status == "error":
                        await log_task(task_id, f"❌ 失败: {os.path.basename(source)} - {data.get('msg', '')}", "ERROR")
                    elif status == "deleted":
                        await log_task(task_id, f"🧹 清理冗余: {source}")
                    elif status == "dir_removed":
                        await log_task(task_id, f"📁 清理空目录: {source}")
                elif msg_type == "log":
                    log_status = data.get("status")
                    log_path = data.get("path", "")
                    log_msg = data.get("message", "")
                    if log_status == "success":
                        if "STRM" in log_msg:
                            await log_task(task_id, f"📄 生成: {log_path}")
                        elif "Meta" in log_msg:
                            await log_task(task_id, f"🖼️ 同步: {log_path} ({log_msg})")
                    elif log_status == "skipped":
                        await log_task(task_id, f"⏭️ 跳过: {log_path}")
                    elif log_status == "error":
                        await log_task(task_id, f"❌ 失败: {log_path} - {log_msg}", "ERROR")
                elif msg_type == "finish":
                    stats = data.get("stats", {})
                    final_stats.update(stats)
                    strm_created = stats.get("strm_created", 0)
                    strm_skipped = stats.get("strm_skipped", 0)
                    meta_copied = stats.get("meta_copied", 0)
                    meta_skipped = stats.get("meta_skipped", 0)
                    deleted = stats.get("deleted", 0)
                    empty_dirs_removed = stats.get("empty_dirs_removed", 0)
                    duration = stats.get("duration", "未知")
                    
                    total_files = strm_created + strm_skipped
                    
                    await log_task(task_id, "──────────────────")
                    await log_task(task_id, f"📄 STRM 文件：")
                    await log_task(task_id, f"├ ✅ 新增：{strm_created}")
                    await log_task(task_id, f"└ ⏭️ 跳过：{strm_skipped}")
                    await log_task(task_id, "")
                    await log_task(task_id, f"🖼️ 元数据文件：")
                    await log_task(task_id, f"├ ✅ 同步：{meta_copied}")
                    await log_task(task_id, f"└ ⏭️ 跳过：{meta_skipped}")
                    if deleted > 0:
                        await log_task(task_id, "")
                        await log_task(task_id, f"🧹 清理冗余：{deleted}")
                    if empty_dirs_removed > 0:
                        await log_task(task_id, f"📁 清理空目录：{empty_dirs_removed}")
                    await log_task(task_id, "")
                    await log_task(task_id, f"⏱️ 总计耗时：{duration}")
                    await log_task(task_id, "──────────────────")
                    await log_task(task_id, f"🏁 扫描完成，共处理 {total_files} 个文件")
            except: pass
        
        duration = "未知"
        if start_time:
            elapsed = time.time() - start_time
            if elapsed < 60:
                duration = f"{elapsed:.1f}秒"
            else:
                minutes = int(elapsed // 60)
                seconds = int(elapsed % 60)
                duration = f"{minutes}分{seconds}秒"
        
        sc = final_stats.get("strm_created", 0)
        ss = final_stats.get("strm_skipped", 0)
        mc = final_stats.get("meta_copied", 0)
        ms = final_stats.get("meta_skipped", 0)
        err = final_stats.get("errors", 0)
        dl = final_stats.get("deleted", 0)
        edr = final_stats.get("empty_dirs_removed", 0)
        
        final_summary = f"🏁 任务结束: 生成 {sc} | 同步 {mc}"
        if ss > 0 or ms > 0: final_summary += f" | 跳过 {ss + ms}"
        if err > 0: final_summary += f" | 失败 {err}"
        if dl > 0: final_summary += f" | 清理 {dl}"
        if edr > 0: final_summary += f" | 空目录 {edr}"
        
        await log_task(task_id, final_summary)
        
        logger.info(f"✨ [STRM] 完成: {task_name} - 生成 {sc} | 同步 {mc} | 跳过 {ss + ms} | 失败 {err}")
        
        stats = {
            "strm_created": sc,
            "strm_skipped": ss,
            "meta_copied": mc,
            "meta_skipped": ms,
            "deleted": dl,
            "empty_dirs_removed": edr,
            "duration": duration,
            "success": sc,
            "skipped": ss + ms,
            "errors": err
        }
        
        await finish_task(task_id, "completed", sc + mc, stats)
    except Exception as e:
        await log_task(task_id, f"❌ 任务异常终止: {str(e)}", "ERROR")
        await finish_task(task_id, "error", 0)
        logger.error(f"✨ [STRM] 异常: {task_name} - {str(e)}")

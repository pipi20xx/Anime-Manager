from fastapi import APIRouter, HTTPException, Query, Body, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Dict, Any, List, Optional
import asyncio
import json
import uuid
import logging
import os
from datetime import datetime

logger = logging.getLogger(__name__)

from organizer_core.file_explorer import FileExplorer
from organizer_core.renamer import Renamer
from organizer_core.organizer import Organizer
from config_manager import ConfigManager
from task_history import start_task, log_task, finish_task
from notification import notification_manager

router = APIRouter(tags=["整理重命名"])

_background_tasks: Dict[str, Dict[str, Any]] = {}

class FileListRequest(BaseModel):
    path: str = "/"

class FileTransferRequest(BaseModel):
    """复制到 / 移动到（语义对齐 CD2 的 /api/cd2/files/transfer）"""
    paths: List[str]
    dest_dir: str
    action: str = "move"        # move | copy
    conflict_policy: int = 1    # 0=覆盖 1=自动重命名 2=跳过

class FileRenameRequest(BaseModel):
    path: str
    new_name: str

class FilePathRequest(BaseModel):
    path: str

class SortRequest(BaseModel):
    kind: str                 # 'tasks' | 'rules'
    ids: List[str] = []

@router.post("/api/organizer/sort", summary="保存整理任务/重命名规则排序")
async def sort_organizer(req: SortRequest):
    """仅重排配置里的数组顺序并落盘（轻量），不触发监控重载，避免拖拽后提示明显延迟。"""
    key = "organize_tasks" if req.kind == "tasks" else "rename_rules"
    cfg = ConfigManager.get_config()
    arr = list(cfg.get(key, []) or [])
    by_id = {str(x.get("id")): x for x in arr}
    ordered = [by_id[i] for i in req.ids if i in by_id]
    picked = {id(x) for x in ordered}
    ordered += [x for x in arr if id(x) not in picked]   # 兜底：未列出的项保持原顺序追加，避免丢数据
    ConfigManager.update_config({key: ordered})
    return {"success": True}

@router.post("/api/files/list", summary="列出目录文件")
async def list_files(request: FileListRequest):
    """
    浏览服务器目录，返回文件和文件夹列表。
    """
    try:
        data = await asyncio.to_thread(FileExplorer.list_directory, request.path)
        return {"status": "success", "data": data}
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="路径不存在")
    except PermissionError:
        raise HTTPException(status_code=403, detail="权限不足")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/files/delete", summary="删除文件或目录")
async def delete_file(request: FilePathRequest):
    try:
        await asyncio.to_thread(FileExplorer.delete_item, request.path)
        logger.debug(f"删除了: {request.path}")
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/files/transfer", summary="复制到/移动到指定目录")
async def transfer_files(request: FileTransferRequest):
    """
    把 paths 中的每一项复制/移动到 dest_dir 下（保持原名）。
    conflict_policy: 0=覆盖 1=自动重命名 2=跳过（默认自动重命名，不会静默覆盖）。
    """
    if not request.paths:
        raise HTTPException(status_code=400, detail="未指定要操作的文件")
    if request.action not in ("move", "copy"):
        raise HTTPException(status_code=400, detail=f"不支持的操作类型: {request.action}")

    results: List[Dict[str, Any]] = []
    for src in request.paths:
        try:
            results.append(await asyncio.to_thread(
                FileExplorer.transfer_item, src, request.dest_dir,
                request.action, request.conflict_policy))
        except Exception as e:
            logger.warning(f"[文件浏览] {request.action} 失败 {src}: {e}")
            results.append({"status": "failed", "src": src, "message": str(e)})

    if results and all(r.get("status") == "failed" for r in results):
        raise HTTPException(status_code=400, detail=results[0].get("message") or "操作失败")

    verb = "移动" if request.action == "move" else "复制"
    skipped = sum(1 for r in results if r.get("status") == "skipped")
    logger.debug(f"{verb} {len(results)} 项 -> {request.dest_dir}")
    return {
        "status": "success",
        "results": results,
        "message": f"{verb}成功" + (f"，{skipped} 项因同名被跳过" if skipped else ""),
    }

@router.post("/api/files/rename", summary="重命名文件或目录")
async def rename_file(request: FileRenameRequest):
    try:
        data = await asyncio.to_thread(FileExplorer.rename_item, request.path, request.new_name)
        return {"status": "success", "data": data}
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except (ValueError, NotADirectoryError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/files/info", summary="获取文件详情")
async def get_file_info(request: FilePathRequest):
    try:
        data = await asyncio.to_thread(FileExplorer.get_file_info, request.path)
        return {"status": "success", "data": data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

class FileCleanEmptyRequest(BaseModel):
    path: str
    ignore_patterns: Optional[List[str]] = None

@router.post("/api/files/scan_empty_dirs", summary="扫描空文件夹")
async def scan_empty_dirs(request: FileCleanEmptyRequest):
    """扫描目录子树中"实际为空"的文件夹（内置垃圾文件与自定义忽略规则不算内容），仅预览不删除"""
    try:
        data = await asyncio.to_thread(FileExplorer.scan_empty_dirs, request.path, request.ignore_patterns)
        return {"status": "success", "data": data}
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="路径不存在")
    except PermissionError:
        raise HTTPException(status_code=403, detail="权限不足")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/files/clean_empty_dirs", summary="清理空文件夹")
async def clean_empty_dirs(request: FileCleanEmptyRequest):
    """删除目录子树中所有"实际为空"的文件夹，当前目录本身不会被删除"""
    try:
        data = await asyncio.to_thread(FileExplorer.clean_empty_dirs, request.path, request.ignore_patterns)
        logger.info(f"清理空文件夹: {request.path} 删除 {data['count']} 个")
        return {"status": "success", "data": data}
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="路径不存在")
    except PermissionError:
        raise HTTPException(status_code=403, detail="权限不足")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

class BatchDeleteDuplicateOptions(BaseModel):
    """重复副本清理选项（mode=duplicate 时生效）"""
    # 保留策略：original=优先保留无副本标记的原文件；newest/oldest=按修改时间；largest=按体积
    keep_policy: str = "original"
    # 仅当同目录确实存在"去掉副本标记后的原文件"时才清理（更安全）
    require_original: bool = True
    # 仅当文件大小与原文件一致时才删除（更安全，大小不同可能是不同内容）
    same_size_only: bool = True

class BatchDeleteFilesRequest(BaseModel):
    path: str
    # 删除模式：ext=按扩展名（默认） name=按文件名 duplicate=重复副本
    mode: str = "ext"
    # 要删除的文件扩展名，如 ['.jpg', '.png']；为空表示删除所有文件（仅 ext 模式）
    delete_extensions: Optional[List[str]] = None
    # 要删除的文件名（仅 name 模式），支持 * ? 通配符；无通配符时按完整文件名匹配
    delete_names: Optional[List[str]] = None
    # 不想删除的文件扩展名，如 ['.mkv', '.mp4']；三种模式都生效，优先级最高，为空表示不排除任何文件
    exclude_extensions: Optional[List[str]] = None
    # 重复副本清理选项（仅 duplicate 模式）
    duplicate_options: Optional[BatchDeleteDuplicateOptions] = None
    # 是否递归处理子文件夹
    recursive: bool = True

@router.post("/api/files/scan_files_by_ext", summary="扫描待批量删除的文件")
async def scan_files_by_ext(request: BatchDeleteFilesRequest):
    """按扩展名 / 文件名 / 重复副本规则扫描目录（可含子目录）中待删除的文件，仅预览不删除"""
    try:
        data = await asyncio.to_thread(
            FileExplorer.scan_files_batch, request.path, request.mode,
            request.delete_extensions, request.exclude_extensions,
            request.delete_names,
            request.duplicate_options.model_dump() if request.duplicate_options else None,
            request.recursive)
        return {"status": "success", "data": data}
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="路径不存在")
    except PermissionError:
        raise HTTPException(status_code=403, detail="权限不足")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/files/delete_files_by_ext", summary="批量删除文件")
async def delete_files_by_ext(request: BatchDeleteFilesRequest):
    """按扩展名 / 文件名 / 重复副本规则批量删除目录（可含子目录）中的文件，只删文件不动文件夹"""
    try:
        data = await asyncio.to_thread(
            FileExplorer.delete_files_batch, request.path, request.mode,
            request.delete_extensions, request.exclude_extensions,
            request.delete_names,
            request.duplicate_options.model_dump() if request.duplicate_options else None,
            request.recursive)
        logger.info(f"批量删除文件（{data.get('mode')}）: {request.path} 删除 {data['count']} 个")
        return {"status": "success", "data": data}
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="路径不存在")
    except PermissionError:
        raise HTTPException(status_code=403, detail="权限不足")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

class RenamePreviewRequest(BaseModel):
    rule_id: str
    result_data: Dict[str, Any] # 完整的识别结果

class BatchExecuteRequest(BaseModel):
    items: List[Dict[str, Any]]
    conflict_mode: str = "skip"

@router.post("/api/rename/preview", summary="重命名预览")
async def preview_rename(request: RenamePreviewRequest):
    """
    根据识别结果和指定的重命名规则，计算目标路径。
    """
    config = ConfigManager.get_config()
    rules = config.get("rename_rules", Renamer.get_default_rules())
    
    # 找到对应的规则
    rule = next((r for r in rules if r["id"] == request.rule_id), None)
    if not rule:
        return {"status": "error", "message": "规则未找到"}
        
    result_data = request.result_data
    # 判定是电影还是剧集
    # 优先看 category, 其次看 type, 最后看 season/episode
    final = result_data.get("final_result", {})
    cat = final.get("category")
    m_type = final.get("type") or result_data.get("raw_meta", {}).get("type")
    
    is_movie = False
    if cat == "电影" or m_type == "movie": is_movie = True
    elif cat == "剧集" or m_type == "tv": is_movie = False
    else:
        # Fallback: 如果有季/集号且不为0，视为剧集
        s = final.get("season")
        e = final.get("episode")
        if s or e: is_movie = False
        else: is_movie = True # 默认视为电影

    pattern = rule.get("movie_pattern" if is_movie else "tv_pattern")
    if not pattern:
        return {"status": "error", "message": "该类型未定义命名模板"}
        
    original_filename = final.get("filename") or result_data.get("filename") or "unknown.mkv"
    
    try:
        new_path = Renamer.format_path(result_data, pattern, original_filename)
        return {"status": "success", "new_path": new_path, "pattern_used": pattern}
    except Exception as e:
        return {"status": "error", "message": str(e)}

async def _background_task_runner(task: Dict[str, Any], dry_run: bool, task_id: str):
    task_name = task.get("name", "未命名")
    processed = 0
    skipped = 0
    errors = 0
    start_time = None
    
    try:
        import time
        start_time = time.time()
        
        _background_tasks[task_id] = {
            "task_id": task_id,
            "name": task_name,
            "status": "running",
            "dry_run": dry_run,
            "processed": 0,
            "started_at": datetime.now().isoformat()
        }
        # 推送事件：后台任务列表变更
        try:
            from event_broadcaster import EventBroadcaster
            await EventBroadcaster.broadcast_background_tasks(list(_background_tasks.values()))
        except Exception:
            pass
        await start_task(task_id, "整理", task_name, biz_task_id=task.get("id"))
        await log_task(task_id, f"🚀 开始执行整理任务: {task_name}")
        from path_utils import via_tag
        await log_task(task_id, f"📁 源: {task.get('source_dir')}{via_tag(task.get('source_dir'), task.get('source_via'))}")
        action_type = task.get('action_type', 'move')
        # cd2_move/cd2_copy 的目标是 CD2 云路径（不在挂载点下），直接按配置/动作判定
        target_via = task.get('target_via') or ('cd2' if action_type in ('cd2_move', 'cd2_copy') else None)
        await log_task(task_id, f"📁 目标: {task.get('target_dir')}{via_tag(task.get('target_dir'), target_via)}")
        action_label = {'move': '移动', 'copy': '复制', 'cd2_move': 'CD2移动', 'cd2_copy': 'CD2复制', 'hash_only': '仅记录哈希'}.get(action_type, action_type)
        mode_label = f"预览 ({action_label})" if dry_run else f"正式执行 ({action_label})"
        await log_task(task_id, f"🔧 模式: {mode_label}")
        await log_task(task_id, "──────────────────")
        
        logger.info(f"✨ [整理] 后台启动: {task_name}")
        
        async for msg in Organizer.run_task(task, dry_run, task_id):
            try:
                data = json.loads(msg) if isinstance(msg, str) else msg
                data_type = data.get("type")
                if data_type == "item":
                    status = data.get("status")
                    if status in ["success", "preview"]:
                        processed += 1
                        _background_tasks[task_id]["processed"] = processed
                        # 推送进度更新
                        try:
                            from event_broadcaster import EventBroadcaster
                            await EventBroadcaster.broadcast_background_tasks(list(_background_tasks.values()))
                        except Exception:
                            pass
                    elif status == "skip":
                        skipped += 1
                    elif status == "error":
                        errors += 1
                elif data_type == "skip":
                    skipped += 1
                elif data_type == "error":
                    errors += 1
                elif data_type == "finish":
                    _background_tasks[task_id]["total"] = data.get("count", 0)
                    
                    duration = "未知"
                    if start_time:
                        elapsed = time.time() - start_time
                        if elapsed < 60:
                            duration = f"{elapsed:.1f}秒"
                        else:
                            minutes = int(elapsed // 60)
                            seconds = int(elapsed % 60)
                            duration = f"{minutes}分{seconds}秒"
                    
                    await log_task(task_id, "──────────────────")
                    await log_task(task_id, f"📊 整理统计：")
                    await log_task(task_id, f"   ├ ✅ 成功：{processed}")
                    await log_task(task_id, f"   ├ ⏭️ 跳过：{skipped}")
                    await log_task(task_id, f"   └ ❌ 失败：{errors}")
                    await log_task(task_id, f"⏱️ 总计耗时：{duration}")
                    await log_task(task_id, "──────────────────")
            except: pass
        
        final_summary = f"🏁 整理结束: 成功 {processed}"
        if skipped > 0: final_summary += f" | 跳过 {skipped}"
        if errors > 0: final_summary += f" | 失败 {errors}"
        await log_task(task_id, final_summary)
        
        # 整理任务结束：主动 flush 入库通知缓冲区，确保最后的批次立即发送
        try:
            await notification_manager.flush_organize_buffer()
        except Exception as e:
            logger.warning(f"flush_organize_buffer 异常: {e}")
        
        if task_id in Organizer._STOPPED_TASKS:
            Organizer._STOPPED_TASKS.discard(task_id)
            _background_tasks[task_id]["status"] = "stopped"
            _background_tasks[task_id]["finished_at"] = datetime.now().isoformat()
            await finish_task(task_id, "stopped", processed)
            logger.info(f"✨ [整理] 任务已停止: {task_name}")
        else:
            _background_tasks[task_id]["status"] = "completed"
            _background_tasks[task_id]["finished_at"] = datetime.now().isoformat()
            stats = {"success": processed, "skipped": skipped, "errors": errors, "mode": mode_label}
            await finish_task(task_id, "completed", processed, stats)
            logger.info(f"✨ [整理] 后台完成: {task_name} - 成功 {processed} | 跳过 {skipped} | 失败 {errors}")
        
        # 推送事件：后台任务列表变更
        try:
            from event_broadcaster import EventBroadcaster
            await EventBroadcaster.broadcast_background_tasks(list(_background_tasks.values()))
        except Exception:
            pass
        
    except Exception as e:
        await log_task(task_id, f"❌ 任务异常终止: {str(e)}", "ERROR")
        if task_id in _background_tasks:
            _background_tasks[task_id]["status"] = "error"
            _background_tasks[task_id]["error"] = str(e)
            _background_tasks[task_id]["finished_at"] = datetime.now().isoformat()
        await finish_task(task_id, "error", processed)
        logger.error(f"✨ [整理] 后台异常: {str(e)}")
        
        # 异常结束时也 flush 缓冲区
        try:
            await notification_manager.flush_organize_buffer()
        except Exception:
            pass
        
        # 推送事件：后台任务列表变更
        try:
            from event_broadcaster import EventBroadcaster
            await EventBroadcaster.broadcast_background_tasks(list(_background_tasks.values()))
        except Exception:
            pass

@router.post("/api/organize/start_background", summary="启动后台整理任务")
async def start_background_organize(request: Request, task: Dict[str, Any] = Body(...), dry_run: bool = Query(True)):
    """
    以静默后台模式启动整理任务，执行过程通过系统日志查看。
    """
    task_id = f"bg_{uuid.uuid4().hex[:8]}"
    asyncio.create_task(_background_task_runner(task, dry_run, task_id))
    return {"status": "success", "task_id": task_id, "message": "任务已在后台启动，您可以关闭此窗口。"}

@router.get("/api/organize/background_tasks", summary="获取后台任务列表")
async def list_background_tasks():
    """
    获取所有后台任务的状态。
    """
    return list(_background_tasks.values())

@router.delete("/api/organize/background_tasks/{task_id}", summary="删除后台任务记录")
async def delete_background_task(task_id: str):
    """
    删除已完成的后台任务记录。
    """
    if task_id in _background_tasks:
        task = _background_tasks[task_id]
        if task.get("status") == "running":
            raise HTTPException(status_code=400, detail="无法删除正在运行的任务")
        del _background_tasks[task_id]
        return {"status": "success", "message": "任务记录已删除"}
    raise HTTPException(status_code=404, detail="任务不存在")

@router.get("/api/organize/stop", summary="停止整理任务")
async def stop_organize(task_id: str):
    """
    通过任务 ID 强制停止正在运行的整理任务。
    """
    Organizer.stop_task(task_id)
    return {"status": "success", "message": "已发送停止指令"}

@router.get("/api/organize/stream", summary="流式执行任务")
async def stream_organize(request: Request, task_id: str, dry_run: str = "true"):
    """
    实时推送整理进度（NDJSON 格式），适用于正式任务。
    """
    config = ConfigManager.get_config()
    tasks = config.get("organize_tasks", [])
    task = next((t for t in tasks if t["id"] == task_id), None)
    
    if not task:
        raise HTTPException(status_code=404, detail="任务未找到")
        
    is_dry = dry_run.lower() == "true"
    
    async def event_generator():
        try:
            async for data in Organizer.run_task(task, is_dry, task_id):
                if await request.is_disconnected():
                    logger.debug(f"检测到客户端连接断开，正在停止任务: {task_id}")
                    Organizer.stop_task(task_id)
                    break
                yield data
        except asyncio.CancelledError:
            logger.debug(f"任务流已被系统取消 (task_id: {task_id})")
            Organizer.stop_task(task_id)
        except Exception as e:
            logger.error(f"任务流中断: {str(e)}")
            yield json.dumps({"type": "error", "message": str(e)}) + "\n"

    return StreamingResponse(event_generator(), media_type="application/x-ndjson")

@router.post("/api/organize/stream_adhoc", summary="流式执行临时任务")
async def stream_organize_adhoc(request: Request, task: Dict[str, Any] = Body(...), dry_run: bool = Query(True), task_id: str = Query(None)):
    """
    流式执行一次性的、不在配置列表中的整理任务。
    """
    if not task_id:
        task_id = str(uuid.uuid4())

    async def event_generator():
        try:
            async for data in Organizer.run_task(task, dry_run, task_id):
                if await request.is_disconnected():
                    logger.debug(f"临时任务客户端已断开: {task_id}")
                    Organizer.stop_task(task_id)
                    break
                yield data
        except asyncio.CancelledError:
            logger.debug(f"临时任务已被取消 (task_id: {task_id})")
            Organizer.stop_task(task_id)
        except Exception as e:
             yield json.dumps({"type": "error", "message": str(e)}) + "\n"

    return StreamingResponse(event_generator(), media_type="application/x-ndjson")

@router.post("/api/organize/recalculate", summary="单项全流程重算")
async def recalculate_item(request: dict):
    """
    针对单个文件进行“识别+渲染”重算，用于修正预览效果。
    """
    filename = request.get("filename")
    task_config = request.get("task_config") # 包含 rule_id, anime_priority 等
    
    if not filename or not task_config:
        raise HTTPException(status_code=400, detail="缺少文件名或任务配置")
        
    # 1. 立即获取最新规则缓存
    all_cached = ConfigManager.get_cached_rules()
    config = ConfigManager.get_config()
    
    # 合并规则
    all_noise = config.get("custom_noise_words", []) + all_cached.get("noise", [])
    all_groups = config.get("custom_release_groups", []) + all_cached.get("groups", [])
    all_render = config.get("custom_render_words", []) + all_cached.get("render", [])
    
    from recognition.recognizer import MovieRecognizer
    # [FIX] 不再硬编码 force_filename=True，改为使用完整路径进行路径锁定
    # 如果 filename 是完整路径，直接使用它进行路径锁定；否则用 original_input_path 补全
    full_path = request.get("full_path") or filename
    result_data, recog_logs = await MovieRecognizer.recognize_full(
        filename,
        all_noise=all_noise,
        all_groups=all_groups,
        api_key=config.get("tmdb_api_key", ""),
        anime_priority=task_config.get("anime_priority", True),
        enable_title_segmentation=task_config.get("enable_title_segmentation"),
        all_render=all_render,
        original_input_path=full_path if full_path != filename else None
    )
    
    recog_task_id = None
    try:
        import uuid as _uuid
        recog_task_id = f"recog_{_uuid.uuid4().hex[:12]}"
        await start_task(recog_task_id, "识别", f"[识别] {filename}")
        for log_msg in recog_logs:
            level = "ERROR" if "❌" in log_msg or "[ERROR]" in log_msg else "WARN" if "⚠️" in log_msg else "INFO"
            await log_task(recog_task_id, log_msg, level)
    except Exception:
        recog_task_id = None
    
    if not result_data.get("success"):
        if recog_task_id:
            try:
                await log_task(recog_task_id, "❌ 识别失败", "ERROR")
                await finish_task(recog_task_id, "error")
            except Exception:
                pass
        return {"type": "error", "source": filename, "status": "error", "reason": "识别失败"}
    
    final = result_data.get("final_result", {})
    if recog_task_id and final.get("tmdb_id"):
        try:
            stats = {"title": final.get("title"), "tmdb_id": final.get("tmdb_id"), "category": final.get("category"), "season": final.get("season"), "episode": final.get("episode")}
            await finish_task(recog_task_id, "completed", stats=stats)
        except Exception:
            pass

    # 3. 计算路径
    # 找到对应的重命名规则
    rule_id = task_config.get("rule_id")
    rules = config.get("rename_rules", [])
    rule = next((r for r in rules if r["id"] == rule_id), None)
    
    if not rule:
        return {"type": "error", "source": filename, "status": "error", "reason": "规则未找到"}
        
    final = result_data.get("final_result", {})
    is_movie = final.get("category") == "电影"
    pattern = rule.get("movie_pattern" if is_movie else "tv_pattern")
    
    try:
        new_path = Renamer.format_path(result_data, pattern, final.get("filename", filename.split('/')[-1]))
        target_abs = task_config.get("target_dir", "").rstrip("/") + "/" + new_path
        
        # 返回与 NDJSON 流中一致 healthy 的 item 格式
        return {
            "type": "item",
            "source": filename,
            "target": target_abs,
            "status": "success",
            "meta": result_data # 携带完整元数据供前端 commit 使用
        }
    except Exception as e:
        return {"type": "error", "source": filename, "status": "error", "reason": str(e)}

async def _background_batch_runner(items: List[Dict[str, Any]], conflict_mode: str, task_id: str):
    """
    后台批处理运行器
    """
    try:
        logger.debug(f"正式执行任务已转入后台，共 {len(items)} 项")
        async for _ in Organizer.execute_batch(items, conflict_mode, task_id):
            pass
        logger.debug("正式执行任务后台运行结束")
    except Exception as e:
        logger.error(f"正式执行中断: {str(e)}")

@router.post("/api/organize/execute_background", summary="后台正式执行批处理")
async def batch_execute_background(body: BatchExecuteRequest, task_id: str = Query(None)):
    """
    将确认后的文件列表转入后台进行物理移动或复制。
    """
    if not task_id:
        task_id = f"bg_exec_{uuid.uuid4().hex[:8]}"
    
    asyncio.create_task(_background_batch_runner(body.items, body.conflict_mode, task_id))
    return {"status": "success", "task_id": task_id, "message": "正式执行已在后台启动。"}

@router.post("/api/organize/execute", summary="正式执行批处理")
async def batch_execute(request: Request, body: BatchExecuteRequest, task_id: str = Query(None)):
    """
    接收前端确认的列表，进行物理移动/复制，并实时推送结果。
    """
    if not task_id:
        task_id = str(uuid.uuid4())

    logger.debug(f"开始执行批处理任务，共 {len(body.items)} 项")
    
    async def event_generator():
        try:
            async for data in Organizer.execute_batch(body.items, body.conflict_mode, task_id):
                if await request.is_disconnected():
                    logger.debug(f"批处理连接断开，停止执行: {task_id}")
                    Organizer.stop_task(task_id)
                    break
                yield data
        except asyncio.CancelledError:
            logger.debug(f"批处理任务已被取消 (task_id: {task_id})")
            Organizer.stop_task(task_id)
        except Exception as e:
            yield json.dumps({"type": "error", "message": str(e)}) + "\n"

    return StreamingResponse(event_generator(), media_type="application/x-ndjson")

# --- Organize History ---

def _infer_path_via(path: Optional[str]) -> str:
    """按 CD2 挂载点前缀推断路径归属（local / cd2），用于旧历史记录兜底"""
    from path_utils import infer_path_via
    return infer_path_via(path)

async def _path_exists_via(path: Optional[str], via: Optional[str] = None) -> bool:
    """按路径归属检查文件是否存在：本地用 os.path.exists，CD2 走 gRPC 列父目录匹配。

    CD2 挂载点对后端进程未必可见（Remote Upload 免挂载场景），不能直接 os.path.exists。
    """
    if not path:
        return False
    if (via or _infer_path_via(path)) != "cd2":
        return await asyncio.to_thread(os.path.exists, path)
    try:
        from organizer_core.processor import FileProcessor
        client = FileProcessor._resolve_cd2_client(path)
        if client:
            if not client.logged_in and not await asyncio.to_thread(client.login):
                logger.warning(f"CD2 存在性检查失败（登录失败）: {path}")
            else:
                return await asyncio.to_thread(client._file_browser.path_exists, path)
        else:
            logger.warning(f"CD2 存在性检查失败（未匹配到 CD2 客户端）: {path}")
    except Exception as e:
        logger.warning(f"CD2 存在性检查异常，回退本地检查 {path}: {e}")
    return await asyncio.to_thread(os.path.exists, path)

def _with_via(data: dict) -> dict:
    """补全记录的 source_via/target_via：新记录取落库值，旧记录按挂载点推断"""
    data["source_via"] = data.get("source_via") or _infer_path_via(data.get("source_path"))
    data["target_via"] = data.get("target_via") or _infer_path_via(data.get("target_path"))
    return data

def _apply_history_filters(stmt, status: Optional[str], search: Optional[str],
                           days: Optional[int], start_date: Optional[str], end_date: Optional[str]):
    """整理历史通用筛选：状态/搜索/时间（days 优先于日期范围），供列表查询与批量联动复用"""
    from models import OrganizeHistory
    from datetime import timedelta
    if status:
        stmt = stmt.where(OrganizeHistory.status == status)
    if search:
        stmt = stmt.where(
            (OrganizeHistory.title.ilike(f"%{search}%")) |
            (OrganizeHistory.filename.ilike(f"%{search}%"))
        )
    try:
        if days:
            stmt = stmt.where(OrganizeHistory.processed_at >= datetime.now() - timedelta(days=days))
        else:
            if start_date:
                stmt = stmt.where(OrganizeHistory.processed_at >= datetime.strptime(start_date, "%Y-%m-%d"))
            if end_date:
                stmt = stmt.where(OrganizeHistory.processed_at <= datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1) - timedelta(seconds=1))
    except ValueError:
        raise HTTPException(status_code=400, detail="时间格式错误，应为 YYYY-MM-DD")
    return stmt

@router.get("/api/organize/history", summary="获取整理历史")
async def get_organize_history(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=1000),
    status: str = Query(None),
    search: str = Query(None),
    days: int = Query(None, ge=1, le=3650),
    start_date: str = Query(None),
    end_date: str = Query(None)
):
    """
    分页查询已完成的文件整理记录（与数据中心「元数据资产」同款 page/page_size 口径）。
    - page: 页码（从 1 开始）
    - page_size: 每页数量（默认 20，最大 1000，可用大数值拉取"最近 N 条"）
    - status: 按状态筛选 (success/failed/skipped)
    - search: 搜索标题或文件名
    - days: 仅最近 N 天（与 start_date/end_date 互斥，days 优先）
    - start_date/end_date: 时间范围，格式 YYYY-MM-DD（含当天）
    返回 {items, total, page, page_size}。
    """
    from database import db
    from models import OrganizeHistory
    from sqlmodel import select, func

    async with db.session_scope():
        base = select(OrganizeHistory).order_by(OrganizeHistory.processed_at.desc())
        base = _apply_history_filters(base, status, search, days, start_date, end_date)

        # 与列表完全同口径的总数（去掉排序后再 count）
        total = (await db.session.execute(
            select(func.count()).select_from(base.order_by(None).subquery())
        )).scalar() or 0

        offset = (page - 1) * page_size
        rows = await db.all(OrganizeHistory, base.offset(offset).limit(page_size))
        return {
            "items": [_with_via(h.model_dump()) for h in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

@router.get("/api/organize/history/stats", summary="获取整理历史统计")
async def get_organize_history_stats(
    status: str = Query(None),
    search: str = Query(None),
    days: int = Query(None, ge=1, le=3650),
    start_date: str = Query(None),
    end_date: str = Query(None),
):
    """
    整理历史统计：状态分布（成功/失败/跳过）+ 总数 + 今日新增/今日失败。
    支持与列表一致的状态/搜索/时间筛选，统计随页面筛选联动。
    """
    from database import db
    from models import OrganizeHistory
    from sqlmodel import select, func

    async with db.session_scope():
        grouped = select(OrganizeHistory.status, func.count(OrganizeHistory.id)).group_by(OrganizeHistory.status)
        grouped = _apply_history_filters(grouped, status, search, days, start_date, end_date)
        result = await db.session.execute(grouped)
        by_status = {s: c for s, c in result.all()}

        # 「今日」统计同样落在当前筛选范围内
        today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        today_base = _apply_history_filters(
            select(OrganizeHistory.id), status, search, days, start_date, end_date
        )
        today_total = (await db.session.execute(
            select(func.count()).select_from(
                today_base.where(OrganizeHistory.processed_at >= today_start).subquery()
            )
        )).scalar() or 0
        today_failed = (await db.session.execute(
            select(func.count()).select_from(
                today_base.where(
                    OrganizeHistory.processed_at >= today_start,
                    OrganizeHistory.status == "failed",
                ).subquery()
            )
        )).scalar() or 0

        return {
            "by_status": by_status,
            "total": sum(by_status.values()),
            "today_total": today_total,
            "today_failed": today_failed,
        }

@router.delete("/api/organize/history/clear", summary="清空整理历史")
async def clear_organize_history():
    """
    彻底清空数据库中的整理历史记录（不影响磁盘文件）。
    """
    from database import db
    from models import OrganizeHistory
    from sqlmodel import delete

    try:
        async with db.session_scope() as session:
            await session.execute(delete(OrganizeHistory))
            await session.commit()
        logger.debug("用户清空了全部整理历史记录")
        return {"success": True, "message": "历史记录已清空"}
    except Exception as e:
        return {"success": False, "message": str(e)}

@router.delete("/api/organize/history/{history_id}", summary="删除单条整理历史")
async def delete_organize_history(history_id: int, delete_file: bool = Query(False)):
    """
    通过 ID 删除指定的整理记录。
    可选参数 delete_file: 是否同时物理删除对应的目标文件/目录。
    """
    from database import db
    from models import OrganizeHistory
    import os

    try:
        async with db.session_scope():
            history = await db.get(OrganizeHistory, history_id)
            if not history:
                raise HTTPException(status_code=404, detail="记录不存在")

            # 如果要求删除物理文件
            if delete_file:
                # 仅尝试删除源路径（原始文件，适用于 copy/link 模式后的清理）
                if history.source_path:
                    try:
                        if await asyncio.to_thread(os.path.exists, history.source_path):
                            await asyncio.to_thread(FileExplorer.delete_item, history.source_path)
                            logger.debug(f"通过历史记录删除了原始源文件: {history.source_path}")
                    except Exception as e:
                        logger.error(f"尝试删除源文件 {history.source_path} 时出错: {str(e)}")

            await db.delete(history)
            return {"success": True}
    except HTTPException:
        raise
    except Exception as e:
        return {"success": False, "message": str(e)}


# ---------- CD2 秒传重试队列管理 ----------

@router.get("/api/organize/rapid_retry", summary="获取秒传重试队列")
async def get_rapid_retry_list(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    status: str = Query(None),
):
    """
    分页查询秒传重试队列记录。
    - status: 按状态筛选 (pending/running/done/failed)
    """
    from database import db
    from models import RapidUploadRetry
    from sqlmodel import select

    async with db.session_scope():
        stmt = select(RapidUploadRetry).order_by(RapidUploadRetry.created_at.desc()).offset(offset).limit(limit)
        if status:
            stmt = stmt.where(RapidUploadRetry.status == status)
        rows = await db.all(RapidUploadRetry, stmt)
        return [r.model_dump() for r in rows]

@router.delete("/api/organize/rapid_retry/finished", summary="清空已结束的秒传重试记录")
async def clear_finished_rapid_retry():
    """删除所有已完成(done)和失败(failed)的秒传重试记录。"""
    from database import db
    from models import RapidUploadRetry
    from sqlmodel import delete

    try:
        async with db.session_scope() as session:
            result = await session.execute(
                delete(RapidUploadRetry).where(RapidUploadRetry.status.in_(["done", "failed"]))
            )
            await session.commit()
        removed = getattr(result, "rowcount", 0) or 0
        return {"success": True, "message": f"已清除 {removed} 条已结束记录", "removed": removed}
    except Exception as e:
        return {"success": False, "message": str(e)}

@router.delete("/api/organize/rapid_retry/{record_id}", summary="删除秒传重试记录")
async def delete_rapid_retry(record_id: int):
    """
    删除指定的秒传重试记录（不影响磁盘文件和已上传的云端文件）。
    running 状态的记录不允许删除，等待其结束后再操作。
    """
    from database import db
    from models import RapidUploadRetry

    try:
        async with db.session_scope():
            record = await db.get(RapidUploadRetry, record_id)
            if not record:
                raise HTTPException(status_code=404, detail="记录不存在")
            if record.status == "running":
                raise HTTPException(status_code=400, detail="记录正在重试中，无法删除")
            await db.delete(record)
            return {"success": True}
    except HTTPException:
        raise
    except Exception as e:
        return {"success": False, "message": str(e)}

@router.post("/api/organize/rapid_retry/{record_id}/retry", summary="手动立即重试秒传")
async def retry_rapid_retry(record_id: int):
    """
    手动立即重试指定的秒传记录：
    - pending 记录：下次重试时间立即生效
    - failed 记录：重置尝试次数并重新入队
    - running/done 记录不允许操作
    """
    from database import db
    from models import RapidUploadRetry
    from datetime import datetime

    try:
        async with db.session_scope():
            record = await db.get(RapidUploadRetry, record_id)
            if not record:
                raise HTTPException(status_code=404, detail="记录不存在")
            if record.status == "running":
                raise HTTPException(status_code=400, detail="记录正在重试中")
            if record.status == "done":
                raise HTTPException(status_code=400, detail="该文件已秒传完成")
            if record.status == "failed":
                record.attempts = 0
            record.status = "pending"
            record.next_retry_at = datetime.now()
            record.updated_at = datetime.now()
            await db.save(record, audit=False)

        # 立即触发一轮队列处理，不等分钟级轮询
        from clients.cd2.rapid_retry import RapidUploadRetryManager
        asyncio.create_task(RapidUploadRetryManager.run_due_jobs())
        return {"success": True, "message": "已触发立即重试"}
    except HTTPException:
        raise
    except Exception as e:
        return {"success": False, "message": str(e)}


def _match_task_from_config(source_path: str):
    """
    从 organize_tasks 配置中按 source_dir 前缀匹配 source_path 所属的任务。
    用于旧历史记录（未保存任务配置快照）的回退匹配。
    当多个任务都能匹配时，选择 source_dir 最长的（最具体）。
    """
    import os
    config = ConfigManager.get_config()
    organize_tasks = config.get("organize_tasks", [])
    abs_source = os.path.abspath(source_path)

    candidates = []
    for t in organize_tasks:
        t_source = t.get("source_dir") or t.get("source_path")
        if not t_source:
            continue
        try:
            abs_t_source = os.path.abspath(t_source)
            if abs_source == abs_t_source or abs_source.startswith(abs_t_source + os.sep):
                candidates.append((t, abs_t_source))
        except Exception:
            continue

    if not candidates:
        return None

    # 选 source_dir 最长的（最具体）
    candidates.sort(key=lambda x: len(x[1]), reverse=True)
    return candidates[0][0]


async def _retry_history_runner(history_id: int, task_id: str):
    """
    后台重试整理历史记录的执行器。
    优先使用历史记录中保存的任务配置快照，若无则回退到 organize_tasks 配置匹配。
    """
    from database import db
    from models import OrganizeHistory
    from organizer_core.processor import FileProcessor
    from task_history import start_task, log_task, finish_task
    import os
    import copy

    try:
        async with db.session_scope():
            history = await db.get(OrganizeHistory, history_id)
            if not history:
                await log_task(task_id, "❌ 历史记录不存在", "ERROR")
                await finish_task(task_id, "error")
                return
            source_path = history.source_path
            target_path = history.target_path
            source_via = history.source_via
            target_via = history.target_via
            v_file = history.filename
            action_type = history.action_type or "move"
            title_hint = history.title or v_file

        await start_task(task_id, "重试整理", f"{title_hint} ({v_file})")
        await log_task(task_id, f"🔁 开始重试整理 [历史#{history_id}]：{title_hint}（{v_file}）")
        await log_task(task_id, f"📍 原源路径: {source_path}")

        # 1. 检查源文件是否存在（CD2 路径走 gRPC 检查）；
        #    移动类操作源文件必然已转移到目标路径，源缺失属预期，直接改用目标文件重试
        retry_from_target = False
        if not await _path_exists_via(source_path, source_via):
            if target_path and await _path_exists_via(target_path, target_via):
                retry_from_target = True
                await log_task(task_id, f"↪️ 源文件已不在原位（移动/CD2移动），改用目标路径的文件重试: {target_path}")
            else:
                await log_task(task_id, f"❌ 源文件已不存在: {source_path}", "ERROR")
                await log_task(task_id, f"（且未能确认目标文件存在: {target_path or '记录无目标路径'}，可能已被再次移动/删除，或 CD2 检查失败）", "WARN")
                await log_task(task_id, "🏁 重试结论：失败 — 源与目标文件均已不存在，无法重试", "ERROR")
                await finish_task(task_id, "error")
                return

        # 纯搬运记录若源已不在、目标存在：说明此前已搬运成功，无需重试
        if history.pure_move and retry_from_target:
            await log_task(task_id, "🏁 重试结论：跳过 — 纯搬运已完成，文件已在目标位置，无需重试")
            await finish_task(task_id, "skipped")
            return

        # 2. 构造 task —— 优先用历史记录里的快照，回退到配置匹配
        if (history.rule_id and history.target_dir) or (history.pure_move and history.target_dir):
            # 新数据：直接用历史记录保存的配置快照
            task = {
                "rule_id": history.rule_id,
                "source_dir": history.source_dir or os.path.dirname(source_path),
                "target_dir": history.target_dir,
                "action_type": action_type,
                "overwrite_mode": history.overwrite_mode if history.overwrite_mode is not None else False,
                "check_emby_exists": history.check_emby_exists if history.check_emby_exists is not None else False,
                "calculate_hash": history.calculate_hash if history.calculate_hash is not None else False,
                "clean_empty_dir": history.clean_empty_dir if history.clean_empty_dir is not None else False,
                "trigger_strm": history.trigger_strm if history.trigger_strm is not None else False,
                "subset_subtitles": history.subset_subtitles if history.subset_subtitles is not None else False,
                "pure_move": bool(history.pure_move),
                "use_recognized_manifest": history.use_recognized_manifest if history.use_recognized_manifest is not None else False,
                "source_via": history.source_via or _infer_path_via(source_path),
                "target_via": history.target_via or _infer_path_via(history.target_dir),
                "ignore_history": True,
                "name": f"重试整理 (历史#{history_id})"
            }
            if retry_from_target:
                # 文件实际位于原目标位置：源域/源目录切到该位置，识别输入换回源文件原名
                task["source_via"] = target_via or _infer_path_via(target_path)
                task["source_dir"] = os.path.dirname(target_path)
                task["recog_name_override"] = v_file
                task["recog_original_path"] = source_path
            await log_task(task_id, f"📋 使用历史快照配置 | 规则: {history.rule_id} | 目标: {history.target_dir} | 操作: {action_type}")
        else:
            # 旧数据：回退到 organize_tasks 配置匹配
            matched_task = _match_task_from_config(source_path)
            if not matched_task:
                await log_task(task_id, "❌ 未找到源路径所属的整理任务配置", "ERROR")
                await log_task(task_id, "（请在「整理任务」中配置包含此源路径的任务后重试）", "WARN")
                await log_task(task_id, "🏁 重试结论：失败 — 旧记录无配置快照，且没有任何整理任务的源目录能匹配此路径", "ERROR")
                await finish_task(task_id, "error")
                return
            task = copy.deepcopy(matched_task)
            task["ignore_history"] = True
            if action_type:
                task["action_type"] = action_type
            if retry_from_target:
                task["source_via"] = target_via or _infer_path_via(target_path)
                task["source_dir"] = os.path.dirname(target_path)
                task["recog_name_override"] = v_file
                task["recog_original_path"] = source_path
            await log_task(task_id, f"📋 使用任务配置(回退匹配): {matched_task.get('name', '未命名')} | 操作: {action_type}")

        # 重试 = 重新识别：关闭智能记忆，避免命中上次落库的（可能是错误的）指纹缓存
        # 纯搬运不识别，跳过这一步
        if not task.get("pure_move"):
            task["series_fingerprint"] = False
            await log_task(task_id, "🧠 已关闭智能记忆，按源文件名重新识别（不沿用上次识别结果）")

        # 3. 加载上下文并执行
        context = FileProcessor.load_context(task)
        if not context["rule"] and not task.get("pure_move"):
            await log_task(task_id, f"❌ 重命名规则未找到: {task.get('rule_id')}", "ERROR")
            await log_task(task_id, "🏁 重试结论：失败 — 历史快照引用的重命名规则已不存在，请检查规则配置", "ERROR")
            await finish_task(task_id, "error")
            return

        context["dir_cache"] = set()

        results = await FileProcessor.organize_video_file(
            target_path if retry_from_target else source_path,
            task, context, dry_run=False, task_id=task_id
        )

        # 4. 汇总结果
        success_count = 0
        skip_count = 0
        error_count = 0
        for r in results:
            status = r.get("status")
            rtype = r.get("type")
            if status == "success":
                success_count += 1
            elif rtype == "skip" or status in ("skip", "skipped"):
                skip_count += 1
                await log_task(task_id, f"⏭️ 跳过: {r.get('reason', '未知原因')}", "WARN")
            elif status == "error":
                error_count += 1
                await log_task(task_id, f"❌ 失败: {r.get('msg', '未知错误')}", "ERROR")

        if error_count > 0 and success_count == 0:
            await log_task(task_id, f"🏁 重试结论：失败 — {error_count} 项处理失败，详见上方错误日志", "ERROR")
            await finish_task(task_id, "error")
        elif success_count > 0:
            removed_old = False
            try:
                async with db.session_scope():
                    from sqlmodel import select as _select
                    # 标记本次重试产生的新记录（历史页据此显示「重试」徽标）
                    new_source = target_path if retry_from_target else source_path
                    stmt = _select(OrganizeHistory).where(
                        OrganizeHistory.source_path == new_source
                    ).order_by(OrganizeHistory.processed_at.desc())
                    created = await db.first(OrganizeHistory, stmt)
                    if created:
                        created.is_retry = True
                        await db.save(created, audit=False)
                    # 改用目标文件重试成功：原记录（标题已证伪、target_path 已失效）被本次结果取代，
                    # 删除以保持一个文件一条记录且始终指向当前位置（与整理流程按 source_path 去重的语义一致）
                    if retry_from_target:
                        superseded = await db.get(OrganizeHistory, history_id)
                        if superseded:
                            await db.delete(superseded, audit=False)
                            removed_old = True
            except Exception as e:
                logger.warning(f"重试后处理整理历史失败 (#{history_id}): {e}")
            if removed_old:
                await log_task(task_id, f"🧹 已移除被本次重试取代的旧历史记录 (#{history_id})")
            await log_task(task_id, f"✅ 重试完成: 成功 {success_count} 项，跳过 {skip_count} 项")
            new_target = next((r.get("target") for r in results if r.get("status") == "success" and r.get("target")), None)
            if new_target:
                await log_task(task_id, f"🏁 重试结论：成功 — {title_hint} 现位于 {new_target}")
            else:
                await log_task(task_id, f"🏁 重试结论：成功 {success_count} 项")
            await finish_task(task_id, "completed")
        elif skip_count > 0 and retry_from_target:
            # 重试无变化（识别结果与当前一致，新目标即文件当前位置）：移除本次产生的冗余跳过记录，保留原记录
            try:
                async with db.session_scope():
                    from sqlmodel import select as _select
                    stmt = _select(OrganizeHistory).where(
                        OrganizeHistory.source_path == target_path
                    ).order_by(OrganizeHistory.processed_at.desc())
                    redundant = await db.first(OrganizeHistory, stmt)
                    if redundant and redundant.status == "skipped":
                        await db.delete(redundant, audit=False)
            except Exception as e:
                logger.warning(f"清理重试产生的冗余跳过记录失败: {e}")
            await log_task(task_id, "🏁 重试结论：无变化 — 识别结果与当前一致，文件无需移动，已保留原历史记录")
            await finish_task(task_id, "skipped")
        else:
            await log_task(task_id, "🏁 重试结论：无结果 — 本次未产生任何操作")
            await finish_task(task_id, "skipped")

    except Exception as e:
        logger.error(f"重试整理历史 {history_id} 时异常: {str(e)}", exc_info=True)
        try:
            await log_task(task_id, f"❌ 异常: {str(e)}", "ERROR")
            await log_task(task_id, "🏁 重试结论：失败 — 执行过程发生异常，详见上方日志", "ERROR")
            await finish_task(task_id, "error")
        except Exception:
            pass


@router.post("/api/organize/history/{history_id}/retry", summary="重试单条整理历史")
async def retry_organize_history(history_id: int):
    """
    根据历史记录重新执行识别+整理流程。
    优先使用历史记录中保存的任务配置快照（rule_id/target_dir 等），
    若为旧数据则回退到 organize_tasks 配置的 source_dir 前缀匹配。
    始终绕过历史去重检查。
    任务匹配与执行均在后台 _retry_history_runner 中完成，匹配失败会在任务历史日志中显示。
    """
    from database import db
    from models import OrganizeHistory
    import os

    try:
        async with db.session_scope():
            history = await db.get(OrganizeHistory, history_id)
            if not history:
                raise HTTPException(status_code=404, detail="记录不存在")
            source_path = history.source_path
            target_path = history.target_path
            source_via = history.source_via
            target_via = history.target_via
            action_type = history.action_type or "move"
            title_hint = history.title or history.filename

        # 预检查：源与目标都确认不到时才立即失败（移动类操作源缺失属预期，目标走 CD2 gRPC 检查）
        if not await _path_exists_via(source_path, source_via):
            if not (target_path and await _path_exists_via(target_path, target_via)):
                return {
                    "success": False,
                    "message": (
                        f"源文件已不存在: {source_path}，"
                        f"且未能确认目标文件存在: {target_path or '记录无目标路径'}"
                        f"（可能已被再次移动或删除；若是 CD2 路径，检查失败原因见后端日志）"
                    )
                }

        # 启动后台任务，任务配置匹配与执行统一在 runner 中完成
        task_id = f"retry_{uuid.uuid4().hex[:12]}"
        asyncio.create_task(_retry_history_runner(history_id, task_id))

        logger.debug(f"启动重试任务: history_id={history_id}, task_id={task_id}")
        return {
            "success": True,
            "task_id": task_id,
            "message": f"重试已启动: {title_hint}（操作方式: {action_type}）— 进度与结论见「任务中心 → 重试」"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"启动重试任务失败: {str(e)}", exc_info=True)
        return {"success": False, "message": str(e)}


# ---------- 整理历史 STRM 联动（单条独立生成 / 按筛选批量生成） ----------

class StrmLinkRequest(BaseModel):
    history_ids: List[int] = []       # 单条/显式指定记录
    select_all: bool = False          # true: 按筛选条件批量（status/search/top/days/时间范围）
    status: Optional[str] = None
    search: Optional[str] = None
    top: Optional[int] = None         # 最近 N 条（按整理时间倒序）
    days: Optional[int] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    count_only: bool = False          # 仅返回命中数量，不执行

async def _strm_link_runner(records: List[dict], task_id: str):
    """
    批量补跑 STRM 联动：对整理历史的目标文件匹配 STRM 任务并执行单文件处理
    （生成 STRM + copy_meta 同步源目录元数据/字幕），与整理联动行为一致。
    """
    from strm.constants import VIDEO_EXTENSIONS
    from organizer_core.processor import FileProcessor

    success_count = skip_count = error_count = unmatched_count = 0
    total = len(records)
    try:
        await start_task(task_id, "STRM", f"[历史联动] {total} 条记录")
        await log_task(task_id, f"🚀 开始历史 STRM 联动，共 {total} 条记录")

        config = ConfigManager.get_config()
        strm_tasks = config.get("strm_tasks", [])
        all_clients = {c.get("id"): c for c in config.get("download_clients", [])}

        if not strm_tasks:
            await log_task(task_id, "❌ 未配置任何 STRM 任务，无法联动", "ERROR")
            await finish_task(task_id, "error", stats={"errors": total, "message": "未配置 STRM 任务"})
            return

        for idx, rec in enumerate(records, 1):
            target_path = rec.get("target_path") or ""
            filename = rec.get("filename") or os.path.basename(target_path)
            try:
                if os.path.splitext(target_path)[1].lower() not in VIDEO_EXTENSIONS:
                    unmatched_count += 1
                    await log_task(task_id, f"⏭️ [{idx}/{total}] 跳过（目标不是视频文件）: {filename}", "WARN")
                    continue

                clean_cloud_path = "/" + target_path.lstrip("/")
                matched_any = False
                for task in strm_tasks:
                    if not task.get("webhook_enabled", True):
                        continue
                    src_root = task.get("source_path") or task.get("source_dir")
                    if not src_root:
                        continue

                    client_id = task.get("cd2_client_id")
                    client_conf = all_clients.get(client_id, {})
                    if not client_id and len(all_clients) == 1:
                        client_conf = list(all_clients.values())[0]
                    mapping_root = (task.get("cd2_mapping_path") or client_conf.get("mount_path") or "").strip().rstrip("/")

                    # 双坐标系匹配（与 CD2 Webhook 一致）：云目标按云路径匹配，本地/挂载目标按映射路径匹配
                    cloud_match = rec.get("target_via") == "cd2" and clean_cloud_path.startswith(os.path.normpath(src_root))
                    local_match = (os.path.normpath(mapping_root + clean_cloud_path).startswith(os.path.normpath(src_root))
                                   or target_path.startswith(os.path.normpath(src_root)))
                    if not (cloud_match or local_match):
                        continue

                    task_name = task.get("name", "未命名")
                    # cd2_api 任务使用云路径坐标系，其余使用记录中的目标路径
                    if task.get("sync_mode") == "cd2_api" and rec.get("target_via") == "cd2":
                        process_path = clean_cloud_path
                    else:
                        process_path = target_path

                    matched_any = True
                    res = await FileProcessor._process_strm_and_notify(process_path, task, task_id, notify=False)
                    status = (res or {}).get("status")
                    if status == "success":
                        success_count += 1
                        await log_task(task_id, f"✅ [{idx}/{total}] [{task_name}] {filename}")
                    elif status == "skipped":
                        skip_count += 1
                        await log_task(task_id, f"⏭️ [{idx}/{total}] [{task_name}] {filename}（已存在）")
                    else:
                        error_count += 1
                        await log_task(task_id, f"❌ [{idx}/{total}] [{task_name}] {filename} -> {(res or {}).get('message', '处理失败')}", "ERROR")

                if not matched_any:
                    unmatched_count += 1
                    await log_task(task_id, f"⏭️ [{idx}/{total}] 未命中任何 STRM 任务: {target_path}", "WARN")
            except Exception as e:
                error_count += 1
                logger.error(f"历史联动单条处理异常: {rec}", exc_info=True)
                await log_task(task_id, f"❌ [{idx}/{total}] {filename} 异常: {str(e)}", "ERROR")
            await asyncio.sleep(0.2)

        summary = f"历史联动完成: 成功 {success_count} | 跳过 {skip_count} | 失败 {error_count} | 未匹配 {unmatched_count}"
        await log_task(task_id, f"🎯 {summary}")
        final_status = "error" if (error_count > 0 and success_count == 0) else "completed"
        await finish_task(task_id, final_status, processed=success_count + skip_count, stats={
            "success": success_count, "skipped": skip_count,
            "errors": error_count, "unmatched": unmatched_count,
        })
    except Exception as e:
        logger.error(f"历史 STRM 联动异常: {e}", exc_info=True)
        try:
            await log_task(task_id, f"❌ 异常: {str(e)}", "ERROR")
            await finish_task(task_id, "error", stats={
                "success": success_count, "skipped": skip_count,
                "errors": error_count, "message": str(e),
            })
        except Exception:
            pass

@router.post("/api/organize/history/strm_link", summary="按整理历史生成 STRM")
async def strm_link_history(request: StrmLinkRequest):
    """
    根据整理历史的目标路径补跑 STRM 联动（生成 STRM + 同步源目录元数据/字幕），
    等价于整理时自动联动，避免全库遍历。
    - history_ids: 显式指定的历史记录 ID 列表（单条独立生成传一个元素即可）
    - select_all: 按筛选条件（status/search/days/时间范围）批量执行
    - count_only: 仅返回命中数量（前端确认用）
    始终限定：状态为成功/跳过 且 有目标路径的记录。
    """
    from database import db
    from models import OrganizeHistory
    from sqlmodel import select

    try:
        async with db.session_scope():
            if request.history_ids:
                stmt = select(OrganizeHistory).where(OrganizeHistory.id.in_(request.history_ids))
            elif request.select_all:
                stmt = select(OrganizeHistory).order_by(OrganizeHistory.processed_at.desc())
                if request.top:
                    stmt = stmt.limit(request.top)  # 最近 N 条
                stmt = _apply_history_filters(stmt, request.status, request.search,
                                              request.days, request.start_date, request.end_date)
            else:
                return {"success": False, "message": "请指定记录 ID 或开启按筛选批量"}
            rows = await db.all(OrganizeHistory, stmt)

        # 强制范围：成功/跳过 + 有目标路径（failed 目标可能不存在）
        records = [h for h in rows if h.status in ("success", "skipped") and h.target_path]

        if request.count_only:
            return {"success": True, "matched": len(records)}

        if not records:
            return {"success": False, "message": "没有可处理的记录（需为成功/跳过状态且有目标路径）"}

        task_id = f"strmlink_{uuid.uuid4().hex[:12]}"
        # 传纯 dict，避免跨协程持有 ORM 对象；target_via 兜底推断
        payload = [{
            "target_path": h.target_path,
            "filename": h.filename,
            "title": h.title,
            "target_via": h.target_via or _infer_path_via(h.target_path),
        } for h in records]
        asyncio.create_task(_strm_link_runner(payload, task_id))

        logger.debug(f"启动历史 STRM 联动: {len(payload)} 条记录, task_id={task_id}")
        return {"success": True, "task_id": task_id, "matched": len(payload)}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"启动历史 STRM 联动失败: {str(e)}", exc_info=True)
        return {"success": False, "message": str(e)}





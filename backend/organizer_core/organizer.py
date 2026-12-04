import os
import json
import re
import asyncio
import threading
import logging
from typing import Dict, Any, Generator, List

logger = logging.getLogger(__name__)

from .executor import FileExecutor
from .processor import FileProcessor

class Organizer:
    VIDEO_EXTS = ['.mkv', '.mp4', '.avi', '.mov', '.ts', '.wmv', '.flv', '.m2ts']
    _STOPPED_TASKS = set()

    @staticmethod
    def stop_task(task_id: str):
        Organizer._STOPPED_TASKS.add(task_id)

    @staticmethod
    def _walk_recursive(source_dir: str, ignore_file_regex: List[str], ignore_dir_regex: List[str], 
                     dir_exists_cache: set, queue: list, lock: threading.Lock, 
                     event: threading.Event, max_batch: int, should_stop_func) -> bool:
        """
        使用 os.scandir 递归遍历目录
        批量扫描模式：扫描满一批后等待处理
        返回 True 表示应该停止扫描
        """
        try:
            with os.scandir(source_dir) as entries:
                dirs = []
                for entry in entries:
                    name = entry.name
                    
                    if name.startswith('.'):
                        continue
                    
                    if entry.is_dir(follow_symlinks=False):
                        dirs.append(name)
                    elif entry.is_file(follow_symlinks=False):
                        f_path = os.path.join(source_dir, name)
                        
                        if ignore_file_regex and Organizer._is_regex_match(name, ignore_file_regex):
                            continue
                        
                        ext = os.path.splitext(name)[1].lower()
                        if ext in Organizer.VIDEO_EXTS:
                            while True:
                                with lock:
                                    if len(queue) < max_batch:
                                        queue.append(f_path)
                                        break
                                
                                if should_stop_func():
                                    return True
                                
                                event.clear()
                                while not event.wait(timeout=0.1):
                                    if should_stop_func():
                                        return True
                            
                            if should_stop_func():
                                return True
        except (PermissionError, OSError):
            pass
        
        for d in dirs:
            if ignore_dir_regex and Organizer._is_regex_match(d, ignore_dir_regex):
                continue
            
            if should_stop_func():
                return True
            
            if Organizer._walk_recursive(os.path.join(source_dir, d), ignore_file_regex, 
                                       ignore_dir_regex, dir_exists_cache, queue, 
                                       lock, event, max_batch, should_stop_func):
                return True
        
        return False

    @staticmethod
    def _walk_recursive_cd2(source_dir: str, ignore_file_regex: List[str], ignore_dir_regex: List[str],
                            queue: list, lock: threading.Lock, scan_event: threading.Event, should_stop) -> None:
        """
        CD2 云源扫描：通过 gRPC GetSubFiles 递归遍历（免挂载）。
        产物与本地扫描一致（路径字符串队列）。
        """
        try:
            from config_manager import ConfigManager
            from clients.manager import ClientManager
            config = ConfigManager.get_config()
            cd2_conf = next((c for c in config.get("download_clients", []) if c.get("type") == "cd2"), None)
            if not cd2_conf:
                logger.error("✨ [整理] CD2 云源扫描失败: 未配置 CD2 客户端")
                return
            client = ClientManager.get_client(cd2_conf.get("id"))
            if not client:
                logger.error("✨ [整理] CD2 云源扫描失败: 客户端初始化失败")
                return

            files = client.walk_files(source_dir, video_exts=Organizer.VIDEO_EXTS,
                                      ignore_regex=(ignore_file_regex or []) + (ignore_dir_regex or []))
            logger.info(f"✨ [整理] CD2 云源扫描完成: {len(files)} 个视频文件")
            for f in files:
                if should_stop():
                    return
                with lock:
                    queue.append(f["path"])
                scan_event.set()
        except Exception as e:
            logger.error(f"✨ [整理] CD2 云源扫描异常: {e}")

    @staticmethod
    async def run_task(task: Dict[str, Any], dry_run: bool = True, task_id: str = None) -> Generator[str, None, None]:
        """
        流式执行整理任务。
        批量扫描模式：扫描满一批后处理，处理完继续扫描
        """
        if task_id and task_id in Organizer._STOPPED_TASKS:
            Organizer._STOPPED_TASKS.remove(task_id)

        context = FileProcessor.load_context(task)
        if not context["rule"] and not task.get("pure_move"):
            yield json.dumps({"type": "error", "message": f"Rule {task.get('rule_id')} not found"}) + "\n"
            return

        source_dir = task.get("source_dir")
        ignore_file_regex = task.get("ignore_file_regex", [])
        ignore_dir_regex = task.get("ignore_dir_regex", [])
        
        dir_exists_cache = set()
        context["dir_cache"] = dir_exists_cache
        
        processed_count = 0
        start_msg = f"开始任务: {task.get('name', '手动整理')}"
        logger.info(f"✨ [整理] {start_msg}")
        yield json.dumps({"type": "start", "message": start_msg}) + "\n"

        def should_stop():
            return task_id in Organizer._STOPPED_TASKS

        max_batch = 50
        file_queue = []
        queue_lock = threading.Lock()
        scan_event = threading.Event()
        scan_event.set()
        scan_done = False

        def scan_wrapper():
            nonlocal scan_done
            if task.get("source_via", "local") == "cd2":
                Organizer._walk_recursive_cd2(
                    source_dir, ignore_file_regex, ignore_dir_regex,
                    file_queue, queue_lock, scan_event, should_stop
                )
            else:
                Organizer._walk_recursive(
                    source_dir, ignore_file_regex, ignore_dir_regex,
                    dir_exists_cache, file_queue, queue_lock, scan_event, max_batch, should_stop
                )
            scan_done = True
            scan_event.set()

        scan_task = asyncio.create_task(asyncio.to_thread(scan_wrapper))
        
        try:
            while True:
                if should_stop():
                    break
                
                batch_to_process = []
                with queue_lock:
                    if file_queue:
                        batch_to_process = file_queue[:]
                        file_queue.clear()
                    scan_event.set()
                
                if batch_to_process:
                    for f_path in batch_to_process:
                        if should_stop():
                            break
                        
                        if ignore_file_regex and Organizer._is_regex_match(os.path.basename(f_path), ignore_file_regex):
                            yield json.dumps({"type": "skip", "skip_type": "regex_match", "source": f_path, "reason": "匹配文件忽略正则"}) + "\n"
                            continue
                        
                        results = await FileProcessor.organize_video_file(f_path, task, context, dry_run, task_id=task_id)
                        should_rate_limit = True
                        for res in results:
                            yield json.dumps(res) + "\n"
                            if res.get("status") in ["success", "preview"]:
                                processed_count += 1
                            if res.get("type") == "skip":
                                skip_type = res.get("skip_type")
                                skip_rate_limit = task.get("skip_rate_limit", False)
                                skip_rate_limit_types = task.get("skip_rate_limit_types", [])
                                logger.debug(f"skip_type={skip_type}, enabled={skip_rate_limit}, types={skip_rate_limit_types}")
                                if skip_rate_limit and skip_type and skip_type in skip_rate_limit_types:
                                    should_rate_limit = False
                                    logger.debug(f"命中规则: {skip_type}，跳过限流等待")
                        
                        if should_rate_limit:
                            interval = float(task.get("process_interval", 0))
                            if interval > 0:
                                await asyncio.sleep(interval)
                
                if scan_done:
                    with queue_lock:
                        if not file_queue:
                            break
                
                await asyncio.sleep(0.01)
        finally:
            if not scan_task.done():
                scan_task.cancel()
                try:
                    await scan_task
                except asyncio.CancelledError:
                    pass

        if should_stop():
            logger.info(f"✨ [整理] 任务已停止")
            yield json.dumps({"type": "error", "message": "任务已手动停止"}) + "\n"
            Organizer._STOPPED_TASKS.remove(task_id)
            return

        logger.info(f"✨ [整理] 完成，共处理 {processed_count} 个项目")
        yield json.dumps({"type": "finish", "count": processed_count}) + "\n"

    @staticmethod
    async def execute_batch(items: List[Dict[str, Any]], conflict_mode: str, task_id: str = None) -> Generator[str, None, None]:
        processed = 0
        dir_cache = set()
        yield json.dumps({"type": "start", "message": "开始执行正式任务"}) + "\n"
        for item in items:
            if task_id and task_id in Organizer._STOPPED_TASKS:
                yield json.dumps({"type": "error", "message": "批处理任务已手动停止"}) + "\n"
                Organizer._STOPPED_TASKS.remove(task_id)
                return

            await asyncio.sleep(0.01)

            src, dst, action = item.get("source"), item.get("target"), item.get("action", "move")
            res = await FileExecutor.execute_action(
                src, dst, action, conflict_mode, dir_cache,
                source_via=item.get("source_via", "local"),
                target_via=item.get("target_via", "local"),
            )
            
            if res == "success":
                processed += 1
                logger.debug(f"成功{action}: {os.path.basename(src)} -> {os.path.basename(dst)}")
            else:
                 logger.error(f"{action}失败: {os.path.basename(src)} -> {FileExecutor.get_status_message(res)}")

            yield json.dumps({
                "type": "item", "status": "success" if res == "success" else "error", 
                "source": src, "target": dst, "msg": FileExecutor.get_status_message(res)
            }) + "\n"
        
        logger.debug(f"物理操作执行完毕，共成功处理 {processed} 个文件")
        yield json.dumps({"type": "finish", "count": processed}) + "\n"

    @staticmethod
    def _is_regex_match(text: str, patterns: List[str]) -> bool:
        if not patterns: return False
        for p in patterns:
            if not p: continue
            try:
                if re.search(p, text, re.I): return True
            except: pass
        return False

    @staticmethod
    async def organize_video_file(v_path: str, task: Dict[str, Any], context: Dict[str, Any] = None, dry_run: bool = True, task_id: str = None) -> List[Dict[str, Any]]:
        return await FileProcessor.organize_video_file(v_path, task, context, dry_run, task_id=task_id)

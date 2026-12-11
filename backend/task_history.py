import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any

from sqlalchemy import select, delete, or_, update
from sqlalchemy.sql import func

from database import db
from models import TaskRecord

logger = logging.getLogger("TaskHistory")

_log_buffer: Dict[str, List[Dict]] = {}
MAX_LOGS_PER_TASK = 500

# 本进程的启动时刻：用于区分「本进程正在执行的任务」与「上一个进程遗留的孤儿记录」。
# task_records.started_at 由 Python 侧 datetime.now() 写入（models.TaskRecord 的
# default_factory），与本值同为本地时间，可直接比较；本模块在进程启动早期即被导入，
# 因此该时间点早于任何任务记录。
_PROCESS_STARTED_AT = datetime.now()


def process_started_at() -> datetime:
    """当前进程的启动时刻（判定孤儿运行记录的基准）"""
    return _PROCESS_STARTED_AT


async def recover_orphan_running_tasks(module: Optional[str] = None) -> int:
    """回收上一个进程遗留的 running 记录（标记为 error 并补 finished_at）。

    进程被杀（重启 / OOM / 部署 / 容器重启）时，正在执行的任务来不及写
    finished_at，记录会永远停在 running。任务计划页据此判断「是否已在运行」，
    于是任何一次手动执行都会被永久拒绝为 409「该任务正在运行中，请稍后再试」。

    本进程刚启动，started_at 早于本进程启动时刻的记录不可能还在运行，
    因此可以安全收尾。module 为空时回收全部模块。

    :return: 被回收的记录条数
    """
    conditions = [
        TaskRecord.status == "running",
        or_(TaskRecord.started_at.is_(None), TaskRecord.started_at < _PROCESS_STARTED_AT),
    ]
    if module:
        conditions.append(TaskRecord.module == module)

    async with db.session_scope(force_new=True):
        result = await db.session.execute(
            update(TaskRecord)
            .where(*conditions)
            .values(status="error", finished_at=datetime.now())
        )
        await db.session.commit()
        count = result.rowcount or 0

    if count:
        logger.warning(
            f"[任务记录] ♻️ 已回收 {count} 条进程中断遗留的 running 记录"
            f"（{module or '全部模块'}）→ error"
        )
    return count


async def start_task(task_id: str, module: str, name: str = None, biz_task_id: str = None):
    async with db.session_scope(force_new=True):
        record = TaskRecord(task_id=task_id, module=module, name=name, biz_task_id=biz_task_id, logs=[])
        db.session.add(record)
        await db.session.commit()
    _log_buffer[task_id] = []

    # 推送事件：任务记录变更
    try:
        from event_broadcaster import EventBroadcaster
        await EventBroadcaster.broadcast_task_record({
            "task_id": task_id,
            "module": module,
            "name": name,
            "biz_task_id": biz_task_id,
            "status": "running",
            "started_at": datetime.now().isoformat(),
            "action": "start"
        })
    except Exception:
        pass

async def log_task(task_id: str, message: str, level: str = "INFO"):
    if task_id not in _log_buffer:
        _log_buffer[task_id] = []
    
    log_entry = {
        "time": datetime.now().strftime("%H:%M:%S.%f")[:-3],
        "level": level,
        "message": message
    }
    logs = _log_buffer[task_id]
    logs.append(log_entry)
    
    if len(logs) > MAX_LOGS_PER_TASK:
        _log_buffer[task_id] = logs[-MAX_LOGS_PER_TASK:]

    # 推送实时日志（只有有 WS 订阅者时才会实际发送）
    try:
        from event_broadcaster import EventBroadcaster
        await EventBroadcaster.broadcast_task_log(task_id, log_entry)
    except Exception:
        pass

async def finish_task(task_id: str, status: str, processed: int = 0, stats: Dict[str, Any] = None):
    logs = _log_buffer.pop(task_id, [])
    
    async with db.session_scope(force_new=True):
        result = await db.session.execute(
            select(TaskRecord).where(TaskRecord.task_id == task_id)
        )
        record = result.scalar_one_or_none()
        if record:
            record.status = status
            record.finished_at = datetime.now()
            record.processed = processed
            record.logs = logs[-MAX_LOGS_PER_TASK:]
            if stats:
                record.stats = stats
            db.session.add(record)
            await db.session.commit()

    # 推送事件：任务记录变更 + 服务状态
    try:
        from event_broadcaster import EventBroadcaster
        await EventBroadcaster.broadcast_task_record({
            "task_id": task_id,
            "module": record.module if record else None,
            "status": status,
            "finished_at": datetime.now().isoformat(),
            "processed": processed,
            "action": "finish"
        })
        # 任务结束后顺带推送服务状态（因为服务状态页需要反映最新运行情况）
        await EventBroadcaster.broadcast_services_status({"_refresh": True})
    except Exception:
        pass

async def get_task_list(limit: int = 50, offset: int = 0, module: str = None, search: str = None, biz_task_id: str = None) -> List[Dict]:
    async with db.session_scope(force_new=True):
        query = select(TaskRecord).order_by(TaskRecord.started_at.desc()).limit(limit).offset(offset)
        if module:
            query = query.where(TaskRecord.module == module)
        if biz_task_id:
            query = query.where(TaskRecord.biz_task_id == biz_task_id)
        if search:
            # 同时匹配任务名称与 task_id（联动记录中心按 task_id 跳转时靠这个命中）
            query = query.where(or_(
                TaskRecord.name.ilike(f"%{search}%"),
                TaskRecord.task_id.ilike(f"%{search}%"),
            ))
        result = await db.session.execute(query)
        records = result.scalars().all()
        return [{
            "id": r.id,
            "task_id": r.task_id,
            "module": r.module,
            "name": r.name,
            "biz_task_id": r.biz_task_id,
            "status": r.status,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            "processed": r.processed,
            "log_count": len(r.logs) if r.logs else 0,
            "stats": r.stats or {}
        } for r in records]

async def get_task_detail(task_id: str) -> Optional[Dict]:
    async with db.session_scope(force_new=True):
        result = await db.session.execute(
            select(TaskRecord).where(TaskRecord.task_id == task_id)
        )
        record = result.scalar_one_or_none()
        if not record:
            return None

        # 任务运行中：从内存缓冲读取实时日志（数据库中的 logs 此时还是空的）
        if record.status == "running" and task_id in _log_buffer:
            logs = _log_buffer[task_id]
        else:
            logs = record.logs or []

        return {
            "id": record.id,
            "task_id": record.task_id,
            "module": record.module,
            "name": record.name,
            "biz_task_id": record.biz_task_id,
            "status": record.status,
            "started_at": record.started_at.isoformat() if record.started_at else None,
            "finished_at": record.finished_at.isoformat() if record.finished_at else None,
            "processed": record.processed,
            "logs": logs,
            "stats": record.stats or {}
        }

async def delete_task(task_id: str) -> bool:
    async with db.session_scope(force_new=True):
        result = await db.session.execute(
            delete(TaskRecord).where(TaskRecord.task_id == task_id)
        )
        await db.session.commit()
        return result.rowcount > 0

async def cleanup_old_tasks(max_records: int = 500, max_days: int = 30):
    async with db.session_scope(force_new=True):
        # 联动记录台账引用的任务记录不清理（台账 90 天保留期内，事件详情的内嵌日志依赖它们）
        referenced_task_ids = set()
        try:
            from models import WebhookEvent
            res = await db.session.execute(
                select(WebhookEvent.task_id).where(WebhookEvent.task_id.is_not(None))
            )
            referenced_task_ids.update(r[0] for r in res.all())
            res2 = await db.session.execute(
                select(WebhookEvent.related_task_ids).where(WebhookEvent.related_task_ids.is_not(None))
            )
            for (arr,) in res2.all():
                referenced_task_ids.update(arr or [])
        except Exception:
            pass

        limit_date = datetime.now() - timedelta(days=max_days)
        deleted_time = await db.session.execute(
            delete(TaskRecord).where(
                TaskRecord.started_at < limit_date,
                *([TaskRecord.task_id.not_in(referenced_task_ids)] if referenced_task_ids else [])
            )
        )

        subq = select(TaskRecord.id).order_by(TaskRecord.started_at.desc()).limit(max_records)
        deleted_count = await db.session.execute(
            delete(TaskRecord).where(
                TaskRecord.id.not_in(subq),
                *([TaskRecord.task_id.not_in(referenced_task_ids)] if referenced_task_ids else [])
            )
        )

        await db.session.commit()
        return deleted_time.rowcount + deleted_count.rowcount

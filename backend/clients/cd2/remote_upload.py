import hashlib
import logging
import os
import posixpath
import threading
import time
import uuid
from typing import Dict, Any, Optional

from logger import log_audit
from .errors import grpc_error_details

logger = logging.getLogger(__name__)

# UploadFileInfo.Status 终态: Cancelled=2, Skipped=6, Finish=5, Error=9, FatalError=10
_TERMINAL_STATUS = {2, 5, 6, 9, 10}
_STATUS_TEXT = {
    0: "等待预处理", 1: "预处理中", 2: "已取消", 3: "传输中", 4: "暂停",
    5: "完成", 6: "已跳过", 7: "排队中", 8: "已忽略", 9: "错误", 10: "致命错误",
}

# CloudDriveFile.HashType: Unknown=0, Md5=1, Sha1=2, PikPakSha1=3
HASH_MD5, HASH_SHA1, HASH_PIKPAK = 1, 2, 3

_POLL_TIMEOUT = 25          # 浏览器长轮询等待时长（秒）
_RANGE_TIMEOUT = 300        # 等待浏览器回传分块的超时（秒）
_HASH_PROGRESS_INTERVAL = 16 * 1024 * 1024  # 哈希进度上报间隔（字节）

# 秒传模式判定参数
# 判定只看任务状态：进入"传输中"(Transfer)=未命中立即取消；Finish=秒传命中。
# 哈希上报后主动轮询 GetUploadFileList 兜底，防状态推送丢失
_RAPID_POLL_INTERVAL = 20    # 轮询间隔（秒）
_RAPID_WAIT_LIMIT = 7200     # 等待秒传决策的硬上限（秒），正常不会触发

# 普通上传（rapid_mode=off）的空闲兜底：
# 任务列表只保留进行中的任务，条目消失既可能是完成也可能是失败/被取消。
# CD2 走传输管理上传：上传未完成（中断/取消/被移除）时云端查不到目标文件，
# 因此以"目标文件在不在"作为唯一判据（不做体积比较），不能原地空等。
_IDLE_WARN = 90              # 静默多久后开始轮询任务列表并告警（秒）
_STALL_LIMIT = 1800          # 服务端完全静默且结果无法判定的硬上限（秒），超时判失败
_VANISH_RECHECK_DELAY = 10   # 任务消失后云端查不到文件时的复查等待（秒），防目录索引滞后误判

# 磁盘源上传失败重试：网络中断（如路由器重新拨号、OSS 分块请求失败）属于
# 瞬时错误，重试前取消 CD2 端残留上传任务，从头开新会话。
# 退避间隔需覆盖一次 PPPoE 重新拨号（约 30s~2min），故 30s 起步指数退避
_UPLOAD_ATTEMPTS = 3         # 总尝试次数（首次 + 2 次重试）
_UPLOAD_RETRY_DELAY = 30     # 首次重试间隔（秒），后续翻倍
# CD2 上传任务列表中的非终态状态（Wait/Preprocessing/Transfer/Pause/Inqueue）
_NON_TERMINAL_UPLOAD_STATUS = {0, 1, 3, 4, 7}

# 收尾时需要主动取消的任务状态：除进行中外还包含 Error(9)/FatalError(10)。
# CD2 会把失败任务留在上传任务列表里（GetUploadFileList 非 getAll 也能查到），
# 条目占着目标路径时同路径再次发起会话会直接拿到 "Upload session not found" 秒败，
# 于是一次失败会让该路径永久传不上去。所以失败收尾必须把条目取消掉。
_STALE_UPLOAD_STATUS = _NON_TERMINAL_UPLOAD_STATUS | {9, 10}


def _get_device_id() -> str:
    """持久化 device_id。协议要求跨重启复用，服务器借此替换通道并重放未完成请求。"""
    from .proto_loader import GEN_DIR
    path = os.path.join(GEN_DIR, "device_id")
    try:
        with open(path, "r") as f:
            device_id = f.read().strip()
            if device_id:
                return device_id
    except Exception:
        pass
    device_id = uuid.uuid4().hex
    try:
        os.makedirs(GEN_DIR, exist_ok=True)
        with open(path, "w") as f:
            f.write(device_id)
    except Exception:
        pass
    return device_id


def _pikpak_segment_size(size: int) -> int:
    """PikPakSha1 官方分段规则"""
    if size <= 128 * 1024 * 1024:
        return 256 * 1024
    if size <= 256 * 1024 * 1024:
        return 512 * 1024
    if size <= 512 * 1024 * 1024:
        return 1024 * 1024
    return 2048 * 1024


def _emit_log_cb(log_cb, message: str, level: str = "INFO") -> None:
    """调用上传进度回调（供整理任务把「CD2上传」进度回灌到任务中心）。

    回调可能在 channel 线程或上传线程中触发，异常一律吞掉，绝不影响上传主流程。
    """
    if not log_cb:
        return
    try:
        log_cb(message, level)
    except Exception:
        pass


def _human_bytes(n) -> str:
    """字节数转可读大小（用于上传结果与均速展示）"""
    try:
        n = float(n)
    except Exception:
        return str(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{int(n)}B" if unit == "B" else f"{n:.2f}{unit}"
        n /= 1024
    return f"{n:.2f}TB"


def _human_duration(sec) -> str:
    """秒数转可读时长"""
    try:
        sec = max(0.0, float(sec))
    except Exception:
        return str(sec)
    if sec < 60:
        return f"{sec:.1f} 秒"
    m = int(sec // 60)
    s = int(round(sec - m * 60))
    if m < 60:
        return f"{m} 分 {s} 秒"
    h = m // 60
    m = m % 60
    return f"{h} 时 {m} 分 {s} 秒"


class _Session:
    def __init__(self, upload_id: str, file_path: str, size: int):
        self.upload_id = upload_id
        self.file_path = file_path
        self.size = size
        self.jobs: list = []              # 浏览器待取任务
        self.pending_reads: Dict[str, dict] = {}      # request_id -> 服务端 read 任务
        self.pending_hash_reads: Dict[str, dict] = {} # request_id -> 哈希取数等待器
        self.cond = threading.Condition()
        self.status: Optional[int] = None
        self.error = None
        self.terminal = False
        self.local = False  # 磁盘数据源模式：hash 请求在本地闭环处理，不入浏览器队列
        self.last_activity = time.time()  # 最近一次收到服务端消息的时间（停滞诊断用，告警后会重置）
        self.last_msg_at = self.last_activity  # 最近一次真实服务端消息（不重置，硬上限基准）
        self.uploaded_bytes = 0  # 已回传给服务端的字节数（判定"数据是否全部送达"用）
        self.log_cb = None  # 可选上传进度回调 (message, level)，供整理任务回灌任务中心


class RemoteUploadManager:
    """
    CD2 Remote Upload 协议客户端（单例）。

    channel 全局一条长连接（daemon 线程），device_id 持久化跨重启复用。
    服务器推送的 read/hash 请求转为任务放入会话队列，由浏览器长轮询取走、
    按需切片回传（文件只在浏览器中，后端不整体缓冲）。
    """
    _instance = None
    _lock = threading.Lock()

    @classmethod
    def get_instance(cls) -> "RemoteUploadManager":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def __init__(self):
        self._conn = None
        self._sessions: Dict[str, _Session] = {}
        self._sessions_lock = threading.Lock()
        self._channel_thread: Optional[threading.Thread] = None
        self._channel_lock = threading.Lock()  # 保证同一时刻只有一条通道线程
        self._channel_stop = threading.Event()
        self._channel_wakeup = threading.Event()
        self._device_id = _get_device_id()
        # 会话注册前到达的通道消息缓冲（StartRemoteUpload 返回与注册间存在竞态窗口）
        self._orphan_replies: Dict[str, list] = {}

    def _register_session(self, session: _Session):
        """注册会话并回放注册前到达的通道消息"""
        with self._sessions_lock:
            self._sessions[session.upload_id] = session
            orphans = self._orphan_replies.pop(session.upload_id, [])
        for reply in orphans:
            logger.debug(f"回放孤儿通道消息: {session.upload_id[:8]}... ({reply.WhichOneof('request')})")
            self._dispatch(reply)

    # ---------- channel ----------
    def _ensure_channel(self, conn):
        # 单飞：持锁串行化，换连接时等旧线程退出后再启动新线程，
        # 避免两条流用同一 device_id 被服务端互踢（channel replaced 循环）
        with self._channel_lock:
            if self._conn is conn and self._channel_thread and self._channel_thread.is_alive():
                # 通道可能因空闲转入待机，唤醒它立即重连
                self._channel_wakeup.set()
                return
            self._conn = conn
            old_thread = self._channel_thread
            self._channel_wakeup.set()  # 唤醒待机中的旧线程，使其在循环顶部检测到连接已更换后退出
            if old_thread and old_thread.is_alive():
                old_thread.join(timeout=6)
            self._channel_stop.clear()
            self._channel_thread = threading.Thread(
                target=self._channel_loop, name="CD2RemoteUploadChannel", daemon=True
            )
            self._channel_thread.start()
            self._channel_wakeup.clear()  # 新线程已直连，清掉唤醒信号避免其待机期误醒
            logger.info(f"[{conn.name}] RemoteUploadChannel 已启动 (device_id: {self._device_id[:8]}...)")

    def _has_active_sessions(self) -> bool:
        with self._sessions_lock:
            return any(not s.terminal for s in self._sessions.values())

    def _channel_loop(self):
        conn = self._conn
        while not self._channel_stop.is_set():
            if self._conn is not conn:
                # 连接已被更新（如配置变更重建客户端），旧通道线程退出
                return
            try:
                req = conn.pb2.RemoteUploadChannelRequest(device_id=self._device_id)
                stream = conn.stub.RemoteUploadChannel(req, metadata=conn.get_metadata())
                for reply in stream:
                    self._dispatch(reply)
            except Exception as e:
                if self._channel_stop.is_set():
                    break
                if "channel replaced" in str(e):
                    # 换连接时的预期现象（新通道已接管，服务端踢掉旧流），降级避免刷屏
                    logger.debug(f"[{conn.name}] RemoteUploadChannel 被新通道替换: {e}")
                else:
                    logger.warning(f"[{conn.name}] RemoteUploadChannel 断开: {e}")

            # 流已结束：仅在仍有活动会话时重连，否则转入待机，避免空闲期
            # 反复重连被服务端替换（channel replaced）造成告警刷屏
            if self._has_active_sessions():
                time.sleep(5)
                continue

            logger.info(f"[{conn.name}] 无活动上传会话，RemoteUploadChannel 转入待机")
            self._channel_wakeup.wait()
            self._channel_wakeup.clear()
            # 注意：此处不重读 self._conn —— 连接已被更换时，本线程在循环顶部
            # 自行退出，由 _ensure_channel 启动的新线程接管，避免双流互踢

    # ---------- 本地磁盘数据源（供整理任务：本地文件 → 云端，后台同步执行） ----------
    def upload_local_file_sync(self, conn, local_path: str, cloud_file_path: str, stop_event: threading.Event = None, rapid_mode: str = "off", log_cb=None) -> Dict[str, Any]:
        """
        将本地磁盘文件经 Remote Upload 协议上传到云端（带失败重试）。
        网络中断等瞬时错误会先取消 CD2 端残留上传任务，再从头开新会话重试；
        秒传未命中与主动取消不重试。返回 {success, status_text, error, rapid_miss, rapid}。

        log_cb: 可选回调 (message, level)，把「CD2上传」开始/状态/完成进度同步到任务中心。
                上传在独立线程中执行，回调由调用方负责线程安全（见 FilesTab 整理流程）。
        """
        name = os.path.basename(cloud_file_path)
        try:
            _size = os.path.getsize(local_path)
        except Exception:
            _size = 0
        _t0 = time.time()
        _emit_log_cb(log_cb, f"📤 CD2上传开始: {name} ({_size} 字节)")

        def _finish(result: Dict[str, Any]) -> Dict[str, Any]:
            elapsed = time.time() - _t0
            if result.get("success"):
                # 判定「秒传」还是「真实上传」：以「是否回传了整个文件」为准，而非「是否回传过数据」。
                #  - uploaded_bytes == 0       ：服务端只校验哈希即 Finish，完全没要数据（纯秒传）；
                #  - 0 < uploaded_bytes < 大小 ：服务端只索取少量数据（预处理/首块校验）后即命中已有
                #                                文件并 Finish，同样没有真实回传整个文件——本质仍是
                #                                秒传（服务端去重），不能据此说成"只上传了一部分"；
                #  - uploaded_bytes >= 大小    ：整份文件分块回传，才是真实上传。
                up = result.get("uploaded_bytes")
                sz = result.get("size") or _size
                if up is None:
                    mode, desc = "unknown", "完成（未取得传输字节，无法判定秒传/真实上传）"
                elif up <= 0:
                    mode, desc = "rapid", "秒传命中（服务端已有该文件，未传输数据）"
                elif sz and up < sz:
                    # 少量校验数据后即命中：仍属秒传，避免日志看起来像"传了一部分就结束了"
                    mode = "rapid"
                    desc = (f"秒传命中（服务端已有该文件，仅校验 {_human_bytes(up)}/{_human_bytes(sz)}），"
                            f"用时 {_human_duration(elapsed)}")
                else:
                    mode = "real"
                    speed = up / elapsed if elapsed > 0 else 0
                    got = _human_bytes(up) if (sz and up >= sz) else f"{_human_bytes(up)}/{_human_bytes(sz or 0)}"
                    desc = (f"真实上传 {got}，用时 {_human_duration(elapsed)}，"
                            f"均速 {_human_bytes(speed)}/s")
                result["mode"] = mode
                result["elapsed"] = round(elapsed, 2)
                _emit_log_cb(log_cb, f"✅ CD2上传完成: {name}（{desc}）")
                try:
                    log_audit("CD2上传", "结果", f"{name}: {desc}")
                except Exception:
                    pass
            elif result.get("rapid_miss"):
                result["mode"] = "miss"
                _emit_log_cb(log_cb, f"⏳ CD2上传秒传未命中: {name}")
            elif result.get("status_text") == "已取消":
                result["mode"] = "cancelled"
                _emit_log_cb(log_cb, f"⏹️ CD2上传已取消: {name}")
            else:
                result["mode"] = "failed"
                _emit_log_cb(
                    log_cb,
                    f"❌ CD2上传失败: {result.get('error') or result.get('status_text') or '未知错误'}",
                    "ERROR",
                )
            return result

        last_result = None
        for attempt in range(1, _UPLOAD_ATTEMPTS + 1):
            if stop_event is not None and stop_event.is_set():
                return _finish({"success": False, "status_text": "已取消", "error": None})
            result = self._upload_local_file_once(
                conn, local_path, cloud_file_path, stop_event, rapid_mode, log_cb=log_cb
            )
            if result.get("success") or result.get("rapid_miss") or result.get("status_text") == "已取消":
                return _finish(result)
            last_result = result
            if result.get("status_text") == "致命错误":
                # 致命错误不是网络抖动：多为 CD2 侧上传会话已失效（"Upload session not found"）
                # 或服务端拒绝，重试只会再堆一条残留任务、并让整批整理白等 90 秒。
                # 收尾已在 _upload_local_file_once 做过清场，这里直接判失败交给上层。
                logger.error(
                    f"远程上传致命错误，放弃重试: {result.get('error') or '致命错误'}: {cloud_file_path}"
                )
                return _finish(result)
            if attempt < _UPLOAD_ATTEMPTS:
                delay = _UPLOAD_RETRY_DELAY * (2 ** (attempt - 1))
                logger.warning(
                    f"远程上传失败(第 {attempt}/{_UPLOAD_ATTEMPTS} 次): {result.get('error')}，"
                    f"{delay} 秒后清理残留任务并重试: {cloud_file_path}"
                )
                _emit_log_cb(
                    log_cb,
                    f"⚠️ CD2上传失败(第 {attempt}/{_UPLOAD_ATTEMPTS} 次)，{delay} 秒后重试: {name}",
                    "WARN",
                )
                self.cancel_cloud_tasks(conn, cloud_file_path)
                time.sleep(delay)
        return _finish(last_result or {"success": False, "status_text": "未知", "error": None})

    def cancel_cloud_tasks(self, conn, cloud_path: str) -> int:
        """取消 CD2 上传任务列表中指定目标路径的残留任务，返回取消数量。

        上传中断/失败后 CD2 端会留下传输中或 FatalError/Error 的条目，占住目标路径，
        导致同路径后续会话直接 "Upload session not found"、重试与覆盖检测异常。
        因此这里把 _STALE_UPLOAD_STATUS（进行中 + 失败态）一并取消。
        """
        try:
            req = conn.pb2.GetUploadFileListRequest(itemsPerPage=100, pageNumber=0, filter="")
            result = conn.stub.GetUploadFileList(req, metadata=conn.get_metadata(), timeout=15)
            keys = [
                f.key for f in result.uploadFiles
                if getattr(f, "destPath", "") == cloud_path
                and int(getattr(f, "statusEnum", -1)) in _STALE_UPLOAD_STATUS
            ]
            if not keys:
                return 0
            cancel_req = conn.pb2.MultpleUploadFileKeyRequest(keys=keys)
            conn.stub.CancelUploadFiles(cancel_req, metadata=conn.get_metadata(), timeout=15)
            # 主动取消的路径在监控的任务列表中消失时不算完成，避免误触发 STRM 联动
            # （否则取消落在监控两次扫描之间时，缓存状态仍是取消前的传输中状态）
            try:
                from clients.cd2.monitor import CD2TransferMonitor
                CD2TransferMonitor.ignore_task(cloud_path)
            except Exception:
                pass
            logger.info(f"已取消 {len(keys)} 个残留上传任务: {cloud_path}")
            return len(keys)
        except Exception as e:
            logger.warning(f"清理残留上传任务失败 {cloud_path}: {grpc_error_details(e)}")
            return 0

    def _abort_upload(self, conn, upload_id: str, cloud_path: str) -> None:
        """失败收尾：取消会话并清掉 CD2 端该目标路径的残留任务条目。

        不做这一步的话，失败任务会永久留在 CD2 的上传任务列表里（面板显示"致命错误"），
        占住目标路径后同路径再上传一律秒败 "Upload session not found"，
        表现为"越跑越传不上去"。
        """
        self._safe_cancel(upload_id)
        self.cancel_cloud_tasks(conn, cloud_path)

    def _upload_local_file_once(self, conn, local_path: str, cloud_file_path: str, stop_event: threading.Event = None, rapid_mode: str = "off", log_cb=None) -> Dict[str, Any]:
        """
        将本地磁盘文件经 Remote Upload 协议上传到云端（流式分块，不整体缓冲）。
        与浏览器流程共用 channel 与会话机制，但数据直接从磁盘读取，
        read/hash 任务在本地闭环处理，不进入浏览器轮询队列。
        rapid_mode: off=普通上传; rapid_then_upload/rapid_only=秒传优先。
        秒传判定只看任务状态：数据读取/哈希请求均正常应答，不做暂缓；
        服务端进入"传输中"(Transfer)即未命中，立即取消；Finish 即命中；
        哈希上报后轮询 GetUploadFileList 兜底防状态推送丢失。
        返回 {success, status_text, error, rapid_miss, rapid}。
        """
        size = os.path.getsize(local_path)
        self._ensure_channel(conn)

        req = conn.pb2.StartRemoteUploadRequest(
            file_path=cloud_file_path,
            file_size=size,
            client_can_calculate_hashes=True,
        )
        started = conn.stub.StartRemoteUpload(req, metadata=conn.get_metadata(), timeout=60)
        upload_id = started.upload_id
        session = _Session(upload_id, cloud_file_path, size)
        session.local = True
        session.log_cb = log_cb
        self._register_session(session)
        self._channel_wakeup.set()  # 会话已就绪，若通道恰在待机则立即恢复连接

        log_audit("CD2上传", "开始", f"远程上传(磁盘源): {cloud_file_path} ({size} 字节)")

        rapid = rapid_mode in ("rapid_then_upload", "rapid_only")
        try:
            hash_job_seen = False    # 服务端是否已下发过哈希请求
            last_poll_at = 0.0       # 上次轮询任务状态的时间
            task_seen = False        # 轮询时是否已在任务列表中见过本任务（防列表注册竞态误判）
            rapid_started_at = time.time()  # 会话开始时间（等待决策硬上限的基准）
            with open(local_path, "rb") as f:
                while not session.terminal:
                    if stop_event is not None and stop_event.is_set():
                        self._safe_cancel(upload_id)
                        return {"success": False, "status_text": "已取消", "error": None}

                    # 秒传判定①：进入"传输中"状态 = 服务端决定真实传输 → 未命中，立即取消
                    if rapid and session.status == 3:
                        logger.info(f"服务端进入传输中状态，判定秒传未命中，取消上传: {cloud_file_path}")
                        self._safe_cancel(upload_id)
                        return {"success": False, "rapid_miss": True,
                                "status_text": "秒传未命中", "error": None}

                    # 秒传判定②：哈希上报后主动轮询 CD2 上传任务列表兜底（防状态推送丢失）
                    if rapid and hash_job_seen:
                        now = time.time()
                        if now - last_poll_at >= _RAPID_POLL_INTERVAL:
                            last_poll_at = now
                            found, st, err_msg = self._query_upload_status(conn, cloud_file_path)
                            if found:
                                task_seen = True
                            if found and st == 5:  # Finish：秒传命中
                                log_audit("CD2上传", "完成", f"秒传命中: {cloud_file_path}")
                                return self._finish_local_session(upload_id, session, "完成(秒传)")
                            if found and st == 3:  # Transfer：服务端决定真实传输
                                logger.info(f"秒传未命中(任务状态传输中，轮询确认)，取消上传: {cloud_file_path}")
                                self._safe_cancel(upload_id)
                                return {"success": False, "rapid_miss": True,
                                        "status_text": "秒传未命中", "error": None}
                            if found and st in (2, 9, 10):  # Cancelled/Error/FatalError
                                logger.error(f"远程上传任务异常({err_msg}): {cloud_file_path}")
                                self._abort_upload(conn, upload_id, cloud_file_path)
                                return {"success": False,
                                        "status_text": "致命错误" if st == 10 else "错误",
                                        "error": err_msg or "上传任务异常"}
                            if not found and task_seen:
                                # 任务已从列表消失：先等通道推送终态（错误任务也会消失），
                                # 仍未收到终态则视为秒传完成（我们没传过数据，不可能真实传输完成）
                                deadline = time.time() + 30
                                while not session.terminal and time.time() < deadline:
                                    time.sleep(1)
                                if session.terminal and session.status != 5:
                                    logger.error(f"远程上传任务异常({session.error}): {cloud_file_path}")
                                    return {"success": False, "status_text": "错误",
                                            "error": session.error or "上传任务异常"}
                                log_audit("CD2上传", "完成", f"秒传命中: {cloud_file_path}")
                                return self._finish_local_session(upload_id, session, "完成(秒传)")
                            if now - rapid_started_at >= _RAPID_WAIT_LIMIT:
                                logger.info(f"等待秒传决策超时({_RAPID_WAIT_LIMIT}秒)，取消上传: {cloud_file_path}")
                                self._safe_cancel(upload_id)
                                return {"success": False, "rapid_miss": True,
                                        "status_text": "秒传未命中", "error": None}

                    job = self._next_job_local(session, timeout=10)
                    if job is None:
                        # 服务端应持续推送任务/状态。终态推送可能在通道断线期间丢失，
                        # 任务在 CD2 端已结束但本地会话收不到通知——仅报警会让会话僵死，
                        # 因此空闲超限后轮询任务列表 + 云端目标文件兜底收尾
                        if rapid_mode == "off":
                            idle = time.time() - session.last_activity
                            if idle >= _IDLE_WARN and time.time() - last_poll_at >= _RAPID_POLL_INTERVAL:
                                last_poll_at = time.time()
                                found, st, err_msg = self._query_upload_status(conn, cloud_file_path)
                                if found:
                                    task_seen = True
                                if found and st == 5:  # Finish：任务列表确认完成
                                    log_audit("CD2上传", "完成", f"任务列表确认完成: {cloud_file_path}")
                                    return self._finish_local_session(upload_id, session, "完成")
                                if found and st in (2, 9, 10):  # Cancelled/Error/FatalError
                                    logger.error(f"远程上传任务异常({err_msg}): {cloud_file_path}")
                                    self._abort_upload(conn, upload_id, cloud_file_path)
                                    return {"success": False,
                                            "status_text": "致命错误" if st == 10 else "错误",
                                            "error": err_msg or "上传任务异常"}
                                if not found:
                                    # 任务已从实时任务列表消失：以云端目标文件为准下结论。
                                    # 不能只看"以前是否见过该任务"——首次轮询时任务可能早已
                                    # 消失，那样会话会永远停在告警分支里空转（整理任务挂死）
                                    verdict = self._judge_vanished_upload(conn, session, cloud_file_path)
                                    if verdict == "done":
                                        log_audit("CD2上传", "完成",
                                                  f"任务已结束且云端目标文件校验通过: {cloud_file_path}")
                                        return self._finish_local_session(upload_id, session, "完成")
                                    if verdict == "failed":
                                        logger.error(
                                            f"上传任务已从 CD2 列表消失但云端目标文件未就绪，"
                                            f"判定为失败/被取消: {cloud_file_path}"
                                        )
                                        self._abort_upload(conn, upload_id, cloud_file_path)
                                        return {"success": False, "status_text": "错误",
                                                "error": "上传任务已消失且云端目标文件未就绪（判定为失败/被取消）"}
                                    # verdict == "unknown"：云端查询失败，继续等待（受硬上限约束）
                                # 任务仍在（传输中/排队/暂停）或结果无法判定：
                                # 先看是否已超过硬上限，避免会话永远僵死
                                if time.time() - session.last_msg_at >= _STALL_LIMIT:
                                    logger.error(
                                        f"上传会话已 {int(time.time() - session.last_msg_at)} 秒未收到服务端"
                                        f"任务/状态且无法确认结果，放弃本次上传: {cloud_file_path}"
                                    )
                                    self._abort_upload(conn, upload_id, cloud_file_path)
                                    return {"success": False, "status_text": "错误",
                                            "error": f"等待服务端任务/状态超时({_STALL_LIMIT} 秒)"}
                                # 任务仍在（传输中/排队/暂停）：提示可能停滞并重置告警计时
                                logger.warning(
                                    f"上传会话已 {int(idle)} 秒未收到服务端任务/状态，传输可能停滞: {cloud_file_path}"
                                )
                                session.last_activity = time.time()
                        continue

                    if job["type"] == "read":
                        f.seek(job["offset"])
                        data = f.read(job["length"])
                        read_req = conn.pb2.RemoteReadDataUpload(
                            upload_id=upload_id,
                            offset=job["offset"],
                            length=len(data),
                            lazy_read=job["lazy_read"],
                            data=data,
                            is_last_chunk=(job["offset"] + len(data)) >= size,
                        )
                        resp = conn.stub.RemoteReadData(read_req, metadata=conn.get_metadata(), timeout=120)
                        if not resp.success:
                            raise RuntimeError(f"RemoteReadData 失败: {resp.error_message}")
                        session.uploaded_bytes += len(data)

                    elif job["type"] == "hash":
                        # 各哈希算法基于本地文件全量独立计算，
                        # 不依赖读取进度（哈希请求可能先于数据传输到达）
                        self._handle_hash_local(conn, session, local_path, job)
                        if rapid:
                            hash_job_seen = True
        except Exception as e:
            details = grpc_error_details(e)
            logger.error(f"磁盘源远程上传失败 {local_path}: {details}")
            self._abort_upload(conn, upload_id, cloud_file_path)
            return {"success": False, "status_text": "错误", "error": details}

        status_text = _STATUS_TEXT.get(session.status or -1, "未知")
        success = session.status == 5  # Finish
        if success:
            res = self._finish_local_session(upload_id, session, "完成")
            log_audit("CD2上传", "完成", f"远程上传完成: {cloud_file_path}")
            res.update({"uploaded_bytes": session.uploaded_bytes, "size": session.size})
            return res
        # 失败/取消/跳过：必须清掉 CD2 端这条任务，否则它会一直挂在传输任务列表里
        # （面板显示"致命错误"），并占住目标路径让后续同路径上传永久秒败
        with self._sessions_lock:
            self._sessions.pop(upload_id, None)
        self.cancel_cloud_tasks(conn, cloud_file_path)
        return {"success": False, "status_text": status_text,
                "error": session.error or status_text, "rapid": False}

    def _safe_cancel(self, upload_id: str):
        """取消会话；无论服务端取消是否成功（如任务已被服务端结束、连接断开），
        本地会话都必须终结并移除，否则会话泄漏导致通道线程永不待机"""
        try:
            self.cancel(upload_id)
        except Exception as e:
            logger.debug(f"取消上传会话 {upload_id[:8]}... 失败(可能已结束): {e}")
        finally:
            with self._sessions_lock:
                session = self._sessions.get(upload_id)
                if session is not None:
                    # 主动取消的路径在监控的任务列表中消失时不算完成，避免误触发 STRM 联动
                    try:
                        from clients.cd2.monitor import CD2TransferMonitor
                        CD2TransferMonitor.ignore_task(session.file_path)
                    except Exception:
                        pass
                    session.terminal = True
                    with session.cond:
                        session.cond.notify_all()
                    self._sessions.pop(upload_id, None)

    def _query_upload_status(self, conn, cloud_path: str):
        """按目标路径查询 CD2 上传任务列表中的任务状态。
        返回 (found, statusEnum, errorMessage)；查询失败时返回 (True, -1, "") 视为仍在进行，避免误判。"""
        try:
            req = conn.pb2.GetUploadFileListRequest(itemsPerPage=100, pageNumber=0, filter="")
            result = conn.stub.GetUploadFileList(req, metadata=conn.get_metadata(), timeout=15)
            for f in result.uploadFiles:
                if getattr(f, "destPath", "") == cloud_path:
                    return True, int(getattr(f, "statusEnum", -1)), getattr(f, "errorMessage", "") or ""
            return False, -1, ""
        except Exception as e:
            logger.debug(f"查询上传任务状态失败: {e}")
            return True, -1, ""

    def _query_cloud_file(self, conn, cloud_path: str):
        """实时查询云端目标文件（forceRefresh 绕过 CD2 目录缓存）。

        返回 (exists, size, error)：error 不为 None 表示查询失败（exists/size 无意义）。
        """
        try:
            parent = posixpath.dirname(cloud_path) or "/"
            name = posixpath.basename(cloud_path)
            req = conn.pb2.ListSubFileRequest(path=parent, forceRefresh=True)
            for reply in conn.stub.GetSubFiles(req, metadata=conn.get_metadata(), timeout=30):
                for f in reply.subFiles:
                    if f.name == name:
                        return True, int(getattr(f, "size", 0) or 0), None
            return False, 0, None
        except Exception as e:
            return False, 0, grpc_error_details(e)

    def _judge_vanished_upload(self, conn, session: _Session, cloud_path: str) -> str:
        """CD2 上传任务已从实时任务列表消失时判定本次上传的结果。

        任务列表只保留进行中的任务：条目消失既可能是"完成"，也可能是
        "失败/被取消/被人工移除"，因此以云端目标文件的实时状态为准
        （与 CD2TransferMonitor 的终审判据一致）。
        返回 "done" / "failed" / "unknown"（查询失败，无法判定）。

        判据只看"目标文件在不在"（不做体积比较）：CD2 走传输管理上传，上传未完成
        （中断/取消/被移除）时云端查不到目标文件，能查到就一定已经完整上传。
        查不到时先隔 _VANISH_RECHECK_DELAY 秒复查一次再判 failed，防目录索引滞后误判。
        """
        for attempt in (1, 2):
            exists, _cloud_size, q_err = self._query_cloud_file(conn, cloud_path)
            if q_err is not None:
                break  # 查询失败：无法用云端文件判定
            if not exists:
                if attempt == 1:
                    # 目录列表可能滞后于刚完成的上传：稍后复查一次再下结论，
                    # 避免把成功误判为失败（判失败会触发整份重传）
                    time.sleep(_VANISH_RECHECK_DELAY)
                    continue
                return "failed"
            # 目标文件在 → 上传完整（CD2 上传未完成时云端查不到目标文件）
            return "done"

        # 云端查询失败时的兜底：数据已全部回传给服务端，只差一个终态推送
        if session.size > 0 and session.uploaded_bytes >= session.size:
            return "done"
        logger.warning(f"查询云端目标文件失败，本次无法判定上传结果: {cloud_path}: {q_err}")
        return "unknown"

    def _finish_local_session(self, upload_id: str, session: "_Session", status_text: str) -> Dict[str, Any]:
        """服务端任务已结束，本地清理会话并返回成功结果"""
        session.terminal = True
        with session.cond:
            session.cond.notify_all()
        with self._sessions_lock:
            self._sessions.pop(upload_id, None)
        return {"success": True, "status_text": status_text, "error": None,
                "rapid_miss": False, "rapid": True,
                "uploaded_bytes": session.uploaded_bytes, "size": session.size}

    def _handle_hash_local(self, conn, session: _Session, local_path: str, job: dict):
        """磁盘模式哈希：全文件独立计算并上报（与数据读取进度无关）"""
        hash_type = job.get("hash_type", 0)
        block_size = job.get("block_size", 0)
        size = session.size
        try:
            if hash_type == HASH_MD5:
                overall = hashlib.md5()
                block_hashes = []
                if block_size > 0:
                    with open(local_path, "rb") as bf:
                        while True:
                            chunk = bf.read(block_size)
                            if not chunk:
                                break
                            block_hashes.append(hashlib.md5(chunk).hexdigest())
                            overall.update(chunk)
                else:
                    with open(local_path, "rb") as bf:
                        for chunk in iter(lambda: bf.read(4 * 1024 * 1024), b""):
                            overall.update(chunk)
                self._report_hash_progress(conn, session, HASH_MD5, size,
                                           final_hex=overall.hexdigest(), block_hashes=block_hashes)
            elif hash_type == HASH_SHA1:
                sha1 = hashlib.sha1()
                with open(local_path, "rb") as bf:
                    for chunk in iter(lambda: bf.read(4 * 1024 * 1024), b""):
                        sha1.update(chunk)
                self._report_hash_progress(conn, session, HASH_SHA1, size, final_hex=sha1.hexdigest())
            elif hash_type == HASH_PIKPAK:
                segment_size = _pikpak_segment_size(size)
                digests = b""
                with open(local_path, "rb") as bf:
                    while True:
                        seg = bf.read(segment_size)
                        if not seg:
                            break
                        digests += hashlib.sha1(seg).digest()
                self._report_hash_progress(conn, session, HASH_PIKPAK, size,
                                           final_hex=hashlib.sha1(digests).hexdigest().upper())
            else:
                self._report_hash_progress(conn, session, hash_type, 0)
        except Exception as e:
            logger.error(f"磁盘源哈希计算失败: {e}")
            try:
                self._report_hash_progress(conn, session, hash_type, 0)
            except Exception:
                pass

    def _next_job_local(self, session: _Session, timeout: float) -> Optional[dict]:
        """磁盘模式：从会话队列取任务（无终态时阻塞等待）"""
        deadline = time.time() + timeout
        with session.cond:
            while True:
                if session.jobs:
                    return session.jobs.pop(0)
                if session.terminal:
                    return None
                remaining = deadline - time.time()
                if remaining <= 0:
                    return None
                session.cond.wait(remaining)

    def _dispatch(self, reply):
        session = self._sessions.get(reply.upload_id)
        if session is None:
            # 会话尚未注册（StartRemoteUpload 返回前服务器已推送请求）：暂存，注册时补入
            with self._sessions_lock:
                self._orphan_replies.setdefault(reply.upload_id, []).append(reply)
            return
        session.last_activity = time.time()
        session.last_msg_at = session.last_activity
        case = reply.WhichOneof("request")
        if case == "read_data":
            r = reply.read_data
            job = {
                "type": "read",
                "request_id": uuid.uuid4().hex,
                "offset": int(r.offset),
                "length": int(r.length),
                "lazy_read": bool(r.lazy_read),
            }
            session.pending_reads[job["request_id"]] = job
            self._push_job(session, job)
        elif case == "hash_data":
            h = reply.hash_data
            if session.local:
                # 磁盘数据源模式：hash 请求转成本地计算任务
                self._push_job(session, {"type": "hash", "hash_type": int(h.hash_type), "block_size": int(h.block_size or 0)})
            else:
                threading.Thread(
                    target=self._hash_worker, args=(session, int(h.hash_type), int(h.block_size or 0)),
                    name=f"CD2Hash-{reply.upload_id[:8]}", daemon=True,
                ).start()
        elif case == "status_changed":
            s = reply.status_changed
            session.status = int(s.status)
            session.error = s.error_message
            _st_text = _STATUS_TEXT.get(session.status, session.status)
            if session.error:
                # 服务端给的原因（如 "Upload session not found"）必须落到日志里，
                # 否则 UI 上只剩一个"致命错误"，无从定位
                logger.warning(f"远程上传 {reply.upload_id[:8]}... 状态: {_st_text} | 原因: {session.error}")
            else:
                logger.info(f"远程上传 {reply.upload_id[:8]}... 状态: {_st_text}")
            # 整理任务的磁盘源上传：把服务端状态变化也同步到任务中心执行记录
            if getattr(session, "local", False):
                _cb_msg = f"🔄 CD2上传状态: {_st_text}"
                if session.error:
                    _cb_msg += f" | {session.error}"
                _emit_log_cb(session.log_cb, _cb_msg, "WARN" if session.error else "INFO")
            if session.status in _TERMINAL_STATUS:
                session.terminal = True
                with session.cond:
                    session.cond.notify_all()

    def _push_job(self, session: _Session, job: dict):
        with session.cond:
            session.jobs.append(job)
            session.cond.notify_all()

    # ---------- 会话操作 ----------
    def start(self, conn, path: str, file_name: str, size: int) -> Dict[str, Any]:
        conn = conn
        self._ensure_channel(conn)
        req = conn.pb2.StartRemoteUploadRequest(
            file_path=f"{path.rstrip('/')}/{file_name}",
            file_size=size,
            client_can_calculate_hashes=True,
        )
        started = conn.stub.StartRemoteUpload(req, metadata=conn.get_metadata(), timeout=60)
        upload_id = started.upload_id
        session = _Session(upload_id, req.file_path, size)
        self._register_session(session)
        self._channel_wakeup.set()  # 会话已就绪，若通道恰在待机则立即恢复连接
        log_audit("CD2上传", "开始", f"远程上传: {req.file_path} ({size} 字节)")
        return {"upload_id": upload_id, "file_path": req.file_path, "size": size}

    def next_request(self, upload_id: str, timeout: int = _POLL_TIMEOUT) -> Dict[str, Any]:
        """浏览器长轮询：取下一个任务；无任务且未终态则等待至超时"""
        session = self._sessions.get(upload_id)
        if session is None:
            return {"type": "error", "message": "上传会话不存在"}
        deadline = time.time() + timeout
        with session.cond:
            while True:
                if session.jobs:
                    return session.jobs.pop(0)
                if session.terminal:
                    self._sessions.pop(upload_id, None)
                    return {
                        "type": "done",
                        "status": session.status,
                        "status_text": _STATUS_TEXT.get(session.status or -1, "未知"),
                        "error": session.error,
                    }
                remaining = deadline - time.time()
                if remaining <= 0:
                    return {"type": "none"}
                session.cond.wait(remaining)

    def submit_data(self, upload_id: str, request_id: str, data: bytes) -> Dict[str, Any]:
        """浏览器回传分块：read 任务转发给服务器，hash_read 任务喂给哈希线程"""
        session = self._sessions.get(upload_id)
        if session is None:
            return {"success": False, "message": "上传会话不存在"}

        read_job = session.pending_reads.get(request_id)
        if read_job is not None:
            conn = self._conn
            is_last = (read_job["offset"] + len(data)) >= session.size
            req = conn.pb2.RemoteReadDataUpload(
                upload_id=upload_id,
                offset=read_job["offset"],
                length=len(data),
                lazy_read=read_job["lazy_read"],
                data=data,
                is_last_chunk=is_last,
            )
            resp = conn.stub.RemoteReadData(req, metadata=conn.get_metadata(), timeout=120)
            session.pending_reads.pop(request_id, None)
            if not resp.success:
                return {"success": False, "message": resp.error_message}
            return {"success": True, "bytes_received": int(resp.bytes_received)}

        waiter = session.pending_hash_reads.get(request_id)
        if waiter is not None:
            waiter["data"] = data
            waiter["event"].set()
            return {"success": True}

        return {"success": False, "message": "无效的 request_id"}

    def cancel(self, upload_id: str) -> Dict[str, Any]:
        conn = self._conn
        session = self._sessions.get(upload_id)
        req = conn.pb2.RemoteUploadControlRequest(upload_id=upload_id, cancel=conn.pb2.CancelRemoteUpload())
        conn.stub.RemoteUploadControl(req, metadata=conn.get_metadata(), timeout=30)
        if session:
            # 主动取消的任务：通知监控该路径消失不算完成，避免误触发 STRM 联动
            try:
                from clients.cd2.monitor import CD2TransferMonitor
                CD2TransferMonitor.ignore_task(session.file_path)
            except Exception:
                pass
            session.terminal = True
            with session.cond:
                session.cond.notify_all()
            self._sessions.pop(upload_id, None)
        return {"success": True, "message": "已取消"}

    # ---------- 哈希 ----------
    def _fetch_range(self, session: _Session, offset: int, length: int) -> bytes:
        """向浏览器请求任意范围的数据（用于哈希计算）"""
        rid = uuid.uuid4().hex
        waiter = {"event": threading.Event(), "data": None}
        session.pending_hash_reads[rid] = waiter
        self._push_job(session, {"type": "hash_read", "request_id": rid, "offset": offset, "length": length})
        if not waiter["event"].wait(timeout=_RANGE_TIMEOUT):
            session.pending_hash_reads.pop(rid, None)
            raise TimeoutError(f"等待浏览器回传数据超时: offset={offset}, length={length}")
        session.pending_hash_reads.pop(rid, None)
        data = waiter["data"]
        if data is None:
            raise RuntimeError("浏览器回传数据为空")
        return data

    def _report_hash_progress(self, conn, session: _Session, hash_type: int, hashed: int, final_hex: Optional[str] = None, block_hashes: Optional[list] = None):
        req = conn.pb2.RemoteHashProgressUpload(
            upload_id=session.upload_id,
            bytes_hashed=hashed,
            total_bytes=session.size,
            hash_type=hash_type,
        )
        if final_hex is not None:
            req.hash_value = final_hex
        if block_hashes:
            req.block_hashes.extend(block_hashes)
        conn.stub.RemoteHashProgress(req, metadata=conn.get_metadata(), timeout=60)

    def _hash_worker(self, session: _Session, hash_type: int, block_size: int):
        conn = self._conn
        try:
            size = session.size
            fetch = lambda off, ln: self._fetch_range(session, off, ln)

            if hash_type == HASH_MD5:
                overall = hashlib.md5()
                block_hashes = []
                hashed = 0
                last_report = time.time()
                if block_size > 0:
                    pos = 0
                    while pos < size:
                        chunk = fetch(pos, min(block_size, size - pos))
                        block_hashes.append(hashlib.md5(chunk).hexdigest())
                        overall.update(chunk)
                        pos += len(chunk)
                        hashed = pos
                        if time.time() - last_report >= 0.5:
                            self._report_hash_progress(conn, session, hash_type, hashed)
                            last_report = time.time()
                else:
                    pos = 0
                    while pos < size:
                        chunk = fetch(pos, min(4 * 1024 * 1024, size - pos))
                        overall.update(chunk)
                        pos += len(chunk)
                        hashed = pos
                        if time.time() - last_report >= 0.5:
                            self._report_hash_progress(conn, session, hash_type, hashed)
                            last_report = time.time()
                self._report_hash_progress(conn, session, hash_type, size, final_hex=overall.hexdigest(), block_hashes=block_hashes)

            elif hash_type == HASH_SHA1:
                sha1 = hashlib.sha1()
                pos = 0
                last_report = time.time()
                while pos < size:
                    chunk = fetch(pos, min(4 * 1024 * 1024, size - pos))
                    sha1.update(chunk)
                    pos += len(chunk)
                    hashed = pos
                    if time.time() - last_report >= 0.5:
                        self._report_hash_progress(conn, session, hash_type, hashed)
                        last_report = time.time()
                self._report_hash_progress(conn, session, hash_type, size, final_hex=sha1.hexdigest())

            elif hash_type == HASH_PIKPAK:
                segment_size = _pikpak_segment_size(size)
                digests = b""
                pos = 0
                hashed = 0
                last_report = time.time()
                while pos < size:
                    seg_len = min(segment_size, size - pos)
                    seg = fetch(pos, seg_len)
                    digests += hashlib.sha1(seg).digest()
                    pos += seg_len
                    hashed = pos
                    if time.time() - last_report >= 0.5:
                        self._report_hash_progress(conn, session, hash_type, hashed)
                        last_report = time.time()
                final = hashlib.sha1(digests).hexdigest().upper()
                self._report_hash_progress(conn, session, hash_type, size, final_hex=final)

            else:
                logger.warning(f"不支持的哈希类型: {hash_type}，发送空终态")

        except Exception as e:
            logger.error(f"远程上传哈希计算失败: {e}")
            try:
                # 取消时发送不带 hash_value 的终态进度
                self._report_hash_progress(conn, session, hash_type, 0)
            except Exception:
                pass

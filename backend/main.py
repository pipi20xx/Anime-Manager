import asyncio
import os
import logging
import json
import re
from datetime import datetime
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from starlette.types import Scope
from config_manager import ConfigManager


# --- 静态资源缓存策略 -------------------------------------------------------
# 入口 HTML / PWA 文件：必须每次向服务端求证，否则升级后拿到的还是旧入口。
_NO_STORE_VALUE = "no-store, no-cache, must-revalidate, max-age=0"

# 入口（含 SPA 深链接兜底）与 Service Worker 文件名。
_NO_STORE_PATHS = frozenset({"/", "/index.html", "/sw.js"})
_NO_STORE_BASENAMES = frozenset({"index.html", "sw.js", "registerSW.js"})

# Vite/Rolldown 构建产物带内容哈希（如 index-Bm3xY9z1.js），文件名变即内容变。
_HASHED_ASSET_RE = re.compile(r"-[A-Za-z0-9_-]{8,}\.[A-Za-z0-9]+$")

# 带扩展名的一律视为静态文件：缺失时必须是真 404，绝不能回落成 index.html。
# 不限扩展名长度，否则 manifest.webmanifest / javascript 这类会被误判成页面。
# 本项目前端路由不含带点的路径段（router/index.ts 只有 /:pathMatch(.*)* 一个通配），
# 所以这条规则不会误伤页面。
_FILE_EXT_RE = re.compile(r"\.[A-Za-z0-9]+$")

# 这些前缀下的路径缺失时不能回落成 SPA 入口。
_SPA_FALLBACK_DENY_PREFIXES = ("/api", "/assets/")


def _apply_no_store(response):
    """给入口类响应统一打上禁缓存头（含 SPA 深链接兜底）。"""
    response.headers["Cache-Control"] = _NO_STORE_VALUE
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


def _apply_asset_cache(response, request_path: str) -> None:
    """哈希文件名可安全长缓存；其余静态文件保持 servlet 默认，不乱加头。"""
    if not request_path.startswith("/assets/"):
        return
    if response.status_code not in (200, 304):
        return
    basename = request_path.rsplit("/", 1)[-1]
    if not _HASHED_ASSET_RE.search(basename):
        return
    response.headers["Cache-Control"] = "public, max-age=31536000, immutable"


def _is_spa_navigation(request: Request) -> bool:
    """只有"浏览器在请求一个页面"时才允许回落 index.html。

    旧实现只排除了 /api，于是 /assets/<旧哈希>.js 缺失也会返回 200 + HTML：
    浏览器报的是 MIME 错误（既误导），响应还会被启发式缓存（普通刷新修不好）。
    """
    if request.method not in ("GET", "HEAD"):
        return False
    path = request.url.path
    if path.startswith(_SPA_FALLBACK_DENY_PREFIXES):
        return False
    if _FILE_EXT_RE.search(path.rsplit("/", 1)[-1] or ""):
        return False
    accept = request.headers.get("accept")
    # 明确只要非 HTML（如 application/json 的脚本调用）就不当导航；
    # 缺省或 */* 仍按导航处理，避免 curl、链接预览等客户端拿不到页面。
    if accept and "text/html" not in accept and "*/*" not in accept:
        return False
    return True


class NoCacheStaticFiles(StaticFiles):
    """对入口文件和 PWA 相关文件禁用浏览器缓存，避免更新后不生效。"""

    async def __call__(self, scope: Scope, receive, send):
        # 跳过非 HTTP 请求 (如 WebSocket)，避免 AssertionError
        if scope.get("type") != "http":
            return
        await super().__call__(scope, receive, send)

    async def get_response(self, path: str, scope: Scope):
        response = await super().get_response(path, scope)
        request_path = scope.get("path", "")
        basename = request_path.rsplit("/", 1)[-1]
        if (
            path in ("", "/", "index.html")
            or request_path in _NO_STORE_PATHS
            or basename in _NO_STORE_BASENAMES
            or request_path.startswith("/workbox-")
        ):
            _apply_no_store(response)
        else:
            _apply_asset_cache(response, request_path)
        return response
from monitor import MonitorManager
from logger import init_logging, LogBroadcaster
from metadata.meta_cache import MetaCacheManager
from auth_utils import decode_access_token

logger = logging.getLogger(__name__)

def _get_version():
    paths = [
        "/app/VERSION",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "VERSION"),
    ]
    for version_file in paths:
        try:
            with open(version_file, "r", encoding="utf-8") as f:
                return f.read().strip()
        except Exception:
            continue
    return "unknown"

__version__ = _get_version()

# Import Routers
from routers import (
    recognition, organizer, cache, strm, config,
    system, clients, rss, subscriptions, tmdb, bangumi, webhook, webhook_ledger, tmdb_full, explore, priority, calendar, auth, health, user_mapping, task_history, scheduler, assistant, sytmdb, file_hashes, appearance, font_manager, tmdb_blocklist, cd2, notifications, season_split, anibt, resource
)
from subscription_history import api as subscription_history_api

app = FastAPI(
    title="番剧管家 (Anime Manager) API",
    description="""
番剧管家后端管理接口。
提供高性能动画识别、全自动整理重命名、RSS 订阅管理以及 PostgreSQL 超级元数据中心。
    """,
    version=__version__,
    docs_url=None,
    redoc_url=None
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# 1. Mount API Routers
app.include_router(recognition.router)
app.include_router(organizer.router)
app.include_router(cache.router, prefix="/api/cache")
app.include_router(strm.router)
app.include_router(config.router)
app.include_router(system.router)
app.include_router(tmdb.router)
app.include_router(explore.router)
app.include_router(bangumi.router)
app.include_router(sytmdb.router, prefix="/api")
app.include_router(clients.router, prefix="/api")
app.include_router(cd2.router, prefix="/api")
app.include_router(rss.router, prefix="/api")
app.include_router(subscriptions.router, prefix="/api")
app.include_router(priority.router, prefix="/api")
app.include_router(tmdb_blocklist.router, prefix="/api")
app.include_router(calendar.router)
app.include_router(webhook.router)
app.include_router(webhook_ledger.router)
app.include_router(tmdb_full.router, prefix="/api")
app.include_router(auth.router)
app.include_router(health.router)
app.include_router(user_mapping.router)
app.include_router(task_history.router)
app.include_router(scheduler.router)
app.include_router(notifications.router)
app.include_router(assistant.router)
app.include_router(file_hashes.router)
app.include_router(appearance.router)
app.include_router(font_manager.router)
app.include_router(season_split.router, prefix="/api")
app.include_router(anibt.router, prefix="/api")
app.include_router(resource.router, prefix="/api")
app.include_router(subscription_history_api.router)

# --- API Audit & Security Middleware ---
SENSITIVE_KEY_MARKERS = ("password", "token", "apikey", "api_key", "secret", "otp")

def _is_sensitive_key(key: str) -> bool:
    k = str(key).lower()
    return any(m in k for m in SENSITIVE_KEY_MARKERS)

def _redact_value(value):
    """递归脱敏：对 key 含敏感标记（password/token/apikey/secret/otp）的字段打码"""
    if isinstance(value, dict):
        return {k: ("******" if _is_sensitive_key(k) else _redact_value(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_value(v) for v in value]
    return value

@app.middleware("http")
async def api_audit_middleware(request: Request, call_next):
    path = request.url.path
    if not path.startswith("/api"):
        return await call_next(request)
    
    skip_paths = []
    if any(p in path for p in skip_paths):
        return await call_next(request)

    config = ConfigManager.get_config()

    expected_api_token = config.get("external_token")
    
    auth_header = request.headers.get("Authorization")
    provided_token = auth_header.replace("Bearer ", "").strip() if auth_header and auth_header.startswith("Bearer ") else None
    if not provided_token:
        provided_token = request.query_params.get("token") or request.query_params.get("apikey")

    is_authenticated = False
    
    if path == "/api/system/login" or path.startswith("/api/webhook") or path.startswith("/api/auth") or "/api/appearance/wallpaper_proxy" in path or (request.method == "GET" and "/api/appearance/wallpaper/uploads/" in path):
        is_authenticated = True
    
    elif request.method == "GET" and ("/api/system/img" in path or "/api/system/bgm_img" in path or "/api/appearance/image" in path):
        referer = request.headers.get("referer", "")
        host = request.headers.get("host", "")
        if host and host in referer:
            is_authenticated = True

    elif provided_token:
        payload = decode_access_token(provided_token)
        if payload and payload.get("sub") and payload.get("type") != "2fa_pending":
            from database import db
            from models import User, Session
            from sqlmodel import select
            try:
                jwt_never_expire = config.get("jwt_never_expire", False)
                
                async with db.session_scope() as session:
                    result = await session.execute(select(User).where(User.username == payload.get("sub")))
                    user = result.scalars().first()
                    if user:
                        validated = decode_access_token(provided_token, user.hashed_password)
                        if validated:
                            token_id = payload.get("jti")
                            if token_id:
                                if jwt_never_expire:
                                    session_result = await session.execute(
                                        select(Session).where(
                                            Session.user_id == user.id,
                                            Session.token_id == token_id
                                        )
                                    )
                                else:
                                    session_result = await session.execute(
                                        select(Session).where(
                                            Session.user_id == user.id,
                                            Session.token_id == token_id,
                                            Session.expires_at > datetime.utcnow()
                                        )
                                    )
                                db_session = session_result.scalars().first()
                                if db_session:
                                    # 认证已验证，先标记为已认证（last_activity 更新失败不应影响认证结果）
                                    is_authenticated = True
                                    # 更新 last_activity（非关键操作，并发 commit 可能因数据库锁竞争失败，忽略即可）
                                    try:
                                        db_session.last_activity = datetime.utcnow()
                                        session.add(db_session)
                                        await session.commit()
                                    except:
                                        pass
                                else:
                                    from logger import log_audit
                                    log_audit("AUTH", "会话失效", f"用户: {user.username}, Token ID: {token_id}", level="WARN")
            except:
                pass
        elif expected_api_token and provided_token == expected_api_token:
            is_authenticated = True

    if not is_authenticated:
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=401, content={"detail": "Authentication required."})

    query_params = dict(request.query_params)
    request_body = None
    
    content_type = request.headers.get("Content-Type", "")
    if "application/json" in content_type and request.method != "GET":
        try:
            body_bytes = await request.body()
            if body_bytes:
                request_body = json.loads(body_bytes)
        except:
            pass

    response = await call_next(request)

    if config.get("api_logging") is not False:
        from logger import log_audit
        status_code = response.status_code
        level = "INFO" if status_code < 400 else "ERROR"
        
        audit_details = {
            "ip": request.client.host if request.client else "unknown",
            "params": _redact_value(query_params),
        }
        if request_body:
            safe_body = _redact_value(request_body)

            audit_details["body"] = safe_body

        log_audit(
            module="API", 
            action=request.method, 
            message=f"{request.method} {path} ({status_code})",
            level=level,
            details=json.dumps(audit_details, ensure_ascii=False),
            to_root=(request.method != "GET" or level == "ERROR")
        )
        
    return response

# --- WebSocket 鉴权 ---
async def validate_user_token(token: str) -> bool:
    """校验用户 JWT：签名 + 密码指纹 + 数据库会话（与 API 中间件同标准），供 WebSocket 使用"""
    if not token:
        return False
    payload = decode_access_token(token)
    if not payload or not payload.get("sub") or payload.get("type") == "2fa_pending":
        return False
    from database import db
    from models import User, Session
    from sqlmodel import select
    try:
        config = ConfigManager.get_config()
        jwt_never_expire = config.get("jwt_never_expire", False)
        async with db.session_scope() as session:
            result = await session.execute(select(User).where(User.username == payload.get("sub")))
            user = result.scalars().first()
            if not user:
                return False
            if not decode_access_token(token, user.hashed_password):
                return False
            token_id = payload.get("jti")
            if not token_id:
                return False
            filters = [Session.user_id == user.id, Session.token_id == token_id]
            if not jwt_never_expire:
                filters.append(Session.expires_at > datetime.utcnow())
            session_result = await session.execute(select(Session).where(*filters))
            return session_result.scalars().first() is not None
    except Exception:
        return False

async def authenticate_websocket(websocket: WebSocket) -> bool:
    """WebSocket 握手鉴权：支持 ?token= / ?apikey= 或 Authorization 头"""
    token = websocket.query_params.get("token") or websocket.query_params.get("apikey")
    if not token:
        auth_header = websocket.headers.get("authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
    if not token:
        return False
    external_token = ConfigManager.get_config().get("external_token")
    if external_token and token == external_token:
        return True
    return await validate_user_token(token)

# --- WebSocket for Real-time Logs ---
@app.websocket("/ws/system/logs")
async def websocket_logs(websocket: WebSocket):
    await websocket.accept()
    if not await authenticate_websocket(websocket):
        await websocket.close(code=4401)
        return
    await LogBroadcaster.register(websocket)
    try:
        while True:
            await websocket.receive_text()
    except (WebSocketDisconnect, RuntimeError):
        await LogBroadcaster.unregister(websocket)

# --- WebSocket for Real-time Events (任务状态/服务状态推送，替代前端轮询) ---
from event_broadcaster import EventBroadcaster

@app.websocket("/ws/events")
async def websocket_events(websocket: WebSocket):
    await websocket.accept()
    if not await authenticate_websocket(websocket):
        await websocket.close(code=4401)
        return
    queue = EventBroadcaster.subscribe()

    async def receive_loop():
        """接收客户端消息（处理 ping/pong 心跳）"""
        try:
            while True:
                msg = await websocket.receive_text()
                try:
                    data = json.loads(msg)
                    if data.get("type") == "ping":
                        await websocket.send_text(json.dumps({"type": "pong"}))
                except Exception:
                    pass
        except (WebSocketDisconnect, RuntimeError):
            pass

    async def send_loop():
        """从广播队列读取消息并推送给客户端"""
        try:
            while True:
                msg = await queue.get()
                await websocket.send_text(msg)
        except (WebSocketDisconnect, RuntimeError):
            pass

    try:
        await asyncio.gather(receive_loop(), send_loop())
    except Exception:
        pass
    finally:
        EventBroadcaster.unsubscribe(queue)

# 2. Static Files & SPA Routing
DIST_DIR = os.path.join(os.path.dirname(__file__), "dist")

@app.on_event("startup")
async def startup_event():
    import time
    if hasattr(time, 'tzset'):
        time.tzset()
    init_logging()
    
    asyncio.create_task(LogBroadcaster.broadcast_loop())
    
    try:
        from database import init_db
        await init_db()
        logger.info("主数据库已连接并完成初始化。")
    except Exception as e:
        logger.error(f"主数据库初始化失败: {e}")

    # AI 助手状态入库：会话与技能启用状态读写均走数据库
    try:
        from assistant.skill_engine import SkillEngine
        await SkillEngine.hydrate_state_from_db()
        logger.info("AI 助手会话与技能状态已就绪（数据库）。")
    except Exception as e:
        logger.error(f"AI 助手状态入库初始化失败: {e}")

    await MetaCacheManager.init_db()
    
    try:
        from tmdbmatefull.database import TmdbFullDB
        await TmdbFullDB.init_db()
        logger.info("本地数据中心已就绪。")
    except Exception as e:
        logger.error(f"初始化本地数据中心失败: {e}")

    # 番剧分季：把生效规则预编译进内存，并启动 30s 版本轮询（多 worker 一致）
    try:
        from season_split import store as season_split_store
        await season_split_store.reload(trigger="启动")
        await season_split_store.start_watcher()
    except Exception as e:
        logger.warning(f"分季规则缓存初始化失败: {e}")

    await asyncio.to_thread(ConfigManager.init_config)
    
    # 壁纸后台预取：电脑端 / 移动端各自按 refresh_interval 定时换图（避免打开页面实时下载卡顿）
    try:
        from wallpaper_service import wallpaper_prefetch_loop
        asyncio.create_task(wallpaper_prefetch_loop())
    except Exception as e:
        logger.warning(f"壁纸后台预取启动失败: {e}")
    
    try:
        from recognition_engine.builtin_group_loader import BuiltinGroupLoader
        await asyncio.to_thread(BuiltinGroupLoader.load)
    except Exception as e:
        logger.warning(f"加载内置制作组失败: {e}")
    
    from auth_utils import ensure_default_user
    await ensure_default_user()

    from logger import log_audit
    log_audit("系统", "启动", "番剧管家 (Anime Manager) 服务正在启动...")
    
    async def async_init_tasks():
        startup_errors = []
        
        try:
            from clients.cd2.proto_loader import ensure_cd2_module
            await asyncio.to_thread(ensure_cd2_module)
        except Exception as e:
            logger.warning(f"CD2 预热跳过: {e}")
            startup_errors.append(f"CD2 模块预热失败")

        try:
            rules = await ConfigManager.get_cached_rules_async()
            ConfigManager._rule_memory_cache = rules
            logger.info(f"系统规则缓存预热完成 (干扰词: {len(rules['noise'])})")
        except Exception as e:
            logger.error(f"预热规则缓存失败: {e}")
            startup_errors.append(f"规则缓存预热失败")

        try:
            ConfigManager.load_privileged_rules()
        except Exception as e:
            logger.warning(f"加载特权规则失败: {e}")

        # 回收上个进程被中断时遗留的 running 任务记录：
        # 否则任务计划页的「立即执行」会永久返回 409（该任务正在运行中）
        try:
            from task_history import recover_orphan_running_tasks
            recycled = await recover_orphan_running_tasks()
            if recycled:
                log_audit("系统", "任务记录", f"已回收 {recycled} 条上次进程遗留的运行记录")
        except Exception as e:
            logger.error(f"回收遗留运行记录失败: {e}")

        MonitorManager.start_all()
        
        log_audit("系统", "启动完成", "所有后台服务已启动。")

        # Emby 索引初始化与定时同步
        try:
            from emby_index_service import is_index_empty, sync_index, init_status_from_db
            emby_config = ConfigManager.get_config()
            if emby_config.get('emby_url') and emby_config.get('emby_api_key'):
                empty = await is_index_empty()
                if empty:
                    logger.info("[Emby索引] 索引表为空，启动时自动同步...")
                    count = await sync_index()
                    if count >= 0:
                        logger.info(f"[Emby索引] 启动同步完成: {count} 条")
                    else:
                        logger.warning("[Emby索引] 启动同步失败")
                else:
                    logger.info("[Emby索引] 索引表非空，跳过启动同步，从数据库恢复状态")
                    await init_status_from_db()

                # 后台定时同步已由 MonitorManager 调度器统一管理 (emby_index_sync_job)
            else:
                logger.info("[Emby索引] Emby 未配置，跳过索引同步")
        except Exception as e:
            logger.warning(f"[Emby索引] 初始化失败: {e}")

        try:
            from notification import notification_manager
            from clients.cd2 import CD2TransferMonitor
            
            config = ConfigManager.get_config()
            cd2_clients = [c for c in config.get("download_clients", []) if c.get("type") == "cd2"]
            
            cd2_monitor_status = {
                "enabled": len(cd2_clients) > 0,
                "running": CD2TransferMonitor._thread is not None and CD2TransferMonitor._thread.is_alive(),
                "client": cd2_clients[0].get("name", "未命名") if cd2_clients else None
            }
            
            scheduler_jobs = 0
            if MonitorManager._scheduler:
                scheduler_jobs = len(MonitorManager._scheduler.get_jobs())
            
            status_info = {
                "cd2_monitor": cd2_monitor_status,
                "organize_tasks": len(config.get("organize_tasks", [])),
                "strm_tasks": len(config.get("strm_tasks", [])),
                "rss_feeds": len(config.get("rss_feeds", [])),
                "scheduler_jobs": scheduler_jobs,
                "errors": startup_errors
            }
            
            await notification_manager.notify_startup(status_info)
        except Exception as e:
            logger.warning(f"发送启动通知失败: {e}")

    MonitorManager.init(asyncio.get_running_loop())
    LogBroadcaster.set_loop(asyncio.get_running_loop())
    asyncio.create_task(async_init_tasks())

    async def _rebuild_delta_on_startup():
        """上次进程退出时如果还有「已入库但未登记进索引」的字体，启动后补一次重建。

        增量缓存（index_delta）只在内存里排队等 debounce；进程重启会丢掉那次计时，
        不补的话字体管家列表/缺字体预检会一直看不到这些字体（子集化不受影响）。
        """
        try:
            await asyncio.sleep(30)          # 让启动流程先跑完
            from pathlib import Path as _Path
            from config_manager import ConfigManager as _CM
            from font_core import binary as _afb, importer as _imp, index_delta as _delta

            cfg = _CM.get_config() or {}
            if not _delta.load(cfg).get("files"):
                return
            bp, _ = _afb.resolve_binary(cfg)
            if not bp:
                return
            _imp.schedule_rebuild(cfg, _Path(bp), delay=0)
            logger.info("[字体管家] 检测到未登记的增量字体，已安排一次索引重建")
        except Exception as _e:
            logger.warning(f"[字体管家] 启动补建索引失败（忽略）: {_e}")

    asyncio.create_task(_rebuild_delta_on_startup())

    async def warm_up_meta():
        try:
            from recognition.data_provider.bangumi.client import BangumiProvider
            from recognition.data_provider.tmdb.client import TMDBProvider
            from routers.system import get_tmdb_image
            logger.info("[系统] 正在预热元数据发现中心...")
            
            await BangumiProvider.get_calendar()
            await BangumiProvider.discover({"page": 1, "sort_by": "popularity.desc"})
            await BangumiProvider.discover({"page": 1, "sort_by": "match"})
            
            config = ConfigManager.get_config()
            tmdb_key = config.get("tmdb_api_key")
            if tmdb_key:
                tmdb = TMDBProvider(tmdb_key)
                await tmdb.discover("tv", {"page": 1, "sort_by": "popularity.desc"})
                await tmdb.discover("movie", {"page": 1, "sort_by": "popularity.desc"})
                await tmdb.get_popular("tv")
                await tmdb.get_popular("movie")
                
                trending = await tmdb.get_trending()
                
                poster_tasks = []
                results = trending.get("results", [])
                for item in results[:10]:
                    p_path = item.get("poster_path")
                    if p_path and "path=" in p_path:
                        try:
                            from urllib.parse import unquote, urlparse, parse_qs
                            parsed = urlparse(p_path)
                            actual_path = parse_qs(parsed.query).get('path', [None])[0]
                            if actual_path:
                                poster_tasks.append(get_tmdb_image(actual_path))
                        except: pass
                
                if poster_tasks:
                    logger.info(f"[系统] 正在后台预下载 {len(poster_tasks)} 张热点海报...")
                    await asyncio.gather(*poster_tasks, return_exceptions=True)
            
            logger.info("[系统] 元数据发现中心预热完成")
        except Exception as e:
            logger.warning(f"元数据预热异常: {e}")
    
    asyncio.create_task(warm_up_meta())

    log_audit("系统", "启动完成", "所有后台服务已启动。")

@app.on_event("shutdown")
async def shutdown_event():
    from logger import log_audit
    log_audit("系统", "停止", "正在关闭服务...")
    try:
        from season_split import store as season_split_store
        await season_split_store.stop_watcher()
    except Exception:
        pass
    try:
        from font_core.collector import stop_worker
        await stop_worker()
    except Exception:
        pass
    MonitorManager.stop_all()
    log_audit("系统", "停止", "服务已安全关闭。")

if os.path.exists(DIST_DIR):
    app.mount("/", NoCacheStaticFiles(directory=DIST_DIR, html=True), name="static")

    @app.exception_handler(404)
    async def spa_fallback(request, exc):
        # 只有页面导航才回落入口 HTML；/assets/*、/workbox-*、/api/* 等一律真 404。
        # 回落响应必须禁缓存：否则浏览器会启发式缓存这份旧入口，
        # 升级后普通刷新拿到的还是旧哈希，必须 Ctrl+F5 才能恢复。
        if _is_spa_navigation(request):
            return _apply_no_store(FileResponse(os.path.join(DIST_DIR, "index.html")))
        return JSONResponse(status_code=404, content={"detail": "Not Found"})

if __name__ == "__main__":
    import uvicorn
    ConfigManager.init_config()
    uvicorn.run(app, host="0.0.0.0", port=8000)

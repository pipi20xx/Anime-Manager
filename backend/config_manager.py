import os
import json
import httpx
import logging
import shutil
import copy
from datetime import datetime
from typing import List, Dict, Any, Optional
from organizer_core.renamer import Renamer
from logger import log_audit

CONFIG_PATH = "data/config.json"
CONFIG_BAK_PATH = "data/config.json.bak"

logger = logging.getLogger("ConfigManager")

class ConfigManager:
    DEFAULT_CONFIG = {
        "tmdb_api_key": "",
        "tmdb_image_domain": "image.tmdb.org",
        "tmdb_image_proxy": True,
        "bangumi_token": "",
        "bangumi_priority": False,
        "bangumi_failover": True,
        # 标题分词搜索：关闭时仅用完整标题查询（分词单词查询实测命中质量差，默认关闭）
        "enable_title_segmentation": False,
        "sytmdb_host": "",
        "sytmdb_token": "",
        "http_proxy": "",
        "proxy_services": {
            "tmdb": False,
            "bangumi": False,
            "remote_rules": False,
            "jackett": False,
            "telegram": False,
            "rss": False,
            # AniBT 站点源独立代理开关（RSS 抓取 + 字幕组/季度目录 API 共用）
            "anibt": False,
            "docker_hub": False
        },
        # ==== TMDB 完整数据（抓取 + 入库处理）可配置项 ====
        "tmdb_full": {
            "fetch": {
                "language": "zh-CN",
                "append_to_response": ["alternative_titles", "keywords", "translations", "credits"],
                "timeout_seconds": 20,
            },
            "title": {
                "region_order": ["CN", "SG", "HK", "TW"],
                "fallback": ["default", "original"],
                "prefer_original_when_cn_zh": True,
                "lock_on_ingest": True,
                # 锁定名称时同步写回 SYTMDB 的 patch-name（默认关闭；失败不中断入库）
                "push_name_to_sytmdb": False,
            },
            "overview": {
                "region_order": ["CN", "SG", "HK", "TW"],
                "fallback": ["default"],
            },
            "self_heal": {
                "enabled": True,
                # 目标语言：自愈/防误锁要锁成哪种语言（zh / en / ja）
                "target_lang": "zh",
                # 触发条件：ja=仅当锁定名为日语时才自愈；non_target=锁定名不是目标语言就自愈
                "trigger": "ja",
                # 目标语言的候选地区优先级（目标为 zh 时默认 CN→SG→HK→TW；en/ja 有内置默认，前端切换时回填）
                "region_order": ["CN", "SG", "HK", "TW"],
                # 严格匹配目标语言：true=候选必须真的命中目标语言才采用；false=宽松（与原行为一致，
                # 目标 zh/en 时只要候选不含假名就采用，即允许中文地区槽位里的英文标题）
                "strict_lang": False,
                # 追剧识别时自动自愈：识别到已有档案且按目标语言判定需要自愈时，自动重新抓取 TMDB 尝试修复（默认关闭）
                "auto_on_ingest": False,
                # 同一条记录两次自动自愈尝试的最小间隔（小时），防止同一批文件重复请求 TMDB
                "auto_on_ingest_cooldown_hours": 24,
            },
            "simplified": {
                "enabled": False,
                "mode": "t2s",
            },
        },
        # ==== TMDB 识别在线请求（TMDBProvider：搜索/详情）可配置项 ====
        "tmdb_online": {
            "language": "zh-CN",
            "search_language": "zh-CN",
            "timeout_seconds": 10,
            "append_to_response": ["credits", "external_ids", "images"],
            "include_image_language": "en,null",
            "cache": {
                "enabled": True,
                "search_ttl_hours": 6,
                "detail_ttl_hours": 168,
                "season_ttl_hours": 6,
                "alt_titles_ttl_hours": 6,
            },
        },
        "jackett_url": "",
        "jackett_api_key": "",
        "jackett_password": "",
        "emby_url": "",
        "emby_api_key": "",
        "emby_username": "",
        "emby_password": "",
        "emby_user_id": "",
        "telegram": {
            "bot_token": "",
            "chat_id": "",
            "enabled": False,
            # 渲染样式：minimal | default | detailed（仅对无专属排版的通用通知生效）
            "style": "default",
            "notify_on_sub_add": True,
            "notify_on_sub_del": True,
            "notify_on_sub_push": True,
            "notify_on_rule_push": True,
            "notify_on_organize": True,
            "notify_on_organize_error": True,
            "notify_on_strm_finish": True,
            "notify_on_strm_link": True,
            "notify_on_sub_complete": True,
            "notify_on_library_new": True,
            "notify_on_client_error": True,
            "notify_on_startup": True
        },
        "anime_priority": True,
        "offline_priority": True,
        "assistant_config": {
            "base_url": "",
            "api_key": "",
            "model": "",
            "provider": "ollama",
            "temperature": 0.7,
            "max_tokens": 64,
            "max_iterations": 10,
            "max_history_messages": 20,   # 会话历史条数上限
            "max_history_tokens": 24000,  # 会话历史 token 预算（0 = 只按条数限制）
            "thinking_level": "auto",     # 思考深度 off/auto/minimal/low/medium/high/max/xhigh
            "ai_fallback_enabled": False,
            "ai_result_skip_memory": True,  # AI 介入的识别结果不写入智能记忆 (防止记忆命中短路后续集数的 AI 裁决)
            # AI 介入的实现方式：oneshot = 一次性猜标题（默认）；agent = 工具循环（查 TMDB/离线库再下结论）
            "ai_mode": "oneshot",
            "ai_agent_max_iterations": 3,      # agent 模式单文件最多几轮
            "ai_agent_timeout_seconds": 25,    # agent 模式单文件墙钟预算（秒）
            "use_tools": True
        },
        "batch_enhancement": False,
        "series_fingerprint": True,
        # 季号校准：off 关闭 / shadow 只算不生效 / on 强证据下不一致时采纳（默认）
        "season_resolve_mode": "on",
        # 强制 AI 识别：全局默认关。开启后所有未显式覆盖的识别都直接走 AI（等效特权规则 ai=1）
        "force_ai": False,
        # ---- 番剧分季拆分（Season Splitter）----
        # off 关闭 / preview 只预览（不注入识别）/ on 启用
        "season_split_mode": "off",
        # 哪些入口生效：整理 / 订阅匹配 / 识别测试页
        "season_split_scope": {"organize": True, "subscription": False, "recognition_test": False},
        # 黑名单已迁移到 PG 表 public.season_split_blacklist（见 models.SeasonSplitBlacklist），
        # 不再作为配置项存在；旧版本遗留的 season_split_blacklist / season_split_blacklist_auto
        # 两个键会在 init_config() 里被清掉（名单从表里读，配置里留空壳只会误导）。
        "season_split_exclude_patterns": ["总集篇", "recap", r"\bOVA\b"],
        "season_split_priority": "tvdb, bangumi",
        "season_split_source": "",             # CureTMDb 规则表地址（默认不启用，需要自己在高级页填）
        "season_split_use_source": False,      # 生成方案时是否使用规则表
        "season_split_force_reference": False, # 跳过「日本动画 + 季数 1~2」的门槛
        "season_split_auto_generate": False,  # 识别时自动生成并启用分季规则（命中门槛且需要拆分时）
        "season_split_auto_push_sytmdb": False,  # 自动生成规则后顺带写入 SYTMDB 剧集组（失败不中断）
        "season_split_gap_days": 45,           # 间隔切分阈值（天）
        "season_split_ref_genre_ids": [16],      # 参照门槛：视为「动画」的 TMDB genre id 列表
        "season_split_ref_countries": ["JP"],    # 参照门槛：视为「日本动画」的出品国家代码
        "season_split_ref_season_min": 1,        # 参照门槛：自动参照的有效季数下限
        "season_split_ref_season_max": 2,        # 参照门槛：自动参照的有效季数上限
        "season_split_fixed_sizes": [12, 13],    # 固定集数兜底：每 N 集切一季
        "season_split_gap_mark_days": 21,        # 原始季列表「播出间隔」虚线的显示阈值（天）
        "season_split_use_includes_rules": True, # 生成渲染词时是否追加 includes=年份 规则
        "tvdb_api_key": "",                    # 空 = 使用官方共用 Key
        "custom_noise_words": [],
        "remote_noise_urls": [],
        "custom_release_groups": [],
        "remote_group_urls": [],
        "custom_render_words": [],
        "remote_render_urls": [],
        "custom_privileged_rules": [],
        "remote_privileged_urls": [],
        "rename_rules": Renamer.get_default_rules(),
        "organize_tasks": [], # 确保整理任务持久化
        "organizer_allowed_roots": [], # 文件管理/整理接口允许访问的根目录（绝对路径列表），为空时不限制
        "strm_tasks": [], # 确保 strm_tasks 也有默认占位符
        "download_clients": [],
        "rss_auto_refresh": True,
        "rss_refresh_interval": 15,
        "rss_detect_enabled": True, # RSS 定时探测订阅开关
        "stalled_monitor_enabled": True, # 死种清理巡检开关（间隔仍由 stalled_monitor_interval 控制，0 禁用）
        "daily_cleanup_enabled": True, # 每日日志清理开关
        "daily_cleanup_time": "03:00", # 每日日志清理时间
        "task_record_cleanup_enabled": True, # 任务中心记录定期清理开关
        "task_record_cleanup_time": "03:20", # 任务中心记录定期清理时间
        "task_record_retention_days": 30, # 任务执行记录保留天数
        "subscription_history_retention_days": 180, # 订阅历史事件保留天数（0=永久保留）
        "discover_warmup_enabled": True, # 发现页缓存预热开关
        "discover_warmup_time": "04:00", # 发现页缓存预热时间
        "emby_index_sync_enabled": True, # Emby 库索引定时同步开关
        "emby_index_sync_interval": 1440, # Emby 库索引同步间隔（分钟）
        "bgm_mapping_sync_interval": 7, # BangumiData 映射表同步间隔（天）
        "scheduler_cron_overrides": {}, # 任务计划页对内置定时任务的 cron 覆盖 {job_id: "cron 表达式"}
        "auto_clear_recognition": False,
        "auto_clear_interval": 24,
        "sub_auto_fill": False,
        "sub_fill_interval": 12,
        "rule_auto_update": False,
        "rule_update_interval": 24,
        "external_token": "",
        "api_logging": True,
        "jwt_never_expire": False, # JWT 令牌永不过期
        "stalled_timeout_minutes": 0, # 死种清理超时阈值（分钟），0为禁用
        "stalled_monitor_interval": 30, # 下载超时巡检间隔（分钟）
        "download_max_fail_count": 3, # 下载失败最大重试次数，超过后自动加入黑名单
        "health_check_enabled": True, # 是否开启健康检查自动巡检
        "health_check_interval": 30, # 健康检查巡检间隔（分钟）
        "calendar_daily_push": False,
        "calendar_push_time": "09:00",
        "calendar_pin_message": False,
        "bgm_schedule_daily_push": False, # BGM 放送表每日推送
        "bgm_schedule_push_time": "09:00", # BGM 放送表每日推送时间
        "bgm_schedule_pin_message": False, # BGM 放送表推送消息置顶
        "subscription_notify_enabled": True, # 订阅智能提醒
        "subscription_notify_interval": 60, # 检查间隔（分钟）
        "subscription_notify_on_new_episode": True, # 新集播出时发送通知
        "subscription_daily_summary": False, # 每日摘要
        "subscription_summary_time": "08:00", # 每日摘要推送时间
        "telegram_bot_enabled": False, # Telegram Bot 对话功能
        "telegram_allowed_chats": [], # 允许的 chat_id 列表（空为不限制）
        "file_browser_favorites": [], # 文件浏览器收藏夹 [{"name": "显示名", "path": "/path/to/dir"}]
        "deep_delete": {
            "enabled": False,               # 是否启用 Emby 深度删除联动 CD2
            "delete_preference": "files",   # 删除偏好: files=仅删文件, folder=尝试删整个文件夹, auto=根据 IsFolder 自动判断
            "permanent_delete": False,      # True=永久删除, False=删除到回收站
            "notify_on_delete": True,       # 联动删除后是否发送 TG 通知
            "cleanup_empty_folder": False,  # 删除文件后检查并清理空的父文件夹
            "path_mappings": []             # 路径映射规则 [{"from": "前缀", "to": "替换为"}]
        },
        "webhook_ledger": {
            "enabled": True,                # 联动记录中心开关（关闭后 webhook 不落台账、不做持久化判重）
            "dedup_window_seconds": 180,    # 事件判重窗口（秒）：原生 Webhook 与内部监控对同一文件的重复触发在此窗口内合并
            "retention_days": 90            # 联动记录保留天数
        },
        "font_manager": {
            # ── 字体来源 ──
            "library_dir": "",                 # 字体库目录（用户自选，用于构建 assfonts 字体索引）
            "extra_library_dirs": [],          # 额外字体库目录（可多个，索引构建时多次 -f 叠加）
            "index_dir": "data/fonts/index",   # assfonts 索引（fonts.json）存放目录
            "workspace_dir": "data/fonts/jobs",  # 上传字幕与成品的工作目录
            "organize_tmp_dir": "data/fonts/organize_tmp",  # 整理任务随行字幕子集化的临时目录
            # ── 处理模式与方式（对齐 assfonts 全部命令行能力）──
            "mode": "default",                 # default/subset_only/embed_only/clean_embedded/combined_subset
            "extra_font_dir": "",              # 本次处理的额外字体目录（-f），用于「仅内嵌」等场景
            "output_dir": "",                  # 输出目录（-o），留空=任务工作目录
            "rename_fonts": False,             # 重命名子集化字体（-r，避免与系统字体冲突）
            "hdr_luminance": 0,                # HDR 亮度压暗（-l；0=不处理，203 为上游默认值）
            "internal_threads": 0,             # 内核内部线程数（-m；0=内核默认）
            "verbose_level": 3,                # 内核日志级别（-v；0-3，注意 <2 会吞掉缺字体提示）
            "keep_subset_dir": True,           # 是否保留 <字幕名>_subsetted 子集字体文件夹
            "delete_source": False,            # 处理成功后删除上传的源字幕副本（无法再重试）
            # ── 字体上传 ──
            "temp_font_dir": "data/fonts/temp_fonts",  # 临时字体池（只作为处理时的 -f 补充源，不进字体库）
            "auto_rebuild_after_upload": True,  # 上传字体到字体库后自动重建索引
            # ── 压缩包导入（字体包 → 解压 → 比对 → 入库）──
            "import_dir": "data/fonts/import",           # 导入工作区（解压/探测/报告，不属于字体库）
            "imported_dir": "data/fonts/imported",       # 导入字体的独立落库目录（自动进 -f）
            "replaced_dir": "data/fonts/replaced",       # 冲突替换时旧文件的备份目录（不直接删）
            "import_target": "separate",                 # separate=独立目录 / primary=主库的 imported 子目录
            "import_subfolder": True,                    # 每次导入是否建 <时间戳>-<任务号> 子目录（关闭=直接放进落库目录）
            "import_default_policy": "keep",             # 默认冲突策略：keep 保留库内 / replace 备份后替换 / skip 跳过
            "import_rebuild_debounce": 120,              # 入库后延迟合并重建索引的秒数（0=立即）
            "import_job_ttl_hours": 720,                 # 原始压缩包保留小时数（0=不清理，始终保留）；导入记录永久保留在数据库
            # ── 字体包自动采集（跟随整理流程投递 + 异步处理；与子集化无关联）──
            "collect_enabled": False,                    # 是否启用（整理时识别到字体包就投递）
            "collect_mode": "auto_commit",               # auto_commit=自动入库 new / report_only=只出报告
            "collect_cleanup": False,                    # 采集成功后删除原压缩包（默认保留给 qB 做种）
            "import_max_archive_mb": 512,                # 单压缩包上限（MB）
            "import_max_extract_mb": 2048,               # 单包解压总量上限（MB）
            "import_max_font_mb": 256,                   # 单字体上限（MB）
            "import_max_entries": 5000,                  # 单包条目数上限
            "import_max_fonts": 2000,                    # 单包字体数上限
            # ── 内核 ──
            "binary_path": "",                 # 自定义 assfonts 路径（留空=自动：data/bin > 镜像内置）
            "proxy_for_update": True           # 检查/下载内核更新时是否走系统 http_proxy
        },
        "database": {
            "type": "postgresql", # 仅支持 postgresql
            "host": "localhost",
            "port": 5432,
            "user": "postgres",
            "password": "",
            "database": "anime_pro_matcher"
        }
    }

    # --- 配置文件读取缓存（基于 mtime 的惰性缓存）---
    # 缓存的是「从文件读出并和 DEFAULT_CONFIG 合并后」的 raw 配置，
    # 不含环境变量覆盖（环境变量每次 get_config 都重新应用，保证实时性）。
    # 这样既避免了每次 get_config 都同步读盘阻塞事件循环，
    # 又能在配置文件被写入后（mtime 变化）自动失效。
    _raw_cache: Optional[Dict] = None
    _raw_cache_mtime: float = -1.0
    _raw_cache_load_path: Optional[str] = None

    @staticmethod
    def _invalidate_cache():
        """失效配置读取缓存（在配置文件被写入后调用）"""
        ConfigManager._raw_cache = None
        ConfigManager._raw_cache_mtime = -1.0
        ConfigManager._raw_cache_load_path = None

    @staticmethod
    def _load_raw_config() -> Dict:
        """
        从文件读取配置并与 DEFAULT_CONFIG 合并。带基于 mtime 的缓存，
        避免每次 get_config 都同步读盘阻塞事件循环。
        """
        load_path = CONFIG_PATH if os.path.exists(CONFIG_PATH) else (CONFIG_BAK_PATH if os.path.exists(CONFIG_BAK_PATH) else None)
        if load_path is None:
            # 首次启动，配置文件不存在，初始化之
            ConfigManager.init_config()
            load_path = CONFIG_PATH if os.path.exists(CONFIG_PATH) else None

        try:
            mtime = os.path.getmtime(load_path) if load_path else 0.0
        except OSError:
            mtime = 0.0

        # 命中缓存：路径相同且 mtime 未变
        if (ConfigManager._raw_cache is not None
                and ConfigManager._raw_cache_load_path == load_path
                and mtime == ConfigManager._raw_cache_mtime):
            return copy.deepcopy(ConfigManager._raw_cache)

        # 未命中：真正读盘
        config = copy.deepcopy(ConfigManager.DEFAULT_CONFIG)
        try:
            if load_path:
                with open(load_path, "r", encoding="utf-8") as f:
                    existing = json.load(f)
                    for k, v in existing.items():
                        if k in config and isinstance(v, dict) and isinstance(config[k], dict):
                            config[k].update(v)
                        else:
                            config[k] = v
                    # 兼容旧配置：新增 AniBT 独立代理开关时，沿用原 rss 开关（仅在旧文件无该键时迁移一次）
                    ps_existing = existing.get("proxy_services") or {}
                    if isinstance(config.get("proxy_services"), dict) and "anibt" not in ps_existing:
                        config["proxy_services"]["anibt"] = bool(config["proxy_services"].get("rss", False))
        except Exception as e:
            logger.error(f"加载配置文件失败: {e}")

        ConfigManager._raw_cache = config
        ConfigManager._raw_cache_mtime = mtime
        ConfigManager._raw_cache_load_path = load_path
        return copy.deepcopy(config)

    @staticmethod
    def _save_atomic(path: str, data: Any):
        """原子级写入文件，防止磁盘满导致文件损坏"""
        tmp_path = path + ".tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
                f.flush()
                os.fsync(f.fileno()) # 强制刷盘
            
            # 写入成功后，执行原子替换
            os.replace(tmp_path, path)
            
            # 同时保留一份备份
            if path == CONFIG_PATH:
                shutil.copy2(path, CONFIG_BAK_PATH)

            # 配置文件已变更，失效读取缓存
            ConfigManager._invalidate_cache()
        except Exception as e:
            logger.error(f"Atomic save failed for {path}: {e}")
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            raise

    @staticmethod
    def init_config():
        if not os.path.exists("data"): os.makedirs("data")
        config = ConfigManager.DEFAULT_CONFIG.copy()
        
        load_success = False
        
        # 依次尝试从主文件和备份文件加载
        for path in [CONFIG_PATH, CONFIG_BAK_PATH]:
            if os.path.exists(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        content = f.read().strip()
                        if not content: continue # 跳过空文件
                        
                        existing = json.loads(content)
                        for k, v in existing.items():
                            if k not in config:
                                # 保留不在 DEFAULT_CONFIG 里的自定义字段（如 appearance）
                                config[k] = v
                                continue
                            
                            if isinstance(v, dict) and isinstance(config.get(k), dict):
                                config[k].update(v)
                            else:
                                config[k] = v
                        load_success = True
                        logger.info(f"配置文件加载成功: {path}")
                        break # 加载成功，退出循环
                except Exception as e:
                    logger.error(f"Failed to load config from {path}: {e}")
                    # 如果主文件坏了但备份文件还没试，继续循环
                    continue
        
        # 黑名单搬进了 PG 表（public.season_split_blacklist），配置里不再保留这两个键。
        # 上面的合并循环会把 DEFAULT_CONFIG 里没有的键当「自定义字段」原样保留，所以必须显式清掉，
        # 否则旧名单会一直躺在 config.json 里冒充有效配置。旧文件本身还有 .bak 兜底。
        for legacy_key in ("season_split_blacklist", "season_split_blacklist_auto"):
            legacy_value = config.pop(legacy_key, None)
            if legacy_value:
                logger.warning(
                    f"[分季] 已废弃配置项 {legacy_key}（{len(legacy_value)} 条）——"
                    f"黑名单现在存 PG 表 public.season_split_blacklist，本次升级从空名单开始"
                )

        # 如果文件存在但全部加载失败，这说明真的坏了，为了安全起见，不要盲目覆盖！
        if os.path.exists(CONFIG_PATH) and not load_success:
            msg = "配置文件已损坏且无法从备份恢复！请手动检查 data/config.json。程序将停止以防止数据丢失。"
            logger.critical(msg)
            # 抛出异常阻止程序启动，保护现场
            # raise RuntimeError(msg) 
            # 这里如果不抛异常，则会自动使用默认值并保存，导致丢配置
        
        ConfigManager._save_atomic(CONFIG_PATH, config)

    @staticmethod
    def get_config() -> Dict:
        # 通过 _load_raw_config 拿到带 mtime 缓存的配置（避免每次读盘阻塞事件循环）
        config = ConfigManager._load_raw_config()

        # --- 环境变量强制覆盖逻辑 (优先级最高，每次都应用以保证实时性) ---
        if "database" not in config:
            config["database"] = {}

        db_conf = config["database"]
        # 显式读取环境变量，并自动去除可能存在的空格
        env_host = os.getenv("DB_HOST")
        env_port = os.getenv("DB_PORT")
        env_user = os.getenv("DB_USER")
        env_pass = os.getenv("DB_PASS")
        env_name = os.getenv("DB_NAME")

        if env_host: db_conf["host"] = env_host.strip()
        if env_port: db_conf["port"] = int(env_port.strip())
        if env_user: db_conf["user"] = env_user.strip()
        if env_pass: db_conf["password"] = env_pass.strip()
        if env_name: db_conf["database"] = env_name.strip()

        config["database"] = db_conf

        # 确保 download_clients 始终是数组
        if not isinstance(config.get("download_clients"), list):
            config["download_clients"] = []

        return config

    @staticmethod
    def get_proxy(service_name: str) -> Optional[str]:
        config = ConfigManager.get_config()
        proxy_url = config.get("http_proxy", "")
        services = config.get("proxy_services", {})

        # AniBT 独立开关：老配置若还没有 anibt 键，回退沿用原 rss 开关，避免升级后代理突然失效
        if service_name == "anibt" and "anibt" not in services:
            enabled = services.get("rss", False)
        else:
            enabled = services.get(service_name, False)

        if proxy_url and enabled:
            return proxy_url
        return None

    @staticmethod
    def get_tmdb_image_domain() -> str:
        config = ConfigManager.get_config()
        domain = config.get("tmdb_image_domain", "image.tmdb.org")
        return domain if domain else "image.tmdb.org"

    @staticmethod
    def get_tmdb_full_config() -> Dict:
        """返回 TMDB 完整数据的生效配置（默认值与用户配置深合并，保证新增键始终有默认值）。"""
        defaults = ConfigManager.DEFAULT_CONFIG.get("tmdb_full", {}) or {}
        user = (ConfigManager.get_config() or {}).get("tmdb_full", {}) or {}
        return ConfigManager._deep_merge(defaults, user)

    @staticmethod
    def get_tmdb_online_config() -> Dict:
        """返回 TMDB 识别在线请求（TMDBProvider）的生效配置。"""
        defaults = ConfigManager.DEFAULT_CONFIG.get("tmdb_online", {}) or {}
        user = (ConfigManager.get_config() or {}).get("tmdb_online", {}) or {}
        return ConfigManager._deep_merge(defaults, user)

    @staticmethod
    async def fetch_urls(urls: List[str]) -> List[str]:
        results = []
        proxy = ConfigManager.get_proxy("remote_rules")
        if proxy:
            logger.info(f"[Proxy] 🌐 通过代理 {proxy} 拉取远程规则")
        async with httpx.AsyncClient(follow_redirects=True, proxy=proxy) as client:
            for url in urls:
                url = url.strip()
                if not url.startswith("http"): continue
                try:
                    resp = await client.get(url, timeout=15)
                    if resp.status_code == 200:
                        content = resp.content.decode('utf-8-sig')
                        lines = [l.strip() for l in content.splitlines() if l.strip() and not l.strip().startswith("#")]
                        results.extend(lines)
                except Exception as e:
                    logger.warning(f"Fetch failed for {url}: {e}")
        return results

    @staticmethod
    async def refresh_remote_rules():
        from models import RemoteRule
        from database import db
        from sqlalchemy import delete
        
        config = ConfigManager.get_config()
        log_audit("同步", "刷新开始", "正在从远程拉取最新的识别规则...")
        
        cache_data = {
            "noise": await ConfigManager.fetch_urls(config.get("remote_noise_urls", [])),
            "groups": await ConfigManager.fetch_urls(config.get("remote_group_urls", [])),
            "render": await ConfigManager.fetch_urls(config.get("remote_render_urls", [])),
            "privileged": await ConfigManager.fetch_urls(config.get("remote_privileged_urls", []))
        }
        
        # 写入数据库 (独立表存储)
        async with db.session_scope() as session:
            # 1. 清空旧规则
            await session.execute(delete(RemoteRule))
            # 2. 插入新规则
            for cat, items in cache_data.items():
                new_rule = RemoteRule(category=cat, content=items, updated_at=datetime.now())
                session.add(new_rule)
            await session.commit()
        
        # 立即同步到内存
        ConfigManager._rule_memory_cache = cache_data
        
        # 加载特权规则到处理器
        privileged_rules = cache_data.get("privileged", []) + config.get("custom_privileged_rules", [])
        if privileged_rules:
            from recognition_engine.special_episode_handler import SpecialEpisodeHandler
            SpecialEpisodeHandler.load_external_rules(privileged_rules)
        
        total = sum(len(v) for v in cache_data.items())
        log_audit("同步", "刷新完成", f"远程规则同步成功，共获取 {total} 条新规则")
        return cache_data

    @staticmethod
    async def get_cached_rules_async():
        """异步获取缓存规则 (优先从独立表读取)"""
        from models import RemoteRule
        from database import db
        from sqlalchemy import select
        
        rules = {"noise": [], "render": [], "groups": [], "privileged": []}
        try:
            async with db.session_scope():
                stmt = select(RemoteRule)
                res = await db.all(RemoteRule, stmt)
                if res:
                    for r in res:
                        rules[r.category] = r.content
                else:
                    # 兼容性回退：尝试从旧的 discover_cache 读取一次
                    from metadata.meta_cache import MetaCacheManager
                    old_rules = await MetaCacheManager.get_discover_cache("remote_rule_cache")
                    if old_rules:
                        rules = old_rules
                        # 顺便迁移到新表
                        for cat, items in rules.items():
                            db_rule = RemoteRule(category=cat, content=items)
                            await db.save(db_rule, audit=False)
        except:
            pass
            
        return rules

    @staticmethod
    def get_cached_rules():
        """同步获取缓存规则，合并内存中的远程规则和实时的本地智能规则"""
        # 1. 获取内存中的远程规则备份
        rules = getattr(ConfigManager, "_rule_memory_cache", {"noise": [], "render": [], "groups": [], "privileged": []}).copy()
        
        return rules

    @staticmethod
    def clear_cached_rules():
        """清除远程规则缓存，强制下次从数据库重新加载"""
        if hasattr(ConfigManager, "_rule_memory_cache"):
            delattr(ConfigManager, "_rule_memory_cache")
        if hasattr(ConfigManager, "get_cached_rules"):
            if hasattr(ConfigManager.get_cached_rules, "__cache__"):
                delattr(ConfigManager.get_cached_rules, "__cache__")

    @staticmethod
    def load_privileged_rules():
        """加载特权规则 (启动时调用)"""
        try:
            config = ConfigManager.get_config()
            custom_rules = config.get("custom_privileged_rules", [])
            
            # 尝试从缓存获取远程规则
            cached = ConfigManager.get_cached_rules()
            remote_rules = cached.get("privileged", [])
            
            all_rules = remote_rules + custom_rules
            if all_rules:
                from recognition_engine.special_episode_handler import SpecialEpisodeHandler
                SpecialEpisodeHandler.load_external_rules(all_rules)
                logger.info(f"[Config] 已加载 {len(all_rules)} 条特权规则")
        except Exception as e:
            logger.warning(f"[Config] 加载特权规则失败: {e}")

    @staticmethod
    def _deep_merge(base: Dict, override: Dict) -> Dict:
        """递归合并字典，保留基础配置中未覆盖的字段"""
        result = copy.deepcopy(base)
        for key, value in override.items():
            # appearance.instances 和 appearance.pages 字段整体替换：
            # 前端每次发送完整状态，深合并会导致已删除的 key 残留在配置中无法清除
            if key in ("instances", "pages") and isinstance(value, dict):
                result[key] = copy.deepcopy(value)
            elif key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = ConfigManager._deep_merge(result[key], value)
            else:
                result[key] = copy.deepcopy(value) if isinstance(value, (dict, list)) else value
        return result

    @staticmethod
    def update_config(new_config: Dict):
        current = ConfigManager.get_config()
        merged = ConfigManager._deep_merge(current, new_config)
        ConfigManager._save_atomic(CONFIG_PATH, merged)
        log_audit("系统", "配置更新", "系统全局配置已更新")
        
        # 重新加载特权规则（如果配置中有更新）
        if "custom_privileged_rules" in new_config or "remote_privileged_urls" in new_config:
            ConfigManager.load_privileged_rules()
        
        # 重新获取远程规则（如果远程URL有更新）
        if ("remote_noise_urls" in new_config or 
            "remote_group_urls" in new_config or 
            "remote_render_urls" in new_config or
            "remote_privileged_urls" in new_config):
            # 清除缓存
            ConfigManager.clear_cached_rules()
            # 重新获取远程规则（后台任务）
            import asyncio
            try:
                loop = asyncio.get_event_loop()
                if loop and not loop.is_closed():
                    asyncio.create_task(ConfigManager.refresh_remote_rules())
            except RuntimeError:
                pass

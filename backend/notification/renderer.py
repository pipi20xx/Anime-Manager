"""通知渲染层 —— 所有图标、排版、HTML 格式集中在此。

改样式只改本文件，不影响业务代码。
渲染器从 ``Notification.data`` 读取扩展字段，按事件类型分发到对应的排版方法；
未提供专属排版的事件回退到通用 minimal/default/detailed 样式。
"""
import html as _html
import re as _re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import Notification

from .models import NotificationEvent


class NotificationRenderer:
    """通知渲染器：``Notification`` → Telegram HTML 文本。"""

    # 事件图标映射（改图标只改这里）
    ICONS = {
        NotificationEvent.DOWNLOAD_COMPLETE: "✅",
        NotificationEvent.DOWNLOAD_FAILED: "❌",
        NotificationEvent.TORRENT_DOWNLOAD_FAILED: "❌",
        NotificationEvent.ORGANIZE_COMPLETE: "🎬",
        NotificationEvent.ORGANIZE_FAILED: "🚨",
        NotificationEvent.SUB_ADDED: "📺",
        NotificationEvent.SUB_DELETED: "🗑️",
        NotificationEvent.SUB_COMPLETED: "🎊",
        NotificationEvent.SUB_MATCHED: "🎯",
        NotificationEvent.EPISODE_AIRED: "🎬",
        NotificationEvent.RULE_MATCHED: "⚡️",
        NotificationEvent.STRM_TASK_FINISHED: "🎬",
        NotificationEvent.STRM_LINK_CREATED: "🔗",
        NotificationEvent.STRM_WEBHOOK: "🔗",
        NotificationEvent.LIBRARY_NEW: "📺",
        NotificationEvent.LIBRARY_DELETED: "🧹",
        NotificationEvent.DEEP_DELETE_CD2: "☁️",
        NotificationEvent.CLIENT_ERROR: "⚠️",
        NotificationEvent.CLIENT_PUSH_FAILED: "⚠️",
        NotificationEvent.RSS_UPDATED: "📡",
        NotificationEvent.TASK_STARTED: "🚀",
        NotificationEvent.TASK_COMPLETED: "✨",
        NotificationEvent.SYSTEM_STARTUP: "🚀",
        NotificationEvent.SYSTEM_HEALTH: "🚨",
        NotificationEvent.SYSTEM_WARNING: "🔔",
        NotificationEvent.CALENDAR_DAILY: "📅",
        NotificationEvent.DAILY_SUMMARY: "📅",
        NotificationEvent.BGM_SCHEDULE_DAILY: "📺",
        NotificationEvent.TEST: "🔔",
        NotificationEvent.RAW: "📌",
    }

    # 事件标题前缀（改前缀只改这里）
    PREFIXES = {
        NotificationEvent.DOWNLOAD_COMPLETE: "下载完成",
        NotificationEvent.DOWNLOAD_FAILED: "下载失败",
        NotificationEvent.ORGANIZE_COMPLETE: "整理完成",
        NotificationEvent.ORGANIZE_FAILED: "整理失败",
    }

    # 通用 detailed 样式里显示的扩展字段定义：(data_key, 图标, 标签, 格式化函数)
    _GENERIC_FIELDS = [
        ("size", "💾", "大小", lambda v: v),
        ("quality", "🎬", "质量", lambda v: v),
        ("site", "📍", "站点", lambda v: v),
        ("episode", "📺", "集数", lambda v: f"第{v}集"),
    ]

    def render(self, notification: "Notification", style: str = "default") -> str:
        """渲染通知为 Telegram HTML 文本。

        Args:
            notification: 标准通知对象。
            style: ``"minimal"`` | ``"default"`` | ``"detailed"``。
                   拥有专属排版的事件忽略该参数，始终输出其规范布局。
        """
        # RAW 事件：原样返回 message，不做任何包装
        if notification.event_type == NotificationEvent.RAW:
            return notification.message

        # 优先使用事件专属排版方法
        handler_name = f"_render_{notification.event_type.value}"
        handler = getattr(self, handler_name, None)
        if handler is not None:
            return handler(notification)

        # 回退到通用样式
        if style == "minimal":
            return self._render_minimal(notification)
        if style == "detailed":
            return self._render_detailed(notification)
        return self._render_default(notification)

    # ────────────────────────────────────────────────────────
    # 通用样式
    # ────────────────────────────────────────────────────────

    def _icon(self, notification: "Notification") -> str:
        return self.ICONS.get(notification.event_type, "📌")

    def _render_minimal(self, n: "Notification") -> str:
        icon = self._icon(n)
        if n.title:
            return f"{icon} {n.title}"
        return f"{icon} {n.message}".strip()

    def _render_default(self, n: "Notification") -> str:
        icon = self._icon(n)
        if n.title:
            return f"{icon} <b>{n.title}</b>\n{n.message}".rstrip()
        return f"{icon} {n.message}".rstrip()

    def _render_detailed(self, n: "Notification") -> str:
        icon = self._icon(n)
        lines = []
        if n.title:
            lines.append(f"{icon} <b>{n.title}</b>")
        else:
            lines.append(f"{icon} <b>{self.PREFIXES.get(n.event_type, '')}</b>".rstrip())
        lines.append("")
        if n.message:
            lines.append(n.message)

        fields = []
        for key, emo, label, fmt in self._GENERIC_FIELDS:
            val = n.data.get(key)
            if val:
                fields.append(f"{emo} {label}：{fmt(val)}")
        if fields:
            lines.append("")
            lines.extend(fields)
        return "\n".join(lines).rstrip()

    # ────────────────────────────────────────────────────────
    # 工具方法
    # ────────────────────────────────────────────────────────

    @staticmethod
    def _se_info(season, episode, category: str = "") -> str:
        """构造 Sxx Exx 信息；电影返回空串。"""
        if category in ("电影", "movie"):
            return ""
        if isinstance(season, int):
            s = f"S{season:02d}"
        elif season is None:
            s = ""
        else:
            s = f"S{season}"
        e = f"E{episode:02d}" if isinstance(episode, int) else f"E{episode}"
        return f"{s} {e}".strip()

    @staticmethod
    def _range_info(media_type: str, season, start_ep, end_ep) -> str:
        """订阅范围信息（新增/删除订阅用）。"""
        if media_type != "tv" and media_type != "剧集":
            return ""
        s_str = f"S{season:02d}" if isinstance(season, int) else f"S{season}"
        e_str = f"E{start_ep}"
        if end_ep and end_ep > 0:
            e_str += f"-{end_ep}"
        else:
            e_str += "+"
        return f"🔢 <b>范围：</b>{s_str} {e_str}\n"

    @staticmethod
    def _safe_html(value, limit: int | None = None) -> str:
        """把任意动态文本安全地嵌入 Telegram HTML 消息。

        Emby/Bangumi 的剧情简介里常带 ``<br>`` 之类的标签，而 Telegram 的 HTML
        parse_mode 并不支持 ``<br>``，会导致整条消息解析失败、回退成纯文本后把
        ``<b>``/``<br>`` 原样显示给用户。这里统一处理：先解码实体，再把 ``<br>``
        转成换行、去掉其余标签，最后转义 ``&<>``，保证只保留渲染器自身的格式标签。
        """
        s = str(value if value is not None else "")
        s = _html.unescape(s)
        s = _re.sub(r"(?i)<\s*br\s*/?\s*>\s*", "\n", s)
        s = _re.sub(r"<[^>]*>", "", s)
        if limit and len(s) > limit:
            s = s[:limit] + "..."
        return _html.escape(s, quote=False)

    @staticmethod
    def _id_text(d: dict) -> str:
        """入库通知「影号」显示：优先 TMDB，其次 BGM（BGM 直通时 tmdb 为空）。"""
        tmdb_id = d.get("tmdb_id")
        if tmdb_id:
            return str(tmdb_id)
        bgm_id = d.get("bgm_id")
        if bgm_id:
            return f"BGM: {bgm_id}"
        return "-"

    # ────────────────────────────────────────────────────────
    # 事件专属排版
    # ────────────────────────────────────────────────────────

    def _render_test(self, n: "Notification") -> str:
        return (
            "<b>🔔 测试通知</b>\n\n"
            "您的 Telegram 机器人配置成功！"
        )

    def _render_sub_added(self, n: "Notification") -> str:
        d = n.data
        title = d.get("title", "")
        year = d.get("year") or ""
        media_type = d.get("media_type", "tv")
        category = "电影" if media_type == "movie" else "剧集"
        range_info = self._range_info(media_type, d.get("season", 1), d.get("start_episode", 1), d.get("end_episode", 0))
        title_line = f"{title} ({year})" if year else title
        return (
            f"📺 <b>新增订阅：{title_line}</b>\n\n"
            f"📚 <b>类型：</b>{category}\n"
            f"{range_info}"
            f"🆔 <b>影号：</b>{self._id_text(d)}\n"
        )

    def _render_sub_deleted(self, n: "Notification") -> str:
        d = n.data
        title = d.get("title", "")
        year = d.get("year") or ""
        media_type = d.get("media_type", "tv")
        category = "电影" if media_type == "movie" else "剧集"
        range_info = self._range_info(media_type, d.get("season", 1), d.get("start_episode", 1), d.get("end_episode", 0))
        title_line = f"{title} ({year})" if year else title
        return (
            f"🗑️ <b>已删除订阅：{title_line}</b>\n\n"
            f"📚 <b>类型：</b>{category}\n"
            f"{range_info}"
            f"🆔 <b>影号：</b>{self._id_text(d)}\n"
        )

    def _render_sub_completed(self, n: "Notification") -> str:
        d = n.data
        title = d.get("title", "")
        season = d.get("season", 1)
        media_type = d.get("media_type", "tv")
        s_info = f" (S{season:02d})" if media_type == "tv" and isinstance(season, int) else (f" (S{season})" if media_type == "tv" and season else "")
        return (
            f"🎊 <b>订阅作品已完结</b>\n\n"
            f"🎬 <b>名称：</b>{title}{s_info}\n"
            f"✅ <b>状态：</b>所有指定集数已补全，任务已自动清理。\n"
        )

    @staticmethod
    def _format_episode_set(season, ep_nums) -> str:
        """把集数列表格式化为 ``S01 E01-E08`` / ``S01 E01, E03`` 形式。

        - 单集：``S01 E01``
        - 连续：``S01 E01-E08``
        - 断续：``S01 E01, E03, E05``
        """
        uniq = sorted({int(e) for e in ep_nums if e is not None})
        s = f"S{season:02d}" if isinstance(season, int) else (f"S{season}" if season else "")
        if not uniq:
            return s
        if len(uniq) == 1:
            e_disp = f"E{uniq[0]:02d}"
        elif uniq == list(range(uniq[0], uniq[-1] + 1)):
            e_disp = f"E{uniq[0]:02d}-E{uniq[-1]:02d}"
        else:
            e_disp = ", ".join(f"E{n:02d}" for n in uniq)
        return f"{s} {e_disp}".strip()

    def _render_sub_matched(self, n: "Notification") -> str:
        d = n.data
        # 批量补全汇总：一次补全任务推了多集，data 里带 episodes 列表 → 合并为一条
        episodes = d.get("episodes")
        if episodes:
            return self._render_sub_matched_aggregated(d, episodes)

        tmdb_title = d.get("tmdb_title", "")
        year = d.get("year", "")
        se_info = d.get("se_info", "")
        resolution = d.get("resolution", "") or "未知"
        team = d.get("team", "") or "未知"
        tmdb_id = d.get("tmdb_id")
        source_title = d.get("source_title", "")
        raw_title = d.get("raw_title", "Unknown")

        lines = [f"🎯 <b>发现订阅更新：{tmdb_title}</b>\n"]
        name_line = f"🎬 <b>名称：</b>{tmdb_title} ({year})" if year else f"🎬 <b>名称：</b>{tmdb_title}"
        lines.append(name_line)
        if se_info:
            lines.append(f"🔢 <b>季集：</b>{se_info}")
        lines.append(f"📊 <b>质量：</b>{resolution}")
        lines.append(f"👥 <b>组名：</b>{team}")
        # 影号：无 ID 时不显示空行
        if tmdb_id:
            lines.append(f"🆔 <b>影号：</b>{tmdb_id}")
        # 来源：与标题重复时省略
        if source_title and source_title != tmdb_title:
            lines.append(f"📋 <b>来源：</b>{source_title}")
        # 资源：与标题/来源重复时省略，避免同一串重复出现
        if raw_title and raw_title not in (tmdb_title, source_title):
            lines.append(f"\n📦 <b>资源：</b><code>{self._safe_html(raw_title)}</code>")
        return "\n".join(lines)

    def _render_sub_matched_aggregated(self, d: dict, episodes) -> str:
        """批量补全汇总排版：一条消息展示本次补全的全部集数。"""
        tmdb_title = d.get("tmdb_title", "")
        year = d.get("year", "")
        resolution = d.get("resolution", "") or "未知"
        team = d.get("team", "") or "未知"
        tmdb_id = d.get("tmdb_id")
        season = d.get("season", 1)

        ep_set = self._format_episode_set(season, episodes)
        total = len({int(e) for e in episodes if e is not None})

        lines = [f"🎯 <b>订阅补全：{tmdb_title}</b>\n"]
        name_line = f"🎬 <b>名称：</b>{tmdb_title} ({year})" if year else f"🎬 <b>名称：</b>{tmdb_title}"
        lines.append(name_line)
        lines.append(f"🔢 <b>季集：</b>{ep_set}")
        lines.append(f"📊 <b>质量：</b>{resolution}")
        lines.append(f"👥 <b>组名：</b>{team}")
        if tmdb_id:
            lines.append(f"🆔 <b>影号：</b>{tmdb_id}")
        lines.append(f"📦 <b>本次推送：</b>{total} 集")
        return "\n".join(lines)

    def _render_episode_aired(self, n: "Notification") -> str:
        d = n.data
        title = d.get("title", "")
        season_str = d.get("season_str", "")
        ep_str = d.get("ep_str", "")
        ep_title = d.get("ep_title", "")
        air_date = d.get("air_date", "")
        return (
            f"🎬 <b>新集播出提醒</b>\n\n"
            f"📺 <b>番剧：</b>{title}\n"
            f"🔢 <b>集数：</b>{season_str}{ep_str}\n"
            f"📝 <b>标题：</b>{ep_title}\n"
            f"📅 <b>日期：</b>{air_date}\n"
        )

    def _render_rule_matched(self, n: "Notification") -> str:
        d = n.data
        rule_name = d.get("rule_name", "")
        client_name = d.get("client_name", "默认客户端")
        title = d.get("title", "")
        return (
            f"⚡️ <b>规则命中下载</b>\n\n"
            f"📋 <b>规则：</b>{rule_name}\n"
            f"📥 <b>下载：</b>{client_name}\n\n"
            f"📦 <b>资源：</b><code>{title}</code>\n\n"
            f"─── 来自 下载规则 ───"
        )

    def _render_strm_task_finished(self, n: "Notification") -> str:
        d = n.data
        task_name = d.get("task_name", "")
        duration = d.get("duration", "未知")
        strm_c = d.get("strm_created", 0)
        strm_s = d.get("strm_skipped", 0)
        meta_c = d.get("meta_copied", 0)
        meta_s = d.get("meta_skipped", 0)
        deleted = d.get("deleted", 0)
        empty_dirs = d.get("empty_dirs_removed", 0)
        empty_dirs_line = f"📁 <b>清理空目录：</b>{empty_dirs}\n" if empty_dirs else ""
        source = d.get("source", "未知")
        return (
            f"🎬 <b>STRM 任务处理完成</b>\n\n"
            f"📌 <b>任务名称：</b>{task_name}\n"
            f"──────────────────\n"
            f"📄 <b>STRM 文件：</b>\n"
            f"   ├ ✅ 新增：{strm_c}\n"
            f"   └ ⏭️ 跳过：{strm_s}\n\n"
            f"🖼️ <b>元数据文件：</b>\n"
            f"   ├ ✅ 同步：{meta_c}\n"
            f"   └ ⏭️ 跳过：{meta_s}\n\n"
            f"🧹 <b>清理冗余：</b>{deleted}\n"
            f"{empty_dirs_line}"
            f"⏱️ <b>总计耗时：</b>{duration}\n"
            f"──────────────────\n"
            f"📁 <b>源径：</b><code>{source}</code>"
        )

    def _render_strm_link_created(self, n: "Notification") -> str:
        d = n.data
        task_name = d.get("task_name", "")
        file_name = d.get("file_name", "")
        return (
            f"🔗 <b>整理联动生成成功</b>\n\n"
            f"📌 <b>任务：</b>{task_name}\n"
            f"📄 <b>文件：</b>{file_name}\n"
        )

    def _render_strm_webhook(self, n: "Notification") -> str:
        d = n.data
        task_names = d.get("task_names", [])
        strm_files = d.get("strm_files", {})   # {folder: [files]}
        meta_files = d.get("meta_files", {})   # {folder: [files]}

        sections = ["<b>Webhook 联动:</b>\n"]
        if task_names:
            sections.append(f"📌 <b>涉及任务:</b> {', '.join(task_names)}\n")

        if strm_files:
            sections.append("🔗 <b>成功创建Strm文件</b>\n")
            for folder, files in strm_files.items():
                sections.append(f"--- 📁 <code>{folder}</code>")
                for i, f in enumerate(files):
                    char = "└──" if i == len(files) - 1 else "├──"
                    sections.append(f"     {char} {f}")
            sections.append("")

        if meta_files:
            sections.append("📋 <b>成功复制元数据</b>\n")
            for folder, files in meta_files.items():
                sections.append(f"--- 📁 <code>{folder}</code>")
                for i, f in enumerate(files):
                    char = "└──" if i == len(files) - 1 else "├──"
                    sections.append(f"     {char} {f}")
            sections.append("")

        sections.append("─── 来自 实时联动策略 ───")
        return "\n".join(sections)

    def _render_organize_complete(self, n: "Notification") -> str:
        d = n.data
        is_aggregated = d.get("is_aggregated", False)

        if is_aggregated:
            return self._render_organize_aggregated(d)
        return self._render_organize_single(d)

    def _render_organize_aggregated(self, d: dict) -> str:
        """聚合模式：同番剧多集入库合并显示。"""
        tmdb_title = d.get("title", "Unknown")
        year = d.get("year", "")
        season = d.get("season", 1)
        category = d.get("category", "未知")
        tmdb_id = d.get("tmdb_id")
        origin_country = d.get("origin_country", "") or "未知"
        resolution = d.get("resolution", "") or "未知"
        source = d.get("source", "") or "未知"
        platform = d.get("platform", "") or "未知"
        team = d.get("team", "") or "未知"
        episodes = d.get("episodes", [])

        # 构造集数信息
        s_str = f"S{season:02d}" if isinstance(season, int) else f"S{season}"
        # [Fix] 集数可能是字符串 (如空串""或合集"1-12")，排序和格式化前需统一为 int
        def _safe_ep_num(val):
            try:
                return int(val) if val is not None else 0
            except (ValueError, TypeError):
                return 0
        ep_nums = sorted([_safe_ep_num(e.get("episode", 0)) for e in episodes])

        # 判断是否连续：连续用 E01-E05 格式，不连续用 E01, E03, E05 格式
        if len(ep_nums) == 1:
            ep_display = f"E{ep_nums[0]:02d}"
        elif len(ep_nums) == ep_nums[-1] - ep_nums[0] + 1:
            # 连续
            ep_display = f"E{ep_nums[0]:02d}-E{ep_nums[-1]:02d}"
        else:
            # 不连续：逐个列出
            ep_display = ", ".join(f"E{n:02d}" for n in ep_nums)

        lines = [
            f"🎬 <b>{tmdb_title} ({year}) {s_str}{ep_display} 已入库</b>\n"
            f"📚 <b>类型：</b>{category}\n"
            f"🆔 <b>影号：</b>{self._id_text(d)}\n"
            f"🌍 <b>产地：</b>{origin_country}\n"
            f"📊 <b>质量：</b>{resolution}\n"
            f"💿 <b>介质：</b>{source}\n"
            f"📡 <b>平台：</b>{platform}\n"
            f"👥 <b>组名：</b>{team}\n"
            f"📦 <b>入库：</b>{len(episodes)} 集\n"
            f"──────────────────"
        ]

        # 逐集展示文件信息（按集数排序）
        sorted_eps = sorted(episodes, key=lambda e: _safe_ep_num(e.get("episode", 0)))
        for ep in sorted_eps:
            ep_num = _safe_ep_num(ep.get("episode", 0))
            ep_str = f"E{ep_num:02d}"
            file_size = ep.get("file_size", "未知")
            file_name = ep.get("filename", "")
            lines.append(f"\n🔢 <b>{ep_str}</b> 💾 {file_size}")
            lines.append(f"📄 <code>{file_name}</code>")

        return "\n".join(lines) + "\n\n─── 来自 整理任务 ───"

    def _render_organize_single(self, d: dict) -> str:
        """单集入库显示（电影 / 兼容旧格式）。"""
        tmdb_title = d.get("title", "Unknown")
        year = d.get("year", "")
        season = d.get("season", 1)
        episode = d.get("episode", 1)
        category = d.get("category", "未知")
        tmdb_id = d.get("tmdb_id")
        origin_country = d.get("origin_country", "") or "未知"
        resolution = d.get("resolution", "") or "未知"
        source = d.get("source", "") or "未知"
        platform = d.get("platform", "") or "未知"
        team = d.get("team", "") or "未知"
        file_size = d.get("file_size", "未知")
        duration = d.get("duration", "未知")
        file_name = d.get("filename", "Unknown")

        # 电影不显示 S/EXX
        is_movie = category in ("电影", "movie")
        if is_movie:
            se_info = ""
        else:
            se_info = self._se_info(season, episode, category)

        title_line = f"🎬 <b>{tmdb_title} ({year}) {se_info} 已入库</b>"
        # 去除 se_info 为空时多余的空格
        title_line = " ".join(title_line.split())

        return (
            f"{title_line}\n"
            f"📚 <b>类型：</b>{category}\n"
            f"🆔 <b>影号：</b>{self._id_text(d)}\n"
            f"🌍 <b>产地：</b>{origin_country}\n"
            f"📊 <b>质量：</b>{resolution}\n"
            f"💿 <b>介质：</b>{source}\n"
            f"📡 <b>平台：</b>{platform}\n"
            f"👥 <b>组名：</b>{team}\n"
            f"💾 <b>大小：</b>{file_size}\n"
            f"⏱️ <b>用时：</b>{duration}\n\n"
            f"📄 <b>原始：</b><code>{file_name}</code>\n\n"
            f"─── 来自 整理任务 ───"
        )

    def _render_organize_failed(self, n: "Notification") -> str:
        d = n.data
        file_name = d.get("file_name", "")
        file_path = d.get("file_path", "")
        error = d.get("error", "")
        return (
            f"🚨 <b>整理执行异常</b>\n\n"
            f"📄 <b>文件：</b><code>{file_name}</code>\n"
            f"❌ <b>错误：</b>{error}\n"
            f"📂 <b>路径：</b><code>{file_path}</code>\n\n"
            f"请检查识别结果或目标磁盘挂载状态。\n\n"
            f"─── 来自 整理任务 ───"
        )

    def _render_library_new(self, n: "Notification") -> str:
        d = n.data
        category = self._safe_html(d.get("category", ""))
        display_title = self._safe_html(d.get("display_title", ""))
        se_info = self._safe_html(d.get("se_info", ""))
        rating = d.get("rating")
        rating_str = self._safe_html(rating) if rating else "暂无"
        formatted_date = self._safe_html(d.get("formatted_date", "未知"))
        # 剧情简介可能来自 Bangumi（带 <br>），经 _safe_html 清洗为纯文本，
        # 避免 Telegram HTML 解析失败、回退纯文本后把标签原样露出。
        overview = self._safe_html(d.get("overview", "") or "暂无简介", limit=150)
        return (
            f"📺 <b>新入库 {category} {display_title} {se_info}</b>\n"
            f"⭐️ <b>评分：</b>{rating_str}/10\n"
            f"📚 <b>类型：</b>{category}\n"
            f"🕒 <b>时间：</b>{formatted_date}\n\n"
            f"📝 <b>剧情：</b>{overview}\n"
            f"─── 来自 Emby Webhook ───"
        )

    def _render_library_deleted(self, n: "Notification") -> str:
        d = n.data
        files = d.get("files", [])
        is_aggregated = d.get("is_aggregated", False)
        total_count = d.get("total_count", len(files))
        total_chunks = d.get("total_chunks", 1)
        chunk_index = d.get("chunk_index", 1)

        # 聚合模式：显示汇总信息
        if is_aggregated:
            header = f"🧹 <b>神医深度删除</b>\n"
            if total_chunks > 1:
                header += f"📊 共 {total_count} 个文件（第 {chunk_index}/{total_chunks} 批）\n\n"
            else:
                header += f"📊 共 {total_count} 个文件\n\n"
        else:
            header = "神医深度删除\n\n"

        msg = header
        for filename in files:
            msg += f"{filename}\n"
        msg += "\n─── 来自 Emby Webhook ───"
        return msg

    def _render_deep_delete_cd2(self, n: "Notification") -> str:
        d = n.data
        item_title = d.get("item_title", "未知")
        success = d.get("success", False)
        delete_mode = d.get("delete_mode", "files")
        permanently = d.get("permanently", False)
        deleted_count = d.get("deleted_count", 0)
        deleted_paths = d.get("deleted_paths", [])
        error_msg = d.get("error_msg", "")

        mode_text = {"files": "文件", "folder": "文件夹", "auto": "自动"}.get(delete_mode, delete_mode)
        action_text = "永久删除" if permanently else "删除到回收站"
        status_icon = "✅" if success else "❌"

        lines = [
            f"☁️ <b>CD2 联动删除{action_text}</b>\n",
            f"📦 <b>作品：</b>{item_title}",
            f"🎯 <b>删除模式：</b>{mode_text}",
            f"📊 <b>删除数量：</b>{deleted_count} 项",
        ]

        if success:
            lines.append(f"\n{status_icon} <b>结果：</b>{action_text}成功")
            if deleted_paths:
                lines.append("\n<b>删除路径：</b>")
                for p in deleted_paths[:8]:
                    lines.append(f"<code>{p}</code>")
                if len(deleted_paths) > 8:
                    lines.append(f"...共 {len(deleted_paths)} 项")
        else:
            lines.append(f"\n{status_icon} <b>结果：</b>{action_text}失败")
            if error_msg:
                lines.append(f"❌ <b>错误：</b>{error_msg}")

        lines.append("\n─── 来自神医深度删除联动 ───")
        return "\n".join(lines)

    def _render_client_error(self, n: "Notification") -> str:
        d = n.data
        resource_name = d.get("resource_name", "")
        client_name = d.get("client_name", "")
        final_error = d.get("final_error", "")
        return (
            f"⚠️ <b>下载任务执行异常</b>\n\n"
            f"📦 <b>资源：</b><code>{resource_name}</code>\n"
            f"📡 <b>客户端：</b>{client_name}\n"
            f"❌ <b>错误信息：</b>{final_error}"
        )

    def _render_torrent_download_failed(self, n: "Notification") -> str:
        d = n.data
        title = d.get("title", "")
        link = d.get("link", "")
        error = d.get("error", "")
        is_fallback = d.get("is_fallback", False)
        prefix = "🔄 " if is_fallback else ""
        link_short = f"{link[:80]}{'...' if len(link) > 80 else ''}"
        return (
            f"{prefix}❌ <b>种子下载失败</b>\n\n"
            f"📦 <b>资源：</b><code>{title}</code>\n"
            f"🔗 <b>链接：</b><code>{link_short}</code>\n"
            f"❌ <b>错误：</b>{error}"
        )

    def _render_client_push_failed(self, n: "Notification") -> str:
        d = n.data
        title = d.get("title", "")
        client_name = d.get("client_name", "")
        error = d.get("error", "")
        return (
            f"⚠️ <b>推送客户端失败</b>\n\n"
            f"📦 <b>资源：</b><code>{title}</code>\n"
            f"📡 <b>客户端：</b>{client_name}\n"
            f"❌ <b>错误：</b>{error}"
        )

    def _render_system_health(self, n: "Notification") -> str:
        d = n.data
        name = d.get("name", "")
        status = d.get("status", "")
        file_path = d.get("file_path", "")
        return (
            f"🚨 <b>系统健康告警</b>\n\n"
            f"📌 <b>项目：</b>{name}\n"
            f"❌ <b>状态：</b>{status}\n"
            f"📁 <b>路径：</b><code>{file_path}</code>\n\n"
            f"请检查硬盘挂载状态或下载客户端 Cookie 是否有效。"
        )

    def _render_calendar_daily(self, n: "Notification") -> str:
        d = n.data
        header = d.get("header", "")
        lines = d.get("lines", [])
        sections = [header]
        sections.extend(lines)
        sections.append("\n记得及时检查下载客户端状态哦~")
        return "\n".join(sections)

    def _render_daily_summary(self, n: "Notification") -> str:
        """每日番剧播出摘要。"""
        items = n.data.get("items", [])
        lines = ["📅 <b>今日番剧播出</b>\n"]
        for item in items:
            season = item.get("season")
            season_str = f"S{season:02d}" if season else ""
            ep_num = item.get("episode")
            ep_str = f"E{ep_num:02d}" if isinstance(ep_num, int) else f"E{ep_num}"
            lines.append(f"🎬 {item.get('title', '未知')} {season_str}{ep_str}")
            lines.append(f"   └ {item.get('ep_title', '')}\n")
        return "\n".join(lines)

    def _render_bgm_schedule_daily(self, n: "Notification") -> str:
        """番剧探索放送表每日推送。"""
        header = n.data.get("header", "")
        lines = n.data.get("lines", [])
        sections = [header]
        sections.extend(lines)
        return "\n".join(sections)

    def _render_system_startup(self, n: "Notification") -> str:
        d = n.data
        version = d.get("version", "unknown")
        start_time = d.get("start_time", "")
        hostname = d.get("hostname", "")
        python = d.get("python", "")
        modules = d.get("modules", [])          # [(icon, name, value, detail), ...]
        errors = d.get("errors", [])

        lines = []
        lines.append(f"🚀 <b>番剧管家已启动</b> <code>v{version}</code>")
        env_bits = []
        if python:
            env_bits.append(f"🐍 Python {python}")
        if hostname:
            env_bits.append(f"🖥 <code>{hostname}</code>")
        if env_bits:
            lines.append(" · ".join(env_bits))
        lines.append("━━━━━━━━━━━━━━━━━━━━")
        if start_time:
            lines.append(f"🕓 {start_time}")

        if modules:
            lines.append("")
            lines.append("📋 <b>服务状态</b>")
            for icon, name, value, detail in modules:
                lines.append(f"{icon} {name} — {value}{detail}")

        if errors:
            lines.append("")
            lines.append("⚠️ <b>启动警告</b>")
            for err in errors[:3]:
                lines.append(f"• {err}")

        lines.append("")
        lines.append("✅ <i>系统已就绪，等待任务调度…</i>")
        return "\n".join(lines)


# 全局共享渲染器实例（无状态，可安全共享）
renderer = NotificationRenderer()

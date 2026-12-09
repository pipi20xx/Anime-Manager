import httpx
import asyncio
import datetime
from typing import List, Optional, Dict, Any, Tuple
from config_manager import ConfigManager
from metadata.meta_cache import MetaCacheManager
from .cache_layer import cached_fetch, UpstreamError
from recognition_engine.bgm_matcher.logic import BangumiMatcher
from recognition_engine.tmdb_matcher.logic import TMDBMatcher
from logger import log_audit
from ..tmdb.client import TMDBProvider as TMDBClient

class BangumiProvider:
    """
    Bangumi 统一数据中心 (L2)
    收拢识别引擎与路由器共用的 IO 逻辑。
    """
    BASE_URL = "https://api.bgm.tv"

    @staticmethod
    def _get_headers():
        token = ConfigManager.get_config().get("bangumi_token")
        h = {"User-Agent": "ANIME-Pro-Matcher/2.0"}
        if token: h["Authorization"] = f"Bearer {token}"
        return h

    @staticmethod
    async def _fetch(method: str, url: str, logs: Any = None, params: dict = None, json: dict = None, raise_on_error: bool = False) -> Optional[Any]:
        """
        统一的底层 HTTP 请求。
        :param raise_on_error: True 时，服务级故障（网络/超时/5xx/429）抛 UpstreamError，
                               供缓存层触发熔断与降级；False 时一律返回 None（保持旧行为）。
                               404 等"条目不存在"始终返回 None，不算服务故障。
        """
        def _log(msg):
            if hasattr(logs, "log"): logs.log(msg)
            elif isinstance(logs, list): logs.append(msg)

        proxy = ConfigManager.get_proxy("bangumi")
        
        # 日志参数拼接
        query_str = f"?{'&'.join([f'{k}={v}' for k, v in params.items()])}" if params else ""
        payload_str = f" | Body: {json}" if json else ""
        _log(f"┃ [BGM] ☁️ {method} {url}{query_str}{payload_str}")

        if proxy:
            _log(f"┃ [Proxy] 🛡️ 启用代理加速")
            log_audit("BGM", "请求", f"{method} {url.replace(BangumiProvider.BASE_URL, '')}{query_str} [代理: {proxy}]")
        else:
            log_audit("BGM", "请求", f"{method} {url.replace(BangumiProvider.BASE_URL, '')}{query_str} [直连]")

        async with httpx.AsyncClient(timeout=10, proxy=proxy) as client:
            try:
                if method == "GET":
                    resp = await client.get(url, headers=BangumiProvider._get_headers(), params=params)
                else:
                    resp = await client.post(url, headers=BangumiProvider._get_headers(), json=json)
                
                if resp.status_code == 200: return resp.json()
                _log(f"┃   ❌ BGM HTTP {resp.status_code}")
                # 5xx / 429 视为服务级故障；其余非 200（如 404）当作"条目不存在"软失败
                if raise_on_error and (resp.status_code == 429 or resp.status_code >= 500):
                    raise UpstreamError(status=resp.status_code, reason=f"HTTP {resp.status_code}")
            except UpstreamError:
                raise
            except Exception as e:
                _log(f"┃   ❌ BGM Network Error: {e}")
                if raise_on_error:
                    raise UpstreamError(reason=str(e))
        return None

    @staticmethod
    def _proxy_img(url: str, size: str = "") -> str:
        """
        将 Bangumi 图片链接转换为本地代理链接
        size: 可选，强制替换图片尺寸路径段
              "large" → /pic/*/l/
              "common" → /pic/*/c/
              "small" → /pic/*/s/
              "grid" → /pic/*/g/  (默认缩略图)
              "" → 不替换，保持原始尺寸
        """
        if not url: return ""
        # 强制 HTTPS
        if url.startswith("http:"): 
            url = url.replace("http:", "https:")
        
        # 已经是本地代理或相对路径则不处理
        if url.startswith("/"): return url

        # 强制替换尺寸路径段：/pic/(poster|crt|cover)/g/ → /pic/{type}/l/
        if size:
            import re
            url = re.sub(r'/pic/(poster|crt|cover)/[lgscm]/', f'/pic/\\1/{size[0].lower()}/', url)
        
        # 编码 URL 参数
        from urllib.parse import quote
        return f"/api/system/bgm_img?url={quote(url)}"

    @staticmethod
    async def _fetch_subject_raw(subject_id: int, logs: Any = None, strict: bool = False) -> Optional[Dict]:
        """
        [统一入口] 获取 /v0/subjects/{subject_id} 的原始响应。
        所有请求该 API 的地方都应走这里，统一处理完结番剧长缓存。

        策略:
          1. 查 bangumi_data_item.end 判断是否已完结超过 30 天
          2. 若长完结 → 查 bangumi_raw_cache.subject_data
             - 命中: 直接返回 (永久缓存，不再请求 API)
             - 未命中: 请求官方 API，并写入 bangumi_raw_cache
          3. 未完结 / 无 end → 正常请求官方 API
        """
        def _log(msg):
            if hasattr(logs, "log"): logs.log(msg)
            elif isinstance(logs, list): logs.append(msg)

        from .service import bangumi_data_service

        if await bangumi_data_service.is_long_ended(subject_id):
            raw_cache = await bangumi_data_service.get_raw_cache(subject_id)
            if raw_cache and raw_cache.subject_data:
                _log(f"┃ [BGM] 🗄️ 完结番剧长缓存命中 (Subject ID:{subject_id})")
                log_audit("BGM", "缓存", f"Subject ID:{subject_id} 长缓存命中（完结番剧）")
                return raw_cache.subject_data

            data = await BangumiProvider._fetch(
                "GET", f"{BangumiProvider.BASE_URL}/v0/subjects/{subject_id}", logs=logs, raise_on_error=strict
            )
            if data:
                await bangumi_data_service.save_raw_cache(subject_id, subject_data=data)
            return data

        return await BangumiProvider._fetch(
            "GET", f"{BangumiProvider.BASE_URL}/v0/subjects/{subject_id}", logs=logs, raise_on_error=strict
        )

    @staticmethod
    async def _fetch_episodes_raw(subject_id: int, logs: Any = None, episode_type: int = 0, strict: bool = False) -> Optional[Dict]:
        """
        [统一入口] 获取 /v0/episodes 的原始响应。
        所有请求该 API 的地方都应走这里，统一处理完结番剧长缓存。
        缓存策略与 _fetch_subject_raw 一致。
        """
        def _log(msg):
            if hasattr(logs, "log"): logs.log(msg)
            elif isinstance(logs, list): logs.append(msg)

        from .service import bangumi_data_service

        params = {"subject_id": subject_id, "type": episode_type, "limit": 100, "offset": 0}

        if await bangumi_data_service.is_long_ended(subject_id):
            raw_cache = await bangumi_data_service.get_raw_cache(subject_id)
            if raw_cache and raw_cache.episodes_data:
                _log(f"┃ [BGM] 🗄️ 完结番剧长缓存命中 (Episodes ID:{subject_id})")
                log_audit("BGM", "缓存", f"Episodes ID:{subject_id} 长缓存命中（完结番剧）")
                return raw_cache.episodes_data

            data = await BangumiProvider._fetch(
                "GET", f"{BangumiProvider.BASE_URL}/v0/episodes", logs=logs, params=params, raise_on_error=strict
            )
            if data:
                await bangumi_data_service.save_raw_cache(subject_id, episodes_data=data)
            return data

        return await BangumiProvider._fetch(
            "GET", f"{BangumiProvider.BASE_URL}/v0/episodes", logs=logs, params=params, raise_on_error=strict
        )

    @staticmethod
    async def _fetch_characters_raw(subject_id: int, logs: Any = None, strict: bool = False) -> Optional[Dict]:
        """
        [统一入口] 获取 /v0/subjects/{subject_id}/characters 的原始响应。
        所有请求该 API 的地方都应走这里，统一处理完结番剧长缓存。
        缓存策略与 _fetch_subject_raw / _fetch_episodes_raw 一致。
        """
        def _log(msg):
            if hasattr(logs, "log"): logs.log(msg)
            elif isinstance(logs, list): logs.append(msg)

        from .service import bangumi_data_service

        if await bangumi_data_service.is_long_ended(subject_id):
            raw_cache = await bangumi_data_service.get_raw_cache(subject_id)
            if raw_cache and raw_cache.characters_data:
                _log(f"┃ [BGM] 🗄️ 完结番剧长缓存命中 (Characters ID:{subject_id})")
                log_audit("BGM", "缓存", f"Characters ID:{subject_id} 长缓存命中（完结番剧）")
                return raw_cache.characters_data

            data = await BangumiProvider._fetch(
                "GET", f"{BangumiProvider.BASE_URL}/v0/subjects/{subject_id}/characters", logs=logs, raise_on_error=strict
            )
            if data:
                await bangumi_data_service.save_raw_cache(subject_id, characters_data=data)
            return data

        return await BangumiProvider._fetch(
            "GET", f"{BangumiProvider.BASE_URL}/v0/subjects/{subject_id}/characters", logs=logs, raise_on_error=strict
        )

    @staticmethod
    async def _discover_load(params: Dict[str, Any], logs: Any, page: int, limit: int) -> Optional[Dict]:
        """
        discover 的实际取数 + 加工 loader（供 cache_layer 调用）。
        Hybrid Mode:
        - 无筛选/纯浏览: 使用 GET /v0/subjects (支持精准 Rank/Date 排序)
        - 有筛选: 使用 POST /v0/search/subjects (支持多维过滤)
        """
        # 1. 检测是否有“高级筛选” (API v0 subjects 仅支持 type/sort/limit/offset)
        has_complex_filters = False
        complex_keys = ["with_genres", "subtype", "source", "region", "audience", "year", "rank_range", "keyword"]
        for k in complex_keys:
            if params.get(k):
                has_complex_filters = True
                break

        offset = (page - 1) * limit
        sort_by = params.get("sort_by")

        # === 模式 A: 纯浏览 (GET /v0/subjects) ===
        if not has_complex_filters:
            # 排序映射 (Subject Endpoint)
            # match -> date (Newest)
            # popularity.desc -> rank (Top Rated)
            sort_val = "rank"
            if sort_by == "match": sort_val = "date"
            elif sort_by == "popularity.desc": sort_val = "rank"
            
            browse_params = {
                "type": 2, # Anime
                "sort": sort_val,
                "limit": limit,
                "offset": offset
            }
            
            url = f"{BangumiProvider.BASE_URL}/v0/subjects"
            if logs: print(f"BGM Browse: {url} params={browse_params}")
            
            data = await BangumiProvider._fetch("GET", url, logs=logs, params=browse_params, raise_on_error=True)
            
        # === 模式 B: 高级搜索 (POST /v0/search/subjects) ===
        else:
            # 排序映射 (Search Endpoint)
            # match -> match (Default)
            # popularity.desc -> heat (Trending)
            # rank -> rank (虽然叫rank但在search里表现不同)
            sort_map = {
                "match": "match",
                "popularity.desc": "heat", 
                "vote_average.desc": "score", 
                "rank.asc": "rank"
            }
            sort_val = sort_map.get(sort_by, "match")
            
            filters = {
                "type": [2], 
                "nsfw": True
            }
            
            # 排名范围
            rank_range = params.get("rank_range")
            if rank_range and "-" in rank_range:
                try:
                    start, end = rank_range.split("-")
                    filters["rank"] = [f">={start.strip()}", f"<={end.strip()}"]
                except: pass

            # 标签聚合
            tags = []
            if params.get("with_genres"): tags.append(params.get("with_genres"))
            if params.get("subtype"): tags.append(params.get("subtype"))
            if params.get("source"): tags.append(params.get("source"))
            if params.get("region"): tags.append(params.get("region"))
            if params.get("audience"): tags.append(params.get("audience"))
            if tags: filters["tag"] = tags

            # 年份
            if params.get("year"):
                y = params.get("year")
                if y == "1980s": filters["air_date"] = ["<=1989-12-31"]
                else: filters["air_date"] = [f">={y}-01-01", f"<={y}-12-31"]

            payload = {
                "keyword": params.get("keyword", ""), 
                "sort": sort_val,
                "filter": filters
            }
            
            url = f"{BangumiProvider.BASE_URL}/v0/search/subjects?limit={limit}&offset={offset}"
            if logs: print(f"BGM Search: {url} payload={payload}")
            
            data = await BangumiProvider._fetch("POST", url, logs=logs, json=payload, raise_on_error=True)

        # === 通用结果处理 ===
        if data is None:
            return None

        results = []
        total = 0
        if data:
            total = data.get("total", 0)
            items = data.get("data", [])

            # 批量查询播出时间
            all_bgm_ids = [i.get("id") for i in items if i.get("id")]
            from .service import bangumi_data_service
            broadcast_map = await bangumi_data_service.get_broadcast_times(all_bgm_ids)

            for item in items:
                images = item.get("images") or {}
                raw_poster = images.get("large") or images.get("common") or ""
                poster = BangumiProvider._proxy_img(raw_poster)

                # Robust score extraction (Search returns flat 'score', Browse returns 'rating' object)
                score = item.get("score")
                if score is None:
                    score = item.get("rating", {}).get("score")

                bgm_id = item.get("id")
                results.append({
                    "id": bgm_id,
                    "title": item.get("name_cn") or item.get("name"),
                    "original_title": item.get("name"),
                    "overview": item.get("summary") or "",
                    "poster_path": poster,
                    "backdrop_path": poster,
                    "vote_average": score or 0,
                    "release_date": item.get("date"),
                    "first_air_date": item.get("date"),
                    "media_type": "tv",
                    "source": "bangumi",
                    "platform": item.get("platform") or "",
                    "broadcast_time": broadcast_map.get(bgm_id) if bgm_id else None
                })

        final_result = {
            "results": results,
            "total_pages": (total + limit - 1) // limit,
            "total_results": total
        }
        return final_result

    @staticmethod
    async def discover(params: Dict[str, Any], logs: Any = None) -> Dict:
        """
        Bangumi 发现/搜索接口 (模拟 Discover)。统一走 cache_layer：
        第一页 24h / 其余 6h 新鲜期 + 陈旧降级 + 熔断退避 + 后台刷新。
        """
        import hashlib
        import json

        cache_params = {k: v for k, v in params.items() if v is not None}
        param_hash = hashlib.md5(json.dumps(cache_params, sort_keys=True).encode()).hexdigest()
        cache_key = f"bangumi:discover:{param_hash}"

        page = int(params.get("page", 1))
        limit = 50
        cache_hours = 24 if page == 1 else 6

        res = await cached_fetch(
            key=cache_key,
            loader=lambda: BangumiProvider._discover_load(params, logs, page, limit),
            ttl_hours=cache_hours,
            tag="discover",
            logs=logs,
        )
        return res if res is not None else {"results": [], "total_pages": 0, "total_results": 0}

    @staticmethod
    async def get_calendar(logs: Any = None) -> Dict:
        """
        获取每日放送表 (带缓存)
        数据来源：BGM 官方 /calendar API，按周一到周日分组。
        统一走 cache_layer：24h 新鲜 + 陈旧降级 + 熔断退避 + 后台刷新。
        """
        cache_key = "bangumi:calendar"

        def _decorate(c) -> None:
            # 每次请求按"今天"重算 is_today（缓存里的日期是旧的）
            today_idx = datetime.datetime.today().weekday() + 1
            for day in c.get("data", []):
                day["is_today"] = day.get("weekday", {}).get("id") == today_idx

        async def _load() -> Optional[Dict]:
            data = await BangumiProvider._fetch(
                "GET", f"{BangumiProvider.BASE_URL}/calendar", logs=logs, raise_on_error=True
            )
            if not data:
                return None

            # 批量查询播出时间（基于 bangumi_data_item 表，按 TZ 环境变量转换）
            all_bgm_ids = []
            for day_item in data:
                for i in day_item.get('items', []):
                    if i.get('id'):
                        all_bgm_ids.append(i['id'])
            from .service import bangumi_data_service
            broadcast_map = await bangumi_data_service.get_broadcast_times(all_bgm_ids)

            today_idx = datetime.datetime.today().weekday() + 1
            result = []
            for day_item in data:
                weekday_obj = day_item.get('weekday', {})
                items = day_item.get('items', [])
                norm_items = []
                for i in items:
                    images = i.get('images') or {}
                    raw_img = images.get('large') or images.get('common') or images.get('medium') or ''
                    img_url = BangumiProvider._proxy_img(raw_img)

                    bgm_id = i.get('id')
                    norm_items.append({
                        "id": bgm_id,
                        "title": i.get('name_cn') or i.get('name'),
                        "original_title": i.get('name'),
                        "image": img_url,
                        "rating": i.get('rating', {}).get('score'),
                        "broadcast_time": broadcast_map.get(bgm_id) if bgm_id else None
                    })
                result.append({
                    "weekday": weekday_obj,
                    "is_today": weekday_obj.get('id') == today_idx,
                    "items": norm_items
                })

            return {"status": "success", "data": result}

        res = await cached_fetch(
            key=cache_key,
            loader=_load,
            ttl_hours=24,
            tag="calendar",
            logs=logs,
            on_hit=_decorate,
        )
        return res if res is not None else {"data": []}

    @staticmethod
    async def get_seasonal_anime(year: int, season: str, logs: Any = None) -> Dict:
        """
        基于本地 bangumi_data_item 表，按季度返回该季番剧列表。
        - quarter: WINTER(1-3月) / SPRING(4-6月) / SUMMER(7-9月) / FALL(10-12月)
        - 不按 media_type 过滤（TV/OVA/Web/剧场版等均包含）
        - 筛选依据：优先使用 broadcast 字段，fallback 到 begin 字段，
          年月落在该季度月份范围内
        - 海报/评分/集数/标签按需从 subject 详情补全（有 7 天缓存）
        - 结果按开播日期升序排序
        """
        import datetime as _dt
        import asyncio
        from .service import bangumi_data_service

        season = (season or "").upper()
        season_month_map = {
            "WINTER": (1, 2, 3),
            "SPRING": (4, 5, 6),
            "SUMMER": (7, 8, 9),
            "FALL": (10, 11, 12),
        }
        months = season_month_map.get(season)
        if not months:
            return {"status": "error", "message": f"未知季度: {season}", "data": []}

        # v2: 不再按 media_type 过滤，升级 key 使旧结果缓存立即失效
        cache_key = f"bangumi:seasonal:v2:{year}:{season}"
        cached = await MetaCacheManager.get_discover_cache(cache_key)
        if cached:
            return cached

        # 1. 查询本季番剧：broadcast 或 begin 任一非空
        from database import db
        from models import BangumiDataItem
        from sqlmodel import select
        from sqlalchemy import or_

        try:
            async with db.session_scope():
                stmt = select(BangumiDataItem).where(
                    or_(BangumiDataItem.broadcast != None, BangumiDataItem.begin != None),
                )
                result = await db.session.execute(stmt)
                rows = result.scalars().all()
        except Exception as e:
            if logs:
                _l = logs.log if hasattr(logs, "log") else (lambda m: logs.append(m) if isinstance(logs, list) else None)
                _l(f"┃ [BGM] ⚠️ 查询 seasonal 番剧失败: {e}")
            return {"status": "error", "message": str(e), "data": []}

        # 2. 按 broadcast（fallback begin）日期过滤到指定季度
        season_items: List[Dict] = []
        for row in rows:
            info = bangumi_data_service._parse_broadcast_info(row.broadcast, row.begin, row.end)
            # 优先 broadcast，fallback 到 begin
            raw_date = row.broadcast or row.begin
            if not raw_date:
                continue
            try:
                dt_str = str(raw_date).strip()
                if dt_str.startswith("R/"):
                    dt_str = dt_str[2:].split("/")[0]
                if dt_str.endswith("Z"):
                    dt_str = dt_str[:-1] + "+00:00"
                air_dt = datetime.datetime.fromisoformat(dt_str)
                if air_dt.tzinfo is None:
                    air_dt = air_dt.replace(tzinfo=_dt.timezone.utc)
                # 转换为 TZ 环境变量指定的本地时区，避免季度归属错位
                # （如日本 07-01 00:30 播出 → UTC 06-30 16:30，不转会被误判为春季）
                import os as _os
                try:
                    from zoneinfo import ZoneInfo as _ZI
                except ImportError:
                    _ZI = None
                _tz_name = _os.environ.get("TZ", "Asia/Shanghai")
                _tz = _ZI(_tz_name) if _ZI else _dt.timezone(_dt.timedelta(hours=8))
                local_dt = air_dt.astimezone(_tz)
                if local_dt.year != year or local_dt.month not in months:
                    continue
            except Exception:
                continue

            season_items.append({
                "id": row.bgm_id,
                "title": row.title_cn or row.title,
                "original_title": row.title,
                "begin": row.begin,
                "end": row.end,
                "broadcast": row.broadcast,
                "broadcast_time": info["time_str"],
                "is_ended": info["is_ended"],
                "air_date": local_dt.strftime("%Y-%m-%d"),
                "air_timestamp": local_dt.timestamp(),
            })

        # 3. 并发补全海报、评分、集数、标签（带 7 天缓存）
        bgm_ids = [it["id"] for it in season_items]
        if bgm_ids:
            semaphore = asyncio.Semaphore(5)

            async def fetch_detail(bgm_id: int):
                async with semaphore:
                    try:
                        for _ in range(2):
                            detail = await BangumiProvider.get_subject_details(bgm_id, logs=logs)
                            if detail:
                                return bgm_id, detail
                            await asyncio.sleep(1)
                    except Exception:
                        pass
                    return bgm_id, None

            detail_results = await asyncio.gather(*[fetch_detail(bid) for bid in bgm_ids])
            detail_map = {bid: detail for bid, detail in detail_results}

            for it in season_items:
                detail = detail_map.get(it["id"])
                if detail:
                    it["image"] = detail.get("poster_path")
                    it["rating"] = detail.get("vote_average")
                    it["total_episodes"] = detail.get("total_episodes")
                    it["tags"] = detail.get("tags") or []
                    it["genres"] = detail.get("genres") or []
                    it["platform"] = detail.get("platform") or ""
                    if detail.get("title"):
                        it["title"] = detail["title"]
                    if detail.get("original_title"):
                        it["original_title"] = detail["original_title"]
                else:
                    it["image"] = None
                    it["rating"] = None
                    it["total_episodes"] = 0
                    it["tags"] = []
                    it["genres"] = []
                    it["platform"] = ""

        # 4. 按开播日期升序排序
        season_items.sort(key=lambda it: it.get("air_timestamp") or 0)

        # 5. 计算季度元数据
        season_cn_map = {"WINTER": "冬季", "SPRING": "春季", "SUMMER": "夏季", "FALL": "秋季"}
        resp_data = {
            "status": "success",
            "year": year,
            "season": season,
            "season_cn": season_cn_map.get(season, season),
            "count": len(season_items),
            "data": season_items,
        }
        await MetaCacheManager.set_discover_cache(cache_key, resp_data, expire_hours=24)
        return resp_data

    @staticmethod
    async def get_calendar_from_local(logs: Any = None) -> Dict:
        """
        基于 bangumi_data_item 表生成本地日历（不调用 BGM /calendar API）。
        - 查询所有 TV 类型且有 broadcast/begin 的番剧
        - 过滤已完结（end < 今天）的番剧，仍保留在分组中以 END 标签展示
        - 按今天起未来7天的星期分组
        - 对每个 bgm_id 按需查 subject 详情获取海报和评分（有7天缓存）
        - 每项附带 episode / total_episodes：按「首播日期 + 周更」推算该天播的是第几集
        """
        import datetime as _dt
        import os
        from .service import bangumi_data_service

        # v2: item 增加 episode / total_episodes（按首播日期推算第几集），旧缓存结构不兼容
        cache_key = "bangumi:calendar_local:v2"
        cached = await MetaCacheManager.get_discover_cache(cache_key)
        if cached:
            today_iso = _dt.date.today().isoformat()
            for day in cached.get("data", []):
                day["is_today"] = day["date"] == today_iso
                day["day_offset"] = (_dt.date.fromisoformat(day["date"]) - _dt.date.today()).days
                day["label"] = "今天" if day["day_offset"] == 0 else ("明天" if day["day_offset"] == 1 else "")

            # 补救：对 image 为空的 item 重新拉一次 subject 详情
            # （详情页可能已经请求成功并填充了 bangumi_raw_cache/discover_cache，这里命中很快）
            missing_ids: List[int] = []
            for day in cached.get("data", []):
                for item in day.get("items", []):
                    if not item.get("image"):
                        missing_ids.append(item["id"])

            if missing_ids:
                semaphore = asyncio.Semaphore(5)

                async def _refetch(bgm_id: int):
                    async with semaphore:
                        try:
                            return bgm_id, await BangumiProvider.get_subject_details(bgm_id, logs=logs)
                        except Exception:
                            return bgm_id, None

                refetch_results = await asyncio.gather(*[_refetch(bid) for bid in missing_ids])
                refetch_map = {bid: detail for bid, detail in refetch_results if detail}

                if refetch_map:
                    for day in cached.get("data", []):
                        for item in day.get("items", []):
                            if not item.get("image"):
                                detail = refetch_map.get(item["id"])
                                if detail:
                                    item["image"] = detail.get("poster_path")
                                    item["rating"] = detail.get("vote_average") or item.get("rating")
                                    if detail.get("platform"):
                                        item["platform"] = detail["platform"]
                                    if detail.get("title"):
                                        item["title"] = detail["title"]
                                    if detail.get("original_title"):
                                        item["original_title"] = detail["original_title"]
                    # 有补全才回写缓存，避免下次还重复拉
                    await MetaCacheManager.set_discover_cache(cache_key, cached, expire_hours=24)

            return cached

        # 1. 从 bangumi_data_item 表查所有 TV 番剧
        from database import db
        from models import BangumiDataItem
        from sqlmodel import select
        try:
            async with db.session_scope():
                stmt = select(BangumiDataItem).where(
                    BangumiDataItem.media_type == "tv"
                )
                result = await db.session.execute(stmt)
                rows = result.scalars().all()
        except Exception as e:
            if logs:
                _l = logs.log if hasattr(logs, "log") else (lambda m: logs.append(m) if isinstance(logs, list) else None)
                _l(f"┃ [BGM] ⚠️ 查询 bangumi_data_item 失败: {e}")
            return {"data": []}

        # 2. 计算每部番剧的播出星期（1-7）和播出时间字符串
        weekday_to_items: Dict[int, List[Dict]] = {i: [] for i in range(1, 8)}
        bgm_ids_need_details: List[int] = []
        # bgm_id -> { first_date: 首播日期, total_eps: 总集数 }，用于按天推算「第几集」
        item_meta: Dict[int, Dict[str, Any]] = {}

        for row in rows:
            info = bangumi_data_service._parse_broadcast_info(row.broadcast, row.begin, row.end)
            # 跳过已完结番剧（每日放送只展示在播/未播出的）
            if info["is_ended"]:
                continue
            weekday = info["weekday"]
            if weekday is None or not (1 <= weekday <= 7):
                continue

            # 总集数优先取 bangumi-data 的 eps（本地表里就有，不用额外请求）
            total_eps: Optional[int] = None
            raw = row.raw_data
            if isinstance(raw, dict):
                raw_eps = raw.get("eps")
                if isinstance(raw_eps, int) and raw_eps > 0:
                    total_eps = raw_eps

            item_meta[row.bgm_id] = {
                "first_date": info.get("first_date"),
                "total_eps": total_eps,
            }

            bgm_ids_need_details.append(row.bgm_id)
            weekday_to_items[weekday].append({
                "id": row.bgm_id,
                "title": row.title_cn or row.title,
                "original_title": row.title,
                "broadcast_time": info["time_str"]
            })

        # 3. 批量获取海报和评分（按需查 subject 详情，有7天缓存）
        if bgm_ids_need_details:
            # 并发查询，限制并发数
            semaphore = asyncio.Semaphore(5)

            async def fetch_detail(bgm_id: int):
                async with semaphore:
                    for attempt in range(2):  # 最多重试 1 次
                        try:
                            detail = await BangumiProvider.get_subject_details(bgm_id, logs=logs)
                            if detail:
                                return bgm_id, detail
                            if attempt == 0:
                                await asyncio.sleep(1)  # 等 1 秒后重试
                        except Exception:
                            if attempt == 0:
                                await asyncio.sleep(1)
                    return bgm_id, None

            detail_results = await asyncio.gather(*[fetch_detail(bid) for bid in bgm_ids_need_details])
            detail_map = {bid: detail for bid, detail in detail_results}

            for weekday, items in weekday_to_items.items():
                for item in items:
                    detail = detail_map.get(item["id"])
                    if detail:
                        item["image"] = detail.get("poster_path")
                        item["rating"] = detail.get("vote_average")
                        item["platform"] = detail.get("platform") or ""
                        # 用 BGM API 返回的 name_cn / name 覆盖本地表标题
                        if detail.get("title"):
                            item["title"] = detail["title"]
                        if detail.get("original_title"):
                            item["original_title"] = detail["original_title"]
                    else:
                        item["image"] = None
                        item["rating"] = None
                        item["platform"] = ""

        # 4. 按「今天起未来7天」生成日期分组
        today = _dt.date.today()
        weekday_cn_list = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
        result = []
        for offset in range(7):
            day_date = today + _dt.timedelta(days=offset)
            weekday = day_date.isoweekday()
            items = weekday_to_items.get(weekday, [])

            # 这一天播的是第几集（首播日期 + 周更推算）。
            # 7 天窗口内每个星期只出现一次，所以同一部番剧只会被算一次。
            for it in items:
                meta = item_meta.get(it["id"]) or {}
                it["episode"] = bangumi_data_service.estimate_episode(
                    meta.get("first_date"), day_date, meta.get("total_eps")
                )
                it["total_episodes"] = meta.get("total_eps")

            label = "今天" if offset == 0 else ("明天" if offset == 1 else "")
            result.append({
                "date": day_date.isoformat(),
                "weekday": {"id": weekday, "cn": weekday_cn_list[weekday - 1]},
                "weekday_cn": weekday_cn_list[weekday - 1],
                "is_today": offset == 0,
                "day_offset": offset,
                "label": label,
                "count": len(items),
                "items": items
            })

        resp_data = {"status": "success", "data": result}
        await MetaCacheManager.set_discover_cache(cache_key, resp_data, expire_hours=24)
        return resp_data

    @staticmethod
    async def get_subject_details(subject_id: int, logs: Any = None, include_cast: bool = False) -> Optional[Dict]:
        """
        获取条目详细元数据 (带缓存)
        :param include_cast: 是否包含演职员/角色信息 (识别阶段可设为 False 以优化性能)
        统一走 cache_layer：7 天新鲜 + 陈旧降级 + 熔断退避 + 后台刷新。
        """
        def _log(msg):
            if hasattr(logs, "log"): logs.log(msg)
            elif isinstance(logs, list): logs.append(msg)

        async def _load() -> Optional[Dict]:
            # 统一入口：内部管理 bangumi_raw_cache (永久，完结番) + 官方 API
            data = await BangumiProvider._fetch_subject_raw(subject_id, logs=logs, strict=True)
            if not data:
                return None

            # 2. 角色 (声优) - 按需抓取 (走统一入口，享用完结番剧长缓存)
            cast = []
            if include_cast:
                characters = await BangumiProvider._fetch_characters_raw(subject_id, logs=logs) or []
                for char in characters[:12]:
                    actors = char.get("actors", [])
                    cast.append({
                        "character": char.get("name"),
                        "actor": actors[0].get("name") if actors else "未知",
                        "image": BangumiProvider._proxy_img(char.get("images", {}).get("large") or char.get("images", {}).get("common") or char.get("images", {}).get("grid") or "", size="large")
                    })

            # 3. 标签与图片处理
            meta_tags = []
            platform = data.get("platform")
            if platform: meta_tags.append(platform)
            infobox = data.get("infobox", [])
            for info in infobox:
                if info.get("key") in ["地区", "产地", "放送星期"]:
                    val = info.get("value")
                    if isinstance(val, str): meta_tags.append(val)
                    elif isinstance(val, list): meta_tags.extend([v.get("v") for v in val if v.get("v")])

            user_tags = [t.get("name") for t in data.get("tags", [])]
            images = data.get("images", {})
            raw_poster = images.get("large") or images.get("common") or ""
            poster = BangumiProvider._proxy_img(raw_poster)

            return {
                "id": data.get("id"),
                "title": data.get("name_cn") or data.get("name"),
                "original_title": data.get("name"),
                "overview": data.get("summary"),
                "poster_path": poster,
                "backdrop_path": poster,
                "vote_average": data.get("rating", {}).get("score", 0),
                "release_date": data.get("date"),
                "total_episodes": data.get("total_episodes") or 0,
                "genres": meta_tags,
                "tags": user_tags,
                "cast": cast,
                "source": "bangumi",
                "platform": platform
            }

        def _accept(c) -> bool:
            # 缓存里没有 cast 而本次要求 include_cast → 视为不可用，需要重新拉
            return (not include_cast) or bool(c.get("cast"))

        def _on_hit(c) -> None:
            _log(f"┃ [BGM] ⚡️ 本地数据库命中 (ID:{subject_id})")

        return await cached_fetch(
            key=f"bangumi:detail:{subject_id}",
            loader=_load,
            ttl_hours=24 * 7,
            tag=f"detail:{subject_id}",
            logs=logs,
            accept=_accept,
            on_hit=_on_hit,
        )

    @staticmethod
    async def get_subject_aliases(subject_id: int, logs: Any = None) -> List[str]:
        """
        获取条目 infobox 里的「别名」列表（罗马音/汉字/英文/中文等）。
        用于跨文字桥接：文件名是罗马音时，用别名的汉字名去撞 TMDB 季名。
        """
        data = await BangumiProvider._fetch_subject_raw(subject_id, logs=logs)
        if not data:
            return []
        aliases: List[str] = []
        for box in data.get("infobox", []) or []:
            if not isinstance(box, dict) or box.get("key") != "别名":
                continue
            for item in box.get("value", []) or []:
                if isinstance(item, dict) and item.get("v"):
                    v = str(item["v"]).strip()
                    if v:
                        aliases.append(v)
        return list(dict.fromkeys(aliases))

    @staticmethod
    async def get_episodes(subject_id: int, logs: Any = None, episode_type: int = 0) -> Optional[Dict]:
        """
        获取条目的章节列表 (GET /v0/episodes)
        :param episode_type: 0=全部, 1=正片, 2=特别篇, 3=OP, 4=ED, 6=预告
        统一走 cache_layer：7 天新鲜期 + 陈旧降级 + 熔断退避 + 后台刷新。
        内部统一入口 _fetch_episodes_raw 仍管理 bangumi_raw_cache（完结番永久）。
        """
        async def _load() -> Optional[Dict]:
            try:
                return await BangumiProvider._fetch_episodes_raw(
                    subject_id, logs=logs, episode_type=episode_type, strict=True
                )
            except UpstreamError:
                raise
            except Exception as e:
                raise UpstreamError(reason=str(e))

        return await cached_fetch(
            key=f"bangumi:episodes:{subject_id}:{episode_type}",
            loader=_load,
            ttl_hours=24 * 7,
            tag=f"episodes:{subject_id}",
            logs=logs,
        )

    @staticmethod
    async def get_related_subjects(subject_id: int, logs: Any = None) -> Optional[List[Dict]]:
        """
        获取条目相关条目列表 (GET /v0/subjects/{subject_id}/subjects)。
        带 7 天缓存；用于续集/前传等关系链遍历。统一走 cache_layer 降级/熔断。
        """
        async def _load():
            try:
                return await BangumiProvider._fetch(
                    "GET", f"{BangumiProvider.BASE_URL}/v0/subjects/{subject_id}/subjects",
                    logs=logs, raise_on_error=True,
                )
            except UpstreamError:
                raise
            except Exception as e:
                raise UpstreamError(reason=str(e))

        return await cached_fetch(
            key=f"bangumi:related:{subject_id}",
            loader=_load,
            ttl_hours=24 * 7,
            tag=f"related:{subject_id}",
            logs=logs,
        )

    @staticmethod
    async def search_subject(keyword: str, logs: Any, current_episode: Optional[int] = None, expected_type: str = "tv") -> Optional[dict]:
        """
        用于识别引擎的搜索逻辑 (增强日志版)
        """
        def _log(msg):
            if hasattr(logs, "log"): logs.log(msg)
            elif isinstance(logs, list): logs.append(msg)

        if not keyword: return None
        _log(f"┃ [BGM-Search] 🔍 正在检索 Bangumi 库: '{keyword}'")
        
        data = await BangumiProvider._fetch("POST", f"{BangumiProvider.BASE_URL}/v0/search/subjects", logs=logs, json={"keyword": keyword, "filter": {"type": [2]}})
        if not data: return None
        
        candidates = data.get("data", [])
        if not candidates: 
            _log(f"┃   ❌ 未发现匹配条目")
            return None

        _log(f"┃ [BGM-Filter] ⚖️ 正在核验 {len(candidates[:3])} 个潜在候选人...")
        best_candidate = None
        
        for idx, cand in enumerate(candidates[:3]):
            # 详情请求会有它自己的云端日志
            detail = await BangumiProvider.get_subject_details(cand['id'], logs)
            if not detail: continue

            platform = detail.get('platform', '')
            total_eps = detail.get('total_episodes', 0)
            c_name = detail['title']
            rank = idx + 1
            
            _log(f"┣ [Rank #{rank}] {c_name} (ID:{cand['id']})")
            _log(f"┃   ├─ 类型: {platform} | 总集数: {total_eps}")
            
            # 逻辑 1: 类型冲突核验
            is_movie_type = platform in ["剧场版", "电影版", "Movie"]
            if expected_type == "tv" and (current_episode or 0) > 1:
                if is_movie_type or total_eps == 1:
                    _log(f"┃   └─ ❌ [排除] 模式冲突: 识别模式为 TV，但该条目为单集电影/OVA")
                    continue
            
            # 逻辑 2: 集数范围核验
            if total_eps > 0 and current_episode and current_episode > (total_eps + 5):
                if idx == 0 or len(candidates) == 1:
                    _log(f"┃   └─ ⚠️ [警告] 集数存疑: 提取到 E{current_episode} 但条目仅 {total_eps} 集，作为首选仍尝试采信")
                else: 
                    _log(f"┃   └─ ❌ [排除] 集数超限: 文件集数(E{current_episode}) 远超条目总量({total_eps})")
                    continue

            # 成功锁定第一个符合要求的
            if not best_candidate:
                _log(f"┃   └─ ✅ [胜出] 该条目相关度最高且通过规格核验")
                best_candidate = detail
            else:
                _log(f"┃   └─ ⏩ [略过] 已有相关度更高的优选条目")

        if best_candidate:
            _log(f"┗ 🎯 最终锁定 Bangumi 目标: {best_candidate['title']}")
            return best_candidate
        
        _log(f"┗ ❌ 遗憾：本次搜索发现的 {len(candidates[:3])} 个候选人均未通过规格核验")
        return None

    @staticmethod
    async def map_to_tmdb(bgm_item: Dict, tmdb_api_key: str, logs: Any) -> Optional[Dict]:
        """
        Bangumi 条目对撞 TMDB (整合 L1 算法)
        优先查询 BangumiData 表，表中没有再用算法匹配
        """
        def _log(msg):
            if hasattr(logs, "log"): logs.log(msg)
            elif isinstance(logs, list): logs.append(msg)

        bgm_id = bgm_item.get('id')
        
        if bgm_id:
            try:
                from .service import bangumi_data_service
                mapping = await bangumi_data_service.lookup(bgm_id)
                # 表中可能存在无 TMDB 映射的条目（仅有 BGM ID），这类条目不应走快速路径，
                # 直接放行到下方兜底算法匹配。
                if mapping and mapping.get('tmdb_id'):
                    _log(f"┃ [BangumiData] 📋 命中 BangumiData 表: BGM:{bgm_id} -> TMDB:{mapping['tmdb_id']} ({mapping['media_type']})")
                    tmdb = TMDBClient(tmdb_api_key)
                    details = await tmdb.get_details(str(mapping['tmdb_id']), mapping['media_type'], logs=logs)
                    if details:
                        return details
                    _log(f"┃   ⚠️ BangumiData 表命中但获取 TMDB 详情失败，回退到算法匹配")
            except Exception as e:
                _log(f"┃   ⚠️ 查询 BangumiData 表异常: {e}，回退到算法匹配")

        bgm_platform = bgm_item.get('platform', '')
        name_cn = bgm_item.get('title', '')
        
        primary_strategy = 'tv' 
        if bgm_platform in ['Movie', '剧场版'] or '剧场版' in name_cn:
            primary_strategy = 'movie'

        _log(f"┃ [BGM-Link] 🔗 正在尝试将 Bangumi 条目映射至 TMDB ({primary_strategy} 模式)")
        strategies = BangumiMatcher.generate_search_strategies(bgm_item)
        search_phases = [('tv', 'tv'), ('movie', 'movie')] if primary_strategy == 'tv' else [('movie', 'movie'), ('tv', 'tv')]

        scored_pool = []
        seen_ids = set()
        tmdb = TMDBClient(tmdb_api_key)

        for endpoint, scoring_strategy in search_phases:
            if any(x["score"] >= 85 for x in scored_pool): break
            
            for query, year, lang_hint in strategies:
                tmdb_lang = "ja-JP" if lang_hint == "ja" else "zh-CN"
                q_label = "日文原名" if lang_hint == "ja" else "中文标题"
                
                results, _ = await tmdb.search(query, year, endpoint, logs=logs, lang=tmdb_lang, use_cache=False)
                _log(f"┃   ├─ 🔍 [{q_label}] '{query}' -> 发现 {len(results)} 个候选人")
                
                for cand in results:
                    m_id = cand.get('id')
                    if m_id in seen_ids: continue
                    seen_ids.add(m_id)
                    
                    cand['media_type'] = endpoint
                    score, trace, reason = BangumiMatcher.score_candidate(cand, bgm_item, query, scoring_strategy, query_label=q_label)
                    scored_pool.append({"item": cand, "score": score, "query": query, "reason": reason, "trace": trace, "win_lang": q_label})
        
        if not scored_pool:
            _log(f"┃ ❌ TMDB 所有搜索维度均未发现任何候选结果")
            return None

        scored_pool.sort(key=lambda x: x["score"], reverse=True)
        # 即使匹配失败，也展示前 5 个候选人，方便用户从日志判断搜到了什么
        for idx, entry in enumerate(scored_pool[:5]):
            item = entry["item"]
            c_name = item.get('title') or item.get('name')
            c_year = (item.get('release_date') or item.get('first_air_date') or '')[:4]
            _log(f"┣ [TMDB#{idx+1}] ID:{item['id']} | {c_name} ({c_year})")
            for t_line in entry["trace"]:
                _log(t_line)
            _log(f"┃   ├─ 最终分: {entry['score']:.1f} | 依据: {entry['win_lang']}")
            _log(f"┃   └─ 构成: {entry['reason']}")

        best = scored_pool[0]
        threshold = 70
        if best["score"] >= threshold:
            _log(f"┗ ✅ 建立映射: [BGM ID:{bgm_item['id']}] -> [TMDB ID:{best['item']['id']}] ({best['item'].get('title') or best['item'].get('name')})")
            # [Fix] 强制重新获取一次详情，以确保拿到的是中文标题而非搜索阶段的日文标题
            details = await tmdb.get_details(str(best["item"]["id"]), best["item"]['media_type'], logs=logs)
            if details:
                return details
            return TMDBMatcher.normalize(best["item"], media_type_hint=best["item"]['media_type'])
        
        _log(f"┃ ⚠️ BGM 映射最高分不足 ({best['score']:.1f} < {threshold})，执行回退策略...")
        return None
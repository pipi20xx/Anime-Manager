import httpx
import asyncio
import re
from typing import List, Optional, Dict, Any, Tuple
from config_manager import ConfigManager
from metadata.meta_cache import MetaCacheManager
from recognition_engine.tmdb_matcher.logic import TMDBMatcher, _jp_to_romaji
from logger import log_audit
from ..cache_engine import get_namespace, UpstreamError

_TMDB_CACHE = get_namespace("tmdb")

class TMDBProvider:
    """
    TMDB 统一数据中心 (L2)
    """
    BASE_URL = "https://api.themoviedb.org/3"

    def __init__(self, api_key: str = None):
        config_key = ConfigManager.get_config().get("tmdb_api_key")
        self.api_key = api_key or config_key
        self.proxy = ConfigManager.get_proxy("tmdb")
        # 在线请求配置（系统设置 → TMDB 设置 → 识别在线请求）
        online = ConfigManager.get_tmdb_online_config() or {}
        self.language = (online.get("language") or "zh-CN").strip() or "zh-CN"
        self.search_language = (online.get("search_language") or self.language).strip() or self.language
        try:
            self.timeout = float(online.get("timeout_seconds") or 10)
        except (TypeError, ValueError):
            self.timeout = 10.0
        append = online.get("append_to_response") or ["credits", "external_ids", "images"]
        if isinstance(append, (list, tuple)):
            append = ",".join(str(a).strip() for a in append if str(a).strip())
        self.append_to_response = str(append)
        self.include_image_language = online.get("include_image_language") or "en,null"
        # 缓存配置（discover_cache 的结构化缓存）
        cache = online.get("cache", {}) or {}
        self.cache_enabled = cache.get("enabled", True)

        def _ttl_hours(key: str, default: float) -> float:
            try:
                v = cache.get(key)
                return float(v) if v is not None else float(default)
            except (TypeError, ValueError):
                return float(default)

        self.cache_search_hours = _ttl_hours("search_ttl_hours", 6)
        self.cache_detail_hours = _ttl_hours("detail_ttl_hours", 24 * 7)
        self.cache_season_hours = _ttl_hours("season_ttl_hours", 6)
        self.cache_alt_titles_hours = _ttl_hours("alt_titles_ttl_hours", 6)

    def _resolve_segmentation(self, logs: Any) -> bool:
        """标题分词开关：优先本次识别的显式覆盖（RecognitionContext），否则回退全局配置"""
        override = getattr(logs, "enable_title_segmentation", None)
        if override is not None:
            return bool(override)
        return ConfigManager.get_config().get("enable_title_segmentation", False)

    async def _fetch(self, endpoint: str, params: dict = {}, logs: Any = None) -> Tuple[Optional[Dict], bool]:
        """
        TMDB API 请求核心方法
        
        Returns:
            Tuple[Optional[Dict], bool]: (data, success)
            - data: 响应数据，失败时为 None
            - success: True 表示请求成功（包括 HTTP 200 和正常的 HTTP 错误如 404）
                      False 表示网络错误（连接超时、DNS 解析失败等）
        """
        if not self.api_key: return None, False
        
        def _log(msg):
            if hasattr(logs, "log"): logs.log(msg)
            elif isinstance(logs, list): logs.append(msg)

        params["api_key"] = self.api_key
        params["language"] = params.get("language", self.language)
        
        full_url = f"{TMDBProvider.BASE_URL}{endpoint}"
        log_params = {k: ("****" if k == "api_key" else v) for k, v in params.items()}
        query_str = "&".join([f"{k}={v}" for k, v in log_params.items()])
        _log(f"┃ [TMDB] ☁️ GET {full_url}?{query_str}")
        
        if self.proxy:
            _log(f"┃ [Proxy] 🛡️ 启用代理加速: {self.proxy}")
            log_audit("TMDB", "请求", f"GET {endpoint}?{query_str} [代理: {self.proxy}]")
        else:
            log_audit("TMDB", "请求", f"GET {endpoint}?{query_str} [直连]")

        async with httpx.AsyncClient(timeout=self.timeout, proxy=self.proxy) as client:
            try:
                # [DEBUG] 记录实际发送的请求 URL（URL 中空格显示为 + / 中文为 %XX，为编码后的正常形式）
                debug_request = client.build_request('GET', full_url, params=params)
                debug_url = str(debug_request.url).replace(self.api_key, "****") if self.api_key else debug_request.url
                _log(f"┃   [DEBUG] 实际请求URL: {debug_url} (解码关键词: '{params.get('query', '')}')")
                resp = await client.get(full_url, params=params)
                if resp.status_code == 200:
                    return resp.json(), True

                error_msg = f"┃   ❌ TMDB HTTP {resp.status_code}"
                try:
                    err_json = resp.json()
                    if "status_message" in err_json:
                        error_msg += f" - {err_json['status_message']}"
                except Exception:
                    pass

                _log(error_msg)
                # 5xx / 429 视为网络级失败（触发熔断降级）；其余非 200（404 等）为"成功但无数据"
                if resp.status_code == 429 or resp.status_code >= 500:
                    return None, False
                return None, True
            except Exception as e: 
                _log(f"┃   ❌ TMDB Network Error: {e} (Proxy: {self.proxy or 'None'})")
                return None, False

    @staticmethod
    def _proxy_img(path: Optional[str], size: str = "w500") -> Optional[str]:
        """
        将 TMDB 图片路径转换为本地代理路径，并指定尺寸
        
        :param path: 原始图片路径，如 /abc.jpg
        :param size: 图片尺寸，可选值: w185/w300/w500/w780/w1280/original
                     - w185: 演员头像
                     - w300: 剧集截图、小卡片
                     - w500: 海报卡片 (默认)
                     - w780: 详情页海报
                     - w1280: 背景图
                     - original: 原始尺寸
        """
        if not path: return None
        if "/api/system/" in path or path.startswith("http"): return path
        from urllib.parse import quote
        if path.startswith("/w") or path.startswith("/original"):
            return f"/api/system/img?path={quote(path)}"
        return f"/api/system/img?path={quote(f'/{size}{path}')}"

    async def discover(self, media_type: str, params: Dict[str, Any], logs: Any = None) -> Dict:
        """
        通用发现接口 (支持自定义过滤)
        聚合模式：一次请求并行拉取 3 页 TMDB 数据 (60条)，提高浏览密度。
        统一走 cache_engine：24h/6h 新鲜 + 陈旧降级 + 熔断退避 + 后台刷新。
        """
        page = int(params.get("page", 1))
        AGGREGATION_FACTOR = 3

        params_copy = params.copy()
        params_copy["page"] = page
        params_copy["aggregation"] = AGGREGATION_FACTOR
        param_key = sorted([(k, str(v)) for k, v in params_copy.items()])
        cache_key = f"tmdb:discover:{media_type}:{hash(tuple(param_key))}"
        cache_hours = 24 if page == 1 else 6

        async def _load() -> Optional[Dict]:
            start_tmdb_page = (page - 1) * AGGREGATION_FACTOR + 1
            tasks = []
            for i in range(AGGREGATION_FACTOR):
                p = params.copy()
                p["page"] = start_tmdb_page + i
                tasks.append(self._fetch(f"/discover/{media_type}", p, logs=logs))
            responses = await asyncio.gather(*tasks)
            # 三页全部网络失败 → 视为上游故障（触发降级/熔断）；否则按可用页组装
            if not any(succ for _, succ in responses):
                raise UpstreamError(reason="discover all pages failed")

            all_results = []
            max_tmdb_pages = 0
            total_results = 0
            for data, _ in responses:
                if not data:
                    continue
                for i in data.get("results", []):
                    norm = TMDBMatcher.normalize(i, media_type_hint=media_type)
                    norm["poster_path"] = self._proxy_img(norm["poster_path"])
                    norm["backdrop_path"] = self._proxy_img(norm["backdrop_path"], "w1280")
                    all_results.append(norm)
                max_tmdb_pages = max(max_tmdb_pages, data.get("total_pages", 0))
                total_results = max(total_results, data.get("total_results", 0))

            import math
            frontend_total_pages = math.ceil(max_tmdb_pages / AGGREGATION_FACTOR)
            return {"results": all_results, "total_pages": frontend_total_pages, "total_results": total_results}

        res = await _TMDB_CACHE.fetch(
            key=cache_key, loader=_load, ttl_hours=cache_hours, tag="tmdb:discover", logs=logs,
        )
        return res if res is not None else {"results": [], "total_pages": 0, "total_results": 0}

    async def get_trending(self) -> Dict:
        cache_key = "tmdb:trending:v4"

        async def _load() -> Optional[Dict]:
            m_task = self._fetch("/discover/movie", {"with_genres": "16", "sort_by": "popularity.desc"})
            t_task = self._fetch("/discover/tv", {"with_genres": "16", "sort_by": "popularity.desc"})
            (m_data, m_ok), (t_data, t_ok) = await asyncio.gather(m_task, t_task)
            if not m_ok and not t_ok:
                raise UpstreamError(reason="trending failed")

            results = []
            movies = (m_data or {}).get("results", [])
            tvs = (t_data or {}).get("results", [])
            for i in range(max(len(movies), len(tvs))):
                if i < len(movies):
                    norm = TMDBMatcher.normalize(movies[i], "movie")
                    norm["poster_path"] = self._proxy_img(norm["poster_path"])
                    norm["backdrop_path"] = self._proxy_img(norm["backdrop_path"], "w1280")
                    results.append(norm)
                if i < len(tvs):
                    norm = TMDBMatcher.normalize(tvs[i], "tv")
                    norm["poster_path"] = self._proxy_img(norm["poster_path"])
                    norm["backdrop_path"] = self._proxy_img(norm["backdrop_path"], "w1280")
                    results.append(norm)
            return {"results": results[:20]}

        res = await _TMDB_CACHE.fetch(key=cache_key, loader=_load, ttl_hours=12, tag="tmdb:trending")
        return res if res is not None else {"results": []}

    async def get_popular(self, media_type: str) -> Dict:
        cache_key = f"tmdb:popular:v4:{media_type}"

        async def _load() -> Optional[Dict]:
            data, success = await self._fetch(f"/discover/{media_type}", {"with_genres": "16", "sort_by": "popularity.desc"})
            if not success:
                raise UpstreamError(reason="popular failed")
            results = []
            for i in (data or {}).get("results", []):
                norm = TMDBMatcher.normalize(i, media_type_hint=media_type)
                norm["poster_path"] = self._proxy_img(norm["poster_path"])
                norm["backdrop_path"] = self._proxy_img(norm["backdrop_path"], "w1280")
                results.append(norm)
            return {"results": results}

        res = await _TMDB_CACHE.fetch(key=cache_key, loader=_load, ttl_hours=24, tag="tmdb:popular")
        return res if res is not None else {"results": []}

    async def get_subject_details(self, tmdb_id: str, media_type: str, logs: Any = None) -> Optional[Dict]:
        cache_key = f"tmdb:detail:v6:{media_type}:{tmdb_id}"

        async def _load() -> Optional[Dict]:
            data, success = await self._fetch(
                f"/{media_type}/{tmdb_id}",
                {"append_to_response": self.append_to_response, "include_image_language": self.include_image_language},
                logs=logs,
            )
            if not success:
                raise UpstreamError(reason="detail failed")
            if not data:
                return None

            cast_list = []
            for c in data.get("credits", {}).get("cast", [])[:15]:
                cast_list.append({
                    "id": c.get("id"),
                    "character": c.get("character"),
                    "actor": c.get("name"),
                    "image": self._proxy_img(c.get("profile_path"), "w185")
                })

            external_ids = data.get("external_ids", {})
            imdb_id = external_ids.get("imdb_id") or data.get("imdb_id")

            backdrops = []
            for bd in (data.get("images") or {}).get("backdrops", [])[:20]:
                backdrops.append({
                    "file_path": self._proxy_img(bd.get("file_path"), "w1280"),
                    "width": bd.get("width"),
                    "height": bd.get("height"),
                    "vote_average": bd.get("vote_average"),
                    "vote_count": bd.get("vote_count"),
                    "iso_639_1": bd.get("iso_639_1"),
                })

            norm = TMDBMatcher.normalize(data, media_type_hint=media_type)
            norm["poster_path"] = self._proxy_img(norm["poster_path"], "w780")
            norm["backdrop_path"] = self._proxy_img(norm["backdrop_path"], "w1280")
            norm["genres"] = [g.get("name") for g in data.get("genres", [])]
            norm["tagline"] = data.get("tagline")
            norm["cast"] = cast_list
            norm["backdrops"] = backdrops
            if imdb_id:
                norm["imdb_id"] = imdb_id
            return {**data, **norm}

        return await _TMDB_CACHE.fetch(
            key=cache_key, loader=_load, ttl_hours=self.cache_detail_hours,
            tag=f"tmdb:detail:{tmdb_id}", logs=logs, bypass=not self.cache_enabled,
        )

    async def get_details(self, tmdb_id: str, media_type: str, logs: Any = None) -> Optional[Dict]:
        return await self.get_subject_details(tmdb_id, media_type, logs=logs)

    async def get_subject_raw(self, tmdb_id: str, media_type: str, lang: Optional[str] = None, logs: Any = None) -> Optional[Dict]:
        """[统一入口] 获取 TMDB 原始 subject JSON（含 seasons 等原始字段），带缓存。

        - lang=None 用默认语言；传 en-US / ja-JP 等可拿多语言字段（各自独立缓存键）。
        - 统一走 cache_engine（7 天新鲜 + 陈旧降级 + 熔断退避 + 后台刷新），
          供渲染重定向 / AI 工具 / 订阅填季等"需要原始数据"的场景复用，
          避免各处直接 httpx 打 api.themoviedb.org。
        """
        eff_lang = lang or self.language or "zh-CN"
        cache_key = f"tmdb:rawsub:v1:{media_type}:{tmdb_id}:{eff_lang}"

        async def _load() -> Optional[Dict]:
            data, success = await self._fetch(
                f"/{media_type}/{tmdb_id}", {"language": eff_lang}, logs=logs
            )
            if not success:
                raise UpstreamError(reason="raw subject failed")
            return data

        return await _TMDB_CACHE.fetch(
            key=cache_key, loader=_load, ttl_hours=self.cache_detail_hours,
            tag=f"tmdb:rawsub:{tmdb_id}", logs=logs, bypass=not self.cache_enabled,
        )


    async def get_season_episodes(self, tmdb_id: str, season_number: int, logs: Any = None) -> Dict:
        """
        获取指定季度的详细信息和剧集列表
        """
        cache_key = f"tmdb:season:v2:{tmdb_id}:{season_number}"

        async def _load() -> Optional[Dict]:
            endpoint = f"/tv/{tmdb_id}/season/{season_number}"
            data, success = await self._fetch(endpoint, logs=logs)
            if not success:
                raise UpstreamError(reason="season failed")
            if not data or "episodes" not in data:
                return None

            episodes = []
            for ep in data["episodes"]:
                episodes.append({
                    "episode": ep.get("episode_number"),
                    "name": ep.get("name"),
                    "overview": ep.get("overview"),
                    "air_date": ep.get("air_date"),
                    "still_path": self._proxy_img(ep.get("still_path"), "w300"),
                    "vote_average": ep.get("vote_average"),
                    "vote_count": ep.get("vote_count"),
                    "runtime": ep.get("runtime"),
                    "episode_type": ep.get("episode_type")
                })

            season_info = {
                "name": data.get("name"),
                "overview": data.get("overview"),
                "air_date": data.get("air_date"),
                "poster_path": self._proxy_img(data.get("poster_path"), "w500"),
                "season_number": data.get("season_number"),
                "vote_average": data.get("vote_average")
            }
            return {"season_info": season_info, "episodes": episodes}

        res = await _TMDB_CACHE.fetch(
            key=cache_key, loader=_load, ttl_hours=self.cache_season_hours,
            tag=f"tmdb:season:{tmdb_id}:{season_number}", logs=logs, bypass=not self.cache_enabled,
        )
        return res if res is not None else {"season_info": None, "episodes": []}

    async def get_recommendations(self, tmdb_id: str, media_type: str, logs: Any = None) -> List[Dict]:
        """
        获取推荐内容
        """
        cache_key = f"tmdb:recommendations:{media_type}:{tmdb_id}"

        async def _load() -> Optional[List[Dict]]:
            endpoint_type = "tv" if media_type in ["tv", "series", "剧集"] else "movie"
            data, success = await self._fetch(f"/{endpoint_type}/{tmdb_id}/recommendations", logs=logs)
            if not success:
                raise UpstreamError(reason="recommendations failed")
            if not data:
                return None

            results = data.get("results", [])[:10]
            formatted = []
            for item in results:
                item_media_type = item.get("media_type") or endpoint_type
                normalized = TMDBMatcher.normalize(item, media_type_hint=item_media_type)
                if normalized:
                    normalized["poster_path"] = self._proxy_img(normalized.get("poster_path"))
                    normalized["backdrop_path"] = self._proxy_img(normalized.get("backdrop_path"), "w1280")
                    formatted.append(normalized)
            return formatted

        res = await _TMDB_CACHE.fetch(key=cache_key, loader=_load, ttl_hours=24, tag=f"tmdb:rec:{tmdb_id}", logs=logs)
        return res if res is not None else []

    async def search(self, query: str, year: Optional[str], media_type: str, logs: Any = None, lang: str = None, use_cache: bool = True) -> Tuple[List[Dict], bool]:
        """
        TMDB 搜索接口

        Returns:
            Tuple[List[Dict], bool]: (results, success)
            - results: 搜索结果列表
            - success: True 表示请求成功，False 表示网络错误
        统一走 cache_engine：新鲜命中 + 陈旧降级 + 熔断退避 + 后台刷新。
        """
        lang = lang or self.search_language
        cache_key = f"tmdb:search:{media_type}:{lang}:{query}:{year or ''}"

        async def _load() -> Optional[List[Dict]]:
            params = {"query": query, "include_adult": "true", "language": lang}
            if year and media_type == "movie":
                params["year"] = year

            data, success = await self._fetch(f"/search/{media_type}", params, logs=logs)
            if not success:
                raise UpstreamError(reason="search failed")
            if logs and data:
                result_count = len(data.get("results", []))
                if hasattr(logs, "log"): logs.log(f"┃   [DEBUG] 搜索返回 {result_count} 个结果")

            results = (data or {}).get("results", [])
            if not results and year:
                if media_type == "tv":
                    params["first_air_date_year"] = year
                else:
                    params.pop("year", None)
                data_retry, retry_success = await self._fetch(f"/search/{media_type}", params, logs=logs)
                if retry_success and data_retry:
                    results = data_retry.get("results", [])
            return results

        def _on_hit(_c) -> None:
            if hasattr(logs, "log"):
                logs.log(f"┃   [DEBUG] TMDB缓存命中: query='{query}'")

        bypass = (not use_cache) or (not self.cache_enabled)
        res = await _TMDB_CACHE.fetch(
            key=cache_key, loader=_load, ttl_hours=self.cache_search_hours,
            tag="tmdb:search", logs=logs, bypass=bypass, on_hit=_on_hit,
        )
        if res is None:
            return [], False
        return res, True

    async def search_multi(self, query: str, year: Optional[str] = None, logs: Any = None, lang: str = None, use_cache: bool = True) -> Tuple[List[Dict], bool]:
        """
        TMDB 多类型搜索接口

        Returns:
            Tuple[List[Dict], bool]: (results, success)
        """
        lang = lang or self.search_language
        cache_key = f"tmdb:search:multi:{lang}:{query}:{year or ''}"

        async def _load() -> Optional[List[Dict]]:
            params = {"query": query, "include_adult": "true", "language": lang}
            data, success = await self._fetch("/search/multi", params, logs=logs)
            if not success:
                raise UpstreamError(reason="search_multi failed")
            results = (data or {}).get("results", [])
            return [r for r in results if r.get("media_type") in ["movie", "tv"]]

        bypass = (not use_cache) or (not self.cache_enabled)
        res = await _TMDB_CACHE.fetch(
            key=cache_key, loader=_load, ttl_hours=self.cache_search_hours,
            tag="tmdb:search_multi", logs=logs, bypass=bypass,
        )
        if res is None:
            return [], False
        return res, True

    async def smart_search(self, cn_name: Optional[str], en_name: Optional[str], year: Optional[str], media_type: str, logs: Any, anime_priority: bool = True, original_cn_name: Optional[str] = None) -> Optional[Dict]:
        def _log(msg):
            if hasattr(logs, "log"): logs.log(msg)
            elif isinstance(logs, list): logs.append(msg)

        cn_queries = TMDBMatcher.prepare_queries(cn_name)
        en_queries = TMDBMatcher.prepare_queries(en_name)
        orig_queries = TMDBMatcher.prepare_queries(original_cn_name) if original_cn_name and original_cn_name != cn_name else []
        segmented = self._resolve_segmentation(logs)

        _log(f"┃ [TMDB-Smart] 🚀 启动定向搜索策略 (标题分词: {'开启' if segmented else '关闭'})")
        for _g, _qs in (("原始中文", orig_queries), ("简体中文", cn_queries), ("英文(en-US)", en_queries), ("英文(zh-CN)", en_queries), ("英文(zh-TW)", en_queries), ("英文(ja-JP)", en_queries)):
            if _qs:
                _log(f"┃   🔍 [查询组-{_g}] {' | '.join(_qs if segmented else _qs[:1])}")
        
        merged_candidates = []
        seen_ids = set()
        MAX_RETRIES = 3

        all_query_groups = []
        if orig_queries: all_query_groups.append({"queries": orig_queries if segmented else orig_queries[:1], "lang": "zh-CN", "label": "原始中文"})
        if cn_queries: all_query_groups.append({"queries": cn_queries if segmented else cn_queries[:1], "lang": "zh-CN", "label": "简体中文"})
        if en_queries:
            _en_qs = en_queries if segmented else en_queries[:1]
            all_query_groups.append({"queries": _en_qs, "lang": "en-US", "label": "英文"})
            # TMDB 的关键词匹配依赖请求语言：部分条目只有带 zh-CN/zh-TW 请求时才能被英文/罗马音命中
            all_query_groups.append({"queries": _en_qs, "lang": "zh-CN", "label": "英文·中文语言"})
            all_query_groups.append({"queries": _en_qs, "lang": "zh-TW", "label": "英文·繁体中文"})
            # 罗马音别名挂在条目的 JP 语言标签下，只有 ja-JP 请求才能命中（实测 zh-CN/en-US 均返回 0 结果）
            all_query_groups.append({"queries": _en_qs, "lang": "ja-JP", "label": "英文·日语语言"})
        _pending = [q for g in all_query_groups for q in g["queries"]]
        _q_sent = 0
        _plan = getattr(logs, "search_plan", None)
        if _plan is not None:
            _plan["cloud_searched"] = True

        for group in all_query_groups:
            lang = group["lang"]
            if _plan is not None:
                _plan["groups"].append({"label": group["label"], "queries": list(group["queries"]), "sent": []})
                _g_sent = _plan["groups"][-1]["sent"]
            else:
                _g_sent = None
            for idx, q in enumerate(group["queries"]):
                if len(merged_candidates) > 0:
                    targets = self._build_match_targets(cn_name, en_name, cn_queries, original_cn_name=original_cn_name)
                    temp_scored = []
                    for c_idx, item in enumerate(merged_candidates[:5]):
                        is_from_segment = item.get("_is_from_segment", False)
                        score, _, _, _ = TMDBMatcher.calculate_match_score(item, targets, cn_name or "", en_name or "", c_idx, anime_priority, is_from_segment, target_year=year)
                        temp_scored.append(score)
                    
                    if temp_scored and max(temp_scored) >= 95:
                        _log(f"┃   ℹ️ 已命中高置信度候选 ({max(temp_scored):.0f}分)，跳过备用查询词: {' | '.join(_pending[_q_sent:][:5])}")
                        break

                res_list = None
                success = False
                _q_sent += 1
                if _g_sent is not None: _g_sent.append(q)
                
                if idx == 0:
                    for attempt in range(MAX_RETRIES):
                        res_list, success = await self.search(q, year, media_type, logs=logs, lang=lang, use_cache=False)
                        if success:
                            break
                        if attempt < MAX_RETRIES - 1:
                            _log(f"┃   ⚠️ 完整标题搜索网络失败，正在重试 ({attempt + 2}/{MAX_RETRIES})...")
                            await asyncio.sleep(1)
                    
                    if not success:
                        _log(f"┃   ❌ 完整标题搜索网络失败，已重试 {MAX_RETRIES} 次，中止本次识别")
                        if _plan is not None: _plan["result"] = "网络连续失败，中止本次搜索"
                        return None
                else:
                    res_list, success = await self.search(q, year, media_type, logs=logs, lang=lang, use_cache=False)
                    if not success:
                        _log(f"┃   ⚠️ 分词搜索网络失败，跳过此查询")
                        continue
                
                if idx == 0 and len(res_list) == 1:
                    _log(f"┃   🪄 全名搜索唯一命中，确认为高置信度目标（备用查询词未发送: {' | '.join(_pending[_q_sent:][:5]) or '无'}）")
                    for item in res_list:
                        if item.get("id") not in seen_ids:
                            seen_ids.add(item.get("id"))
                            merged_candidates.append(item)
                    return await self._process_candidates(merged_candidates, seen_ids, cn_name, en_name, cn_queries, media_type, logs, anime_priority, original_cn_name=original_cn_name, year=year)

                is_from_segment = idx > 0
                for item in res_list:
                    if item.get("id") not in seen_ids:
                        seen_ids.add(item.get("id"))
                        item["_is_from_segment"] = is_from_segment
                        merged_candidates.append(item)

        return await self._process_candidates(merged_candidates, seen_ids, cn_name, en_name, cn_queries, media_type, logs, anime_priority, original_cn_name=original_cn_name, year=year)

    async def smart_search_multi(self, cn_name: Optional[str], en_name: Optional[str], year: Optional[str], logs: Any, anime_priority: bool = True, original_cn_name: Optional[str] = None) -> Optional[Dict]:
        def _log(msg):
            if hasattr(logs, "log"): logs.log(msg)
            elif isinstance(logs, list): logs.append(msg)

        cn_queries = TMDBMatcher.prepare_queries(cn_name)
        en_queries = TMDBMatcher.prepare_queries(en_name)
        orig_queries = TMDBMatcher.prepare_queries(original_cn_name) if original_cn_name and original_cn_name != cn_name else []
        segmented = self._resolve_segmentation(logs)

        _log(f"┃ [TMDB-Multi] 🚀 启动多类型搜索策略 (TV + Movie) (标题分词: {'开启' if segmented else '关闭'})")
        for _g, _qs in (("原始中文", orig_queries), ("简体中文", cn_queries), ("英文(en-US)", en_queries), ("英文(zh-CN)", en_queries), ("英文(zh-TW)", en_queries), ("英文(ja-JP)", en_queries)):
            if _qs:
                _log(f"┃   🔍 [查询组-{_g}] {' | '.join(_qs if segmented else _qs[:1])}")
        
        merged_candidates = []
        seen_ids = set()
        MAX_RETRIES = 3

        all_query_groups = []
        if orig_queries: all_query_groups.append({"queries": orig_queries if segmented else orig_queries[:1], "lang": "zh-CN", "label": "原始中文"})
        if cn_queries: all_query_groups.append({"queries": cn_queries if segmented else cn_queries[:1], "lang": "zh-CN", "label": "简体中文"})
        if en_queries:
            _en_qs = en_queries if segmented else en_queries[:1]
            all_query_groups.append({"queries": _en_qs, "lang": "en-US", "label": "英文"})
            # TMDB 的关键词匹配依赖请求语言：部分条目只有带 zh-CN/zh-TW 请求时才能被英文/罗马音命中
            all_query_groups.append({"queries": _en_qs, "lang": "zh-CN", "label": "英文·中文语言"})
            all_query_groups.append({"queries": _en_qs, "lang": "zh-TW", "label": "英文·繁体中文"})
            # 罗马音别名挂在条目的 JP 语言标签下，只有 ja-JP 请求才能命中（实测 zh-CN/en-US 均返回 0 结果）
            all_query_groups.append({"queries": _en_qs, "lang": "ja-JP", "label": "英文·日语语言"})
        _pending = [q for g in all_query_groups for q in g["queries"]]
        _q_sent = 0
        _plan = getattr(logs, "search_plan", None)
        if _plan is not None:
            _plan["cloud_searched"] = True

        for group in all_query_groups:
            lang = group["lang"]
            if _plan is not None:
                _plan["groups"].append({"label": group["label"], "queries": list(group["queries"]), "sent": []})
                _g_sent = _plan["groups"][-1]["sent"]
            else:
                _g_sent = None
            for idx, q in enumerate(group["queries"]):
                if len(merged_candidates) > 0:
                    targets = self._build_match_targets(cn_name, en_name, cn_queries, original_cn_name=original_cn_name)
                    temp_scored = []
                    for c_idx, item in enumerate(merged_candidates[:5]):
                        is_from_segment = item.get("_is_from_segment", False)
                        score, _, _, _ = TMDBMatcher.calculate_match_score(item, targets, cn_name or "", en_name or "", c_idx, anime_priority, is_from_segment, target_year=year)
                        temp_scored.append(score)
                    
                    if temp_scored and max(temp_scored) >= 95:
                        _log(f"┃   ℹ️ 已命中高置信度候选 ({max(temp_scored):.0f}分)，跳过备用查询词: {' | '.join(_pending[_q_sent:][:5])}")
                        break

                res_list = None
                success = False
                _q_sent += 1
                if _g_sent is not None: _g_sent.append(q)
                
                if idx == 0:
                    for attempt in range(MAX_RETRIES):
                        res_list, success = await self.search_multi(q, year, logs=logs, lang=lang, use_cache=False)
                        if success:
                            break
                        if attempt < MAX_RETRIES - 1:
                            _log(f"┃   ⚠️ 完整标题搜索网络失败，正在重试 ({attempt + 2}/{MAX_RETRIES})...")
                            await asyncio.sleep(1)
                    
                    if not success:
                        _log(f"┃   ❌ 完整标题搜索网络失败，已重试 {MAX_RETRIES} 次，中止本次识别")
                        if _plan is not None: _plan["result"] = "网络连续失败，中止本次搜索"
                        return None
                else:
                    res_list, success = await self.search_multi(q, year, logs=logs, lang=lang, use_cache=False)
                    if not success:
                        _log(f"┃   ⚠️ 分词搜索网络失败，跳过此查询")
                        continue
                
                if idx == 0 and len(res_list) == 1:
                    _log(f"┃   🪄 全名搜索唯一命中，确认为高置信度目标（备用查询词未发送: {' | '.join(_pending[_q_sent:][:5]) or '无'}）")
                    for item in res_list:
                        if item.get("id") not in seen_ids:
                            seen_ids.add(item.get("id"))
                            merged_candidates.append(item)
                    return await self._process_candidates_multi(merged_candidates, seen_ids, cn_name, en_name, cn_queries, logs, anime_priority, original_cn_name=original_cn_name, year=year)

                is_from_segment = idx > 0
                for item in res_list:
                    if item.get("id") not in seen_ids:
                        seen_ids.add(item.get("id"))
                        item["_is_from_segment"] = is_from_segment
                        merged_candidates.append(item)

        return await self._process_candidates_multi(merged_candidates, seen_ids, cn_name, en_name, cn_queries, logs, anime_priority, original_cn_name=original_cn_name)

    async def _get_alt_titles(self, media_type: str, tmdb_id: str, logs: Any = None) -> List[str]:
        """[New] 拉取 TMDB 别名表 (alternative_titles)，结果长缓存（别名基本不变）"""
        cache_key = f"tmdb:alt_titles:{media_type}:{tmdb_id}"

        async def _load() -> Optional[List[str]]:
            data, success = await self._fetch(f"/{media_type}/{tmdb_id}/alternative_titles", logs=logs)
            if not success:
                raise UpstreamError(reason="alt_titles failed")
            titles: List[str] = []
            if data:
                for t in (data.get("titles") or data.get("results") or []):
                    name = t.get("title") or t.get("name")
                    if name:
                        titles.append(name)
            return titles

        res = await _TMDB_CACHE.fetch(
            key=cache_key, loader=_load, ttl_hours=self.cache_alt_titles_hours,
            tag=f"tmdb:alt:{tmdb_id}", logs=logs, bypass=not self.cache_enabled,
        )
        return res if res is not None else []

    async def _review_fuzzy_with_aliases(self, scored_pool, targets, cn_name, en_name, logs, anime_priority, year, default_type: str = "tv"):
        """[New] 模糊命中复核: 最佳候选为模糊命中或全 0 分时，拉取 top2 的别名参与对撞后重新打分排序"""
        def _log(msg):
            if hasattr(logs, "log"): logs.log(msg)
            elif isinstance(logs, list): logs.append(msg)

        best = scored_pool[0]
        # match_reason 为空意味着所有标题对比都是 0 分（如罗马音目标 vs 日文原名），同样需要别名复核救援
        _mr = best.get("match_reason", "")
        if _mr and not _mr.startswith("模糊"):
            return

        _log(f"┃ 🔎 模糊命中复核: 拉取候选别名参与对撞...")
        changed = False
        for entry in scored_pool[:2]:
            item = entry["item"]
            m_type = item.get("media_type") or default_type
            alt_titles = await self._get_alt_titles(m_type, str(item.get("id")), logs=logs)
            if not alt_titles: continue

            new_score, _, new_info, _ = TMDBMatcher.calculate_match_score(
                item, targets, cn_name or "", en_name or "", entry["idx"], anime_priority,
                item.get("_is_from_segment", False), target_year=year, extra_titles=alt_titles
            )
            if new_score > entry["score"]:
                _log(f"┃   🔎 ID:{item.get('id')} 别名命中提分: {entry['score']:.1f} -> {new_score:.1f} ({new_info})")
                entry["score"] = new_score
                entry["reviewed"] = True
                changed = True

        scored_pool.sort(key=lambda x: x["score"], reverse=True)

        if changed:
            new_best = scored_pool[0]
            if new_best.get("reviewed"):
                nb_name = new_best["item"].get("title") or new_best["item"].get("name")
                _log(f"┃ ✅ 别名复核生效: 最佳候选为 {nb_name} (ID: {new_best['item'].get('id')}, {new_best['score']:.1f}分)")
            else:
                _log(f"┃ ⚠️ 别名复核后排名未变，仍以原最高分候选为准")

    @staticmethod
    def _collect_romaji_variants(merged_candidates: List[Dict], plan: Any = None) -> None:
        """收集日文候选标题的罗马音变体，写入 search_plan 供识别测试页展示"""
        if plan is None: return
        seen, variants = set(), []
        for item in merged_candidates[:10]:
            for key in ("name", "original_name", "title", "original_title"):
                t = item.get(key)
                if not t or t in seen: continue
                seen.add(t)
                r = _jp_to_romaji(t)
                if r: variants.append({"ja": t, "romaji": r})
        if variants: plan["romaji_variants"] = variants

    async def _process_candidates_multi(self, merged_candidates, seen_ids, cn_name, en_name, cn_queries, logs, anime_priority, original_cn_name=None, year=None):
        def _log(msg):
            if hasattr(logs, "log"): logs.log(msg)
            elif isinstance(logs, list): logs.append(msg)

        if not merged_candidates:
            _log(f"┃ ❌ TMDB 多类型搜索均无结果")
            if getattr(logs, "search_plan", None) is not None: logs.search_plan["result"] = "搜索无结果"
            return None
        
        _log(f"┃ [TMDB-Match] ⚖️ 正在对合并后的 {len(merged_candidates[:10])} 个候选进行交叉对撞...")
        
        targets = self._build_match_targets(cn_name, en_name, cn_queries, original_cn_name=original_cn_name)
        scored_pool = []
        for idx, item in enumerate(merged_candidates[:10]):
            is_from_segment = item.get("_is_from_segment", False)
            score, trace, best_match_info, summary = TMDBMatcher.calculate_match_score(
                item, targets, cn_name or "", en_name or "", idx, anime_priority, is_from_segment, target_year=year
            )
            c_name = item.get("title") or item.get("name")
            c_year = (item.get("release_date") or item.get("first_air_date") or "")[:4]
            c_type = item.get("media_type", "unknown")

            _log(f"┣ [#{idx+1}] ID:{item.get('id')} | {c_name} ({c_year}) [{c_type.upper()}]")
            for t_line in trace: _log(t_line)
            _log(f"┃   ├─ 最佳匹配: {best_match_info}")
            _log(f"┃   └─ {summary}")

            scored_pool.append({"item": item, "score": score, "idx": idx, "match_reason": best_match_info})

        scored_pool.sort(key=lambda x: x["score"], reverse=True)
        self._collect_romaji_variants(merged_candidates, getattr(logs, "search_plan", None))
        # [New] 模糊命中复核: 拉取候选别名重新对撞
        await self._review_fuzzy_with_aliases(scored_pool, targets, cn_name, en_name, logs, anime_priority, year)
        best = scored_pool[0]
        
        _log(f"┃")
        if best["score"] >= 80 or len(seen_ids) == 1:
             if len(seen_ids) == 1 and best["score"] < 80:
                 _log(f"┃ 🪄 触发[孤独命中]策略 (唯一 ID)")
             
             final_name = best["item"].get("title") or best["item"].get("name")
             final_type = best["item"].get("media_type", "tv")
             reviewed_tag = " (别名复核确认)" if best.get("reviewed") else ""
             _log(f"┗ ✅ 最终采信{reviewed_tag}: {final_name} (ID: {best['item']['id']}, 类型: {final_type.upper()})")
             if getattr(logs, "search_plan", None) is not None: logs.search_plan["result"] = f"命中: {final_name} (ID: {best['item']['id']})"
             
             details = await self.get_details(str(best["item"]["id"]), final_type, logs=logs)
             if details:
                 details["_score"] = best["score"]
                 return details
             else:
                 _log(f"┃   ⚠️ 详情获取失败(网络波动)，已启用元数据自动补全兜底")
                 fallback_norm = TMDBMatcher.normalize(best["item"], media_type_hint=final_type)
                 fallback_norm["_score"] = best["score"]
                 return fallback_norm
        
        _log(f"┗ ❌ 置信度不足 ({best['score']:.1f} < 80)")
        if getattr(logs, "search_plan", None) is not None: logs.search_plan["result"] = f"未命中（最高分 {best['score']:.0f} < 80）"
        return None

    async def _process_candidates(self, merged_candidates, seen_ids, cn_name, en_name, cn_queries, media_type, logs, anime_priority, original_cn_name=None, year=None):
        def _log(msg):
            if hasattr(logs, "log"): logs.log(msg)
            elif isinstance(logs, list): logs.append(msg)

        if not merged_candidates:
            _log(f"┃ ❌ TMDB 定向搜索均无结果")
            if getattr(logs, "search_plan", None) is not None: logs.search_plan["result"] = "搜索无结果"
            return None
        
        _log(f"┃ [TMDB-Match] ⚖️ 正在对合并后的 {len(merged_candidates[:10])} 个候选进行交叉对撞...")
        
        targets = self._build_match_targets(cn_name, en_name, cn_queries, original_cn_name=original_cn_name)
        scored_pool = []
        for idx, item in enumerate(merged_candidates[:10]):
            is_from_segment = item.get("_is_from_segment", False)
            score, trace, best_match_info, summary = TMDBMatcher.calculate_match_score(
                item, targets, cn_name or "", en_name or "", idx, anime_priority, is_from_segment, target_year=year
            )
            c_name = item.get("title") or item.get("name")
            c_year = (item.get("release_date") or item.get("first_air_date") or "")[:4]

            _log(f"┣ [#{idx+1}] ID:{item.get('id')} | {c_name} ({c_year})")
            for t_line in trace: _log(t_line)
            _log(f"┃   ├─ 最佳匹配: {best_match_info}")
            _log(f"┃   └─ {summary}")

            scored_pool.append({"item": item, "score": score, "idx": idx, "match_reason": best_match_info})

        scored_pool.sort(key=lambda x: x["score"], reverse=True)
        self._collect_romaji_variants(merged_candidates, getattr(logs, "search_plan", None))
        # [New] 模糊命中复核: 拉取候选别名重新对撞
        await self._review_fuzzy_with_aliases(scored_pool, targets, cn_name, en_name, logs, anime_priority, year, default_type=media_type)
        best = scored_pool[0]

        _log(f"┃")
        if best["score"] >= 80 or len(seen_ids) == 1:
             if len(seen_ids) == 1 and best["score"] < 80:
                 _log(f"┃ 🪄 触发[孤独命中]策略 (唯一 ID)")
             
             final_name = best["item"].get("title") or best["item"].get("name")
             reviewed_tag = " (别名复核确认)" if best.get("reviewed") else ""
             _log(f"┗ ✅ 最终采信{reviewed_tag}: {final_name} (ID: {best['item']['id']})")
             if getattr(logs, "search_plan", None) is not None: logs.search_plan["result"] = f"命中: {final_name} (ID: {best['item']['id']})"
             
             # 尝试获取详情，如果失败则回退到基础搜索结果
             details = await self.get_details(str(best["item"]["id"]), media_type, logs=logs)
             if details:
                 details["_score"] = best["score"]
                 return details
             else:
                 # [Fallback] 如果网络错误导致拿不到详情，不要直接放弃！
                 # 归一化搜索结果中的条目，作为兜底元数据返回
                 _log(f"┃   ⚠️ 详情获取失败(网络波动)，已启用元数据自动补全兜底")
                 fallback_norm = TMDBMatcher.normalize(best["item"], media_type_hint=media_type)
                 fallback_norm["_score"] = best["score"]
                 return fallback_norm
        
        _log(f"┗ ❌ 置信度不足 ({best['score']:.1f} < 80)")
        if getattr(logs, "search_plan", None) is not None: logs.search_plan["result"] = f"未命中（最高分 {best['score']:.0f} < 80）"
        return None

    def _build_match_targets(self, cn_name, en_name, cn_queries, original_cn_name=None):
        targets = []
        if cn_name: targets.append(re.sub(r"[^\w]", "", cn_name).upper())
        if original_cn_name and original_cn_name != cn_name:
            targets.append(re.sub(r"[^\w]", "", original_cn_name).upper())
        if en_name: targets.append(re.sub(r"[^\w]", "", en_name).upper())
        if cn_queries and len(cn_queries) > 1: targets.append(re.sub(r"[^\w]", "", cn_queries[1]).upper())
        # [DEBUG] 记录 targets 构建过程
        # _log(f"┃   [DEBUG] _build_match_targets: cn_name='{cn_name}' -> targets[0]='{targets[0] if targets else 'N/A'}'")
        return targets

    async def get_person_details(self, person_id: str, logs: Any = None) -> Optional[Dict]:
        """
        获取人物详情
        """
        cache_key = f"tmdb:person:detail:v6:{person_id}"

        async def _load() -> Optional[Dict]:
            data, success = await self._fetch(f"/person/{person_id}", logs=logs)
            if not success:
                raise UpstreamError(reason="person detail failed")
            if not data:
                return None

            known_for = []
            search_data, _ = await self._fetch("/search/person", {"query": data.get("name", "")}, logs=logs)
            if search_data and search_data.get("results"):
                for person in search_data.get("results", []):
                    if str(person.get("id")) == str(person_id):
                        for item in person.get("known_for", []):
                            media_type = item.get("media_type", "tv")
                            norm = TMDBMatcher.normalize(item, media_type_hint=media_type)
                            known_for.append({
                                **norm,
                                "poster_path": self._proxy_img(item.get("poster_path")),
                                "backdrop_path": self._proxy_img(item.get("backdrop_path"), "w1280"),
                                "media_type": media_type
                            })
                        break

            return {
                "id": data.get("id"),
                "name": data.get("name"),
                "original_name": data.get("original_name"),
                "profile_path": self._proxy_img(data.get("profile_path"), "w500"),
                "biography": data.get("biography"),
                "birthday": data.get("birthday"),
                "deathday": data.get("deathday"),
                "place_of_birth": data.get("place_of_birth"),
                "popularity": data.get("popularity"),
                "known_for_department": data.get("known_for_department"),
                "gender": data.get("gender"),
                "imdb_id": data.get("imdb_id"),
                "homepage": data.get("homepage"),
                "also_known_as": data.get("also_known_as", []),
                "known_for": known_for
            }

        return await _TMDB_CACHE.fetch(key=cache_key, loader=_load, ttl_hours=24 * 7, tag=f"tmdb:person:{person_id}", logs=logs)

    async def get_person_credits(self, person_id: str, logs: Any = None) -> Dict:
        """
        获取人物参演作品列表
        """
        cache_key = f"tmdb:person:credits:v4:{person_id}"

        async def _load() -> Optional[Dict]:
            data, success = await self._fetch(f"/person/{person_id}/combined_credits", logs=logs)
            if not success:
                raise UpstreamError(reason="person credits failed")
            if not data:
                return None

            cast_list = []
            for item in data.get("cast", []):
                media_type = item.get("media_type", "tv")
                norm = TMDBMatcher.normalize(item, media_type_hint=media_type)
                cast_list.append({
                    **norm,
                    "poster_path": self._proxy_img(item.get("poster_path")),
                    "backdrop_path": self._proxy_img(item.get("backdrop_path"), "w1280"),
                    "character": item.get("character"),
                    "media_type": media_type
                })
            cast_list.sort(key=lambda x: (x.get("release_date") or x.get("first_air_date") or ""), reverse=True)

            crew_list = []
            for item in data.get("crew", []):
                media_type = item.get("media_type", "tv")
                norm = TMDBMatcher.normalize(item, media_type_hint=media_type)
                crew_list.append({
                    **norm,
                    "poster_path": self._proxy_img(item.get("poster_path")),
                    "backdrop_path": self._proxy_img(item.get("backdrop_path"), "w1280"),
                    "job": item.get("job"),
                    "department": item.get("department"),
                    "media_type": media_type
                })
            crew_list.sort(key=lambda x: (x.get("release_date") or x.get("first_air_date") or ""), reverse=True)
            return {"cast": cast_list, "crew": crew_list}

        res = await _TMDB_CACHE.fetch(key=cache_key, loader=_load, ttl_hours=24 * 7, tag=f"tmdb:credits:{person_id}", logs=logs)
        return res if res is not None else {"cast": [], "crew": []}

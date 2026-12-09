### 数据源缓存逻辑（Bangumi / TMDB）

> 本文完整说明系统对 **Bangumi（BGM）** 与 **TMDB** 两个元数据源的：接口功能、缓存架构、失效与降级策略、以及从「API 请求开始」到「返回数据」的完整流程。
>
> 目标：**API 正常时快、API 挂了也能用旧数据**；所有数据源访问都经统一入口（统一代理、超时、鉴权、缓存、熔断），不在业务代码里散写 `httpx`。

---

## 一、总览：四层结构

```
┌───────────────────────────────────────────────────────────────┐
│ L1  进程内内存微缓存        dict，5 分钟                        │
├───────────────────────────────────────────────────────────────┤
│ L2  discover_cache（数据库）  每个接口各自 TTL（见接口表）        │
│     过期后旧行仍保留，可被"陈旧降级"使用                          │
├───────────────────────────────────────────────────────────────┤
│ L3  永久数据仓库（仅特定场景）                                   │
│     · bangumi_raw_cache      完结超 30 天番的原始响应（永久）     │
│     · metadata.tmdb_deep_meta TMDB「满血版」深度档案（永久）      │
├───────────────────────────────────────────────────────────────┤
│ L4  官方 API    api.bgm.tv  /  api.themoviedb.org              │
└───────────────────────────────────────────────────────────────┘
```

> 核心理念：
> - **L2 过期 ≠ 删数据**：过期只是"不再新鲜"，旧值仍留着，API 挂了时用来**降级兜底**。
> - **只有"从没成功拉过"的冷启动 + 拉取失败**，才真正返回空/None。
> - BGM 与 TMDB **共用同一套缓存引擎代码**，但**熔断/并发状态各自独立**，互不拖累。

---

## 二、API 接口说明（每个接口是做什么的）

### 2.1 Bangumi 接口（`BangumiProvider`）

> 官方基址：`https://api.bgm.tv`。以下方法都是"统一入口"，内部走同一个缓存引擎。

| 方法 | 对应官方端点 | 这个接口是干什么的 | 典型调用方 | 缓存 |
|---|---|---|---|---|
| `get_subject_details(id)` | `GET /v0/subjects/{id}` | 取条目**详情元数据**（标题/简介/海报/评分/标签/platform/总集数；可选 cast 角色）。**最常用**，几乎每个功能都会用 | 订阅、通知、日历、识别补全、季节表等 | 7 天 |
| `get_episodes(id, type)` | `GET /v0/episodes` | 取条目的**章节/剧集列表**（第几话、标题、播出日）。AniBT 的 `_lookup_episode_base` 靠它做集号映射 | 识别模块、AniBT、季节信息 | 7 天 |
| `get_related_subjects(id)` | `GET /v0/subjects/{id}/subjects` | 取**相关条目**（续集/前传等关系链），分季模块用它递归收集整个系列 | 番剧分季 | 7 天 |
| `get_subject_aliases(id)` | （复用 `/v0/subjects/{id}`） | 从 infobox 抽**别名**（罗马音/汉字/英文），用于跨文字匹配 TMDB 季名 | 识别引擎 | 走 raw 入口（完结番永久） |
| `get_calendar()` | `GET /calendar` | 取**每日放送表**（今天各星期播什么），用于"追番日历" | 日历页 | 24h |
| `discover(params)` | `GET /v0/subjects` 或 `POST /v0/search/subjects` | **发现/搜索**：纯浏览用 GET（按 rank/date 排序），带筛选用 POST 搜索 | 探索页 | 首页 24h / 其它页 6h |
| `get_seasonal_anime(year, season)` | （本地 `bangumi_data_item` 表 + 详情补全） | 按季度返回**番剧列表**（海报/评分靠 `get_subject_details` 补） | 季度表页 | 24h（本地重算缓存） |
| `get_calendar_from_local()` | （本地 `bangumi_data_item` 表） | 用本地数据生成**每日放送表**，不调 BGM `/calendar` | 日历页（本地版） | 24h（本地重算缓存） |
| `search_subject(keyword)` | `POST /v0/search/subjects` | **识别用搜索**，按关键词找候选条目 | 识别引擎 | **不缓存** |
| `map_to_tmdb(bgm_item, ...)` | （BGM→TMDB 映射） | 把 BGM 条目**对撞成 TMDB 条目**（先查本地映射表，再算法匹配） | 识别引擎 | 走 TMDB 缓存 |

### 2.2 TMDB 接口（`TMDBProvider`）

> 官方基址：`https://api.themoviedb.org/3`。

| 方法 | 对应官方端点 | 这个接口是干什么的 | 典型调用方 | 缓存 |
|---|---|---|---|---|
| `get_subject_details(id, type)` / `get_details` | `GET /{type}/{id}?append_to_response=credits,external_ids,images` | 取**详情**（标题/简介/海报/评分/类型/季列表/cast/剧照/imdb_id）。核心最常用 | 订阅、通知、识别、详情页、RSS 探测 | 7 天 |
| `get_subject_raw(id, type, lang)` | `GET /{type}/{id}` | 取**原始 JSON**（含 `seasons` 原始字段），支持多语言 | 订阅填季、AI 工具多语言季名、渲染重定向 | 7 天 |
| `get_season_episodes(id, season)` | `GET /tv/{id}/season/{n}` | 取**某季的剧集列表**（每集标题/播出日/剧照/时长） | 订阅追集、日历、分季 | 6h |
| `discover(type, params)` | `GET /discover/{type}` | **发现/浏览**（聚合 3 页=60 条），按热度/评分排序 | 探索页、启动预热 | 首页 24h / 其它页 6h |
| `get_trending()` | `GET /discover/movie` + `/discover/tv` | 取**热门动画**（电影+剧集交替合并，取前 20） | 首页/探索 | 12h |
| `get_popular(type)` | `GET /discover/{type}` | 取**高热度**动画列表 | 首页/探索 | 24h |
| `get_recommendations(id, type)` | `GET /{type}/{id}/recommendations` | 取**相似推荐**（前 10 条） | 详情页 | 24h |
| `search(q, year, type)` | `GET /search/{type}` | **搜索**（单类型），支持年份重试 | 探索页、BGM→TMDB 映射、识别 | 6h（识别时 `use_cache=False` 不走缓存） |
| `search_multi(q, year)` | `GET /search/multi` | **多类型搜索**（电影+剧集） | AI 工具、探索、识别 | 6h（识别时 bypass） |
| `_get_alt_titles(id, type)` | `GET /{type}/{id}/alternative_titles` | 取**别名表**，用于模糊命中复核/跨语言 | 识别复核 | 6h |
| `get_person_details(id)` | `GET /person/{id}` + `/search/person` | 取**人物详情**（简介/生日/作品） | 人物页 | 7 天 |
| `get_person_credits(id)` | `GET /person/{id}/combined_credits` | 取**人物参演作品**（cast/crew） | 人物页 | 7 天 |
| `smart_search` / `smart_search_multi` | 内部调用 `search`/`search_multi` + `get_details` | **识别用组合搜索**：多查询词检索候选→详情核验打分。检索**不吃缓存**，详情吃缓存 | 识别引擎 | 搜索不缓存 / 详情缓存 |

### 2.3 另外两类（不属于上面 provider 缓存）

| 项 | 是什么 | 缓存 |
|---|---|---|
| `tmdbmatefull` 满血仓库 | 抓 TMDB 全量字段（translations/keywords/credits…）写入 `metadata.tmdb_deep_meta` | **永久**（唯一保留的直连 TMDB，属数据仓库写入器） |
| 图片代理 `/api/system/img` | 代理下载 `image.tmdb.org` 海报/剧照 | **磁盘缓存** `data/tmp/tmdbimg`，7 天 |

---

## 三、详细流程图

> 说明：指南用 marked 渲染，不支持 Mermaid，故用等宽 ASCII 流程图（在代码块内，任何环境都能显示）。

### 3.1 通用缓存请求决策流程（总图）

```
业务调用某个接口  e.g. get_subject_details(id)
        │
        ▼
┌───────────────────────────────────────────────┐
│ ① cache_engine.fetch(key, loader, ttl, ...)    │
└───────────────────────────────────────────────┘
        │
        ▼
┌───────────────────────────────────────────────┐
│ ② 读缓存条目 get_discover_cache_entry(key)      │
│    · 先查 L1 内存（5 分钟）                       │
│    · 再查 DB：public.discover_cache              │
│    得到 { content, expire_at, updated_at, fresh }│
└───────────────────────────────────────────────┘
        │
        ▼
   ┌─────────────────────────┐
   │ ③ fresh（未过期）且可用？ │──── 是 ──▶ ㋐ 直接返回缓存（⚡️ 命中）
   └────────────┬────────────┘
                │ 否
                ▼
   ┌─────────────────────────┐
   │ ④ 存在"可接受的旧值"？    │──── 是 ──▶ ㋑ 立即返回旧值（🗄️ 降级）
   └────────────┬────────────┘             + 后台 single-flight 刷新
                │                             （若熔断冷却中则不刷新）
                │ 否
                ▼
   ┌─────────────────────────┐
   │ ⑤ 熔断冷却中？            │── 是 ──▶ 有部分缓存→返回；完全无→None
   └────────────┬────────────┘
                │ 否
                ▼
   ┌─────────────────────────┐
   │ ⑥ 冷启动（完全无缓存）？   │── 是 ──▶ ⑦ 同步执行 loader（见 3.2/3.3）
   └────────────┬────────────┘            成功→写缓存返回；失败→None
                │ 否（有缓存但不满足 accept）
                ▼
        ⑧ 同步刷新一次：成功→返回新数据；失败→返回部分旧值
```

### 3.2 TMDB API 完整取数流程（步骤 1 → N）

以最常用的 `get_subject_details(id, "tv")` 为例，从"调用"到"返回"逐步：

```
步骤1  业务层调用：TMDBProvider().get_subject_details(tmdb_id, "tv")
        │
        ▼
步骤2  组装缓存键：cache_key = "tmdb:detail:v6:tv:{tmdb_id}"
        （key 里的 v6 是结构版本号，结构变化时递增以作废旧缓存）
        │
        ▼
步骤3  进入 _TMDB_CACHE.fetch(key, loader, ttl=7天, bypass=not cache_enabled)
        │
        ▼
步骤4  读缓存：L1 内存(5min) → public.discover_cache
        ├─ 新鲜命中 ──▶ 返回缓存（不再请求 TMDB）★结束
        ├─ 过期有旧值 ──▶ 立即返回旧值 + 后台刷新 ★结束（用户不阻塞）
        └─ 无缓存 ──▶ 继续步骤5
        │
        ▼
步骤5  熔断检查：若 TMDB 熔断冷却中（60s→…→900s）→ 不请求，返回旧值/None ★结束
        │
        ▼
步骤6  执行 loader（冷启动同步 / 后台异步同一套）：
        │
        ├─6.1  self._fetch(f"/{type}/{id}", {append_to_response...}, logs)
        │      │
        │      ▼
        │   6.1.1 httpx.AsyncClient GET https://api.themoviedb.org/3/tv/{id}
        │         带 api_key、language、proxy（若配置了 TMDB 代理）
        │      │
        │      ▼
        │   6.1.2 结果分类：
        │         · 200            → 返回 (json, True)   → success=True
        │         · 429 / 5xx      → 返回 (None, False)  → success=False（服务级故障）
        │         · 404 等其它     → 返回 (None, True)   → 软失败
        │         · 超时/连接异常   → 返回 (None, False)  → success=False（服务级故障）
        │      │
        │      ▼
        │   6.2  success=False → 抛 UpstreamError（触发熔断）
        │        data=None（404）→ 返回 None（软失败，不写缓存）
        │      │
        │      ▼
        │   6.3  加工：cast/backdrops/imdb_id/genres/poster 等归一化
        │      │
        │      ▼
        │   6.4  返回加工后的 result 给引擎
        │
        ▼
步骤7  引擎拿到 result：
        · 成功（非 None）→ 清熔断计数 + set_discover_cache(key, result, 7天)（同时回填 L1）
        · UpstreamError → 记录失败、加长冷却，返回 None（若有旧值则用旧值）
        │
        ▼
步骤8  返回业务层（新数据 / 旧缓存 / None）
```

> 关键点：**步骤4 命中就结束（不打 TMDB）**；只有走到步骤6 才会真正请求官方 API。

### 3.3 Bangumi API 完整取数流程（步骤 1 → N）

以 `get_episodes(id, type)`（AniBT 集号映射用）为例：

```
步骤1  业务层调用：BangumiProvider.get_episodes(bgm_id, episode_type=0)
        │
        ▼
步骤2  缓存键：cache_key = "bangumi:episodes:{bgm_id}:0"
        │
        ▼
步骤3  进入 BGM_CACHE.fetch(key, loader, ttl=7天)
        │
        ▼
步骤4  读缓存（L1 5min → public.discover_cache）
        ├─ 新鲜命中 ──▶ 返回 ★结束
        ├─ 过期有旧值 ──▶ 返回旧值 + 后台刷新 ★结束
        └─ 无缓存 ──▶ 步骤5
        │
        ▼
步骤5  熔断检查（BGM 独立熔断）→ 冷却中则不请求 ★结束
        │
        ▼
步骤6  执行 loader：_fetch_episodes_raw(id, strict=True)
        │
        ├─6.1  查"是否完结超过 30 天" is_long_ended(id)
        │       （依据 public.bangumi_data_item.end，LONG_ENDED_DAYS=30）
        │      │
        │      ├── 是（长完结番）：
        │      │     · 查 public.bangumi_raw_cache.episodes_data
        │      │       ├─ 命中 → 直接返回原始响应 ★（完全不请求官方 API）
        │      │       └─ miss → 请求官方 → 成功后写入 bangumi_raw_cache（永久）
        │      │
        │      └── 否（在播/新番）：直接请求官方
        │
        ├─6.2  请求 GET https://api.bgm.tv/v0/episodes?subject_id=..&type=..&limit=100
        │      带 User-Agent、Bearer token、proxy（若配置）
        │      │
        │      ▼
        │   结果分类：
        │     · 200            → 正常
        │     · 429 / 5xx / 网络异常 → 抛 UpstreamError（触发熔断）
        │     · 404 等其它     → None（软失败）
        │
        ▼
步骤7  成功 → set_discover_cache（7 天）；失败 → UpstreamError → 熔断/降级
        │
        ▼
步骤8  返回业务层
```

### 3.4 识别流程：搜索 vs 详情（缓存差异）

```
识别流程（pipeline/matcher.py）
        │
        ▼
 smart_search / smart_search_multi
        │
        ├─ 候选检索：search(..., use_cache=False) / search_multi(..., use_cache=False)
        │     └─ bypass=True → 不读不写缓存、不记熔断
        │        → 每次实时 GET /search/{type}（带 MAX_RETRIES 重试）
        │        → 挂了重试后中止（返回空）
        │
        └─ 选定候选后：get_details(id, type)
              └─ 正常走缓存（tmdb:detail:v6:...，7 天 + 降级 + 熔断）
```

> 一句话：**识别要"新鲜候选"→ 搜索实时不缓存；候选详情可复用 → 缓存。**

---

## 四、通用缓存引擎机制（`cache_engine`）

代码：`backend/recognition/data_provider/cache_engine.py`

### 4.1 命名空间：一套引擎、多份独立状态

| 数据源 | 命名空间 |
|---|---|
| Bangumi | `BGM_CACHE = get_namespace("bangumi")` |
| TMDB | `_TMDB_CACHE = get_namespace("tmdb")` |

**熔断/并发表按命名空间隔离**：BGM 挂了只冷却 BGM，TMDB 照常，反之亦然。

### 4.2 失败分级

| 情况 | loader 表现 | 引擎处理 |
|---|---|---|
| 成功（含合法空结果） | 正常返回 | 清熔断、写缓存、返回 |
| 服务级故障（网络/超时/5xx/429） | 抛 `UpstreamError` | 打开/加长熔断，降级或 None |
| 软失败（404/空壳） | 返回 `None` | 不写缓存、不算故障，直接 None |

### 4.3 熔断退避

连续失败冷却 **60s → 120s → 240s → … → 封顶 900s**；冷却期跳过请求；任意成功即清零恢复。

### 4.4 SWR + Single-Flight

- 过期时**先秒回旧值**，后台刷新，用户不阻塞。
- 同一 key 同时至多一个刷新任务，避免缓存击穿。

### 4.5 策略参数

| 参数 | 默认 |
|---|---|
| `DEFAULT_TTL_HOURS` | 168（7 天） |
| `BACKOFF_BASE_SECONDS` | 60 |
| `BACKOFF_MAX_SECONDS` | 900 |
| `SWR_DEFAULT` | True |

### 4.6 bypass

`fetch(..., bypass=True)` → 完全跳过缓存、直接跑 loader（失败返回 None，不记熔断）。识别搜索即用此模式。

---

## 五、存储层：三张表 + L1

| 存储 | 表 / 位置 | 生命周期 | 用途 |
|---|---|---|---|
| L1 内存微缓存 | 进程内 `_L1_CACHE` | 5 分钟 | DB 之上的进程内加速 |
| discover_cache | `public.discover_cache` | 按接口 TTL，过期行仍保留 | 所有 BGM/TMDB 结构化接口缓存 |
| bangumi_raw_cache | `public.bangumi_raw_cache` | **永久** | 完结超 30 天番的原始响应 |
| tmdb_deep_meta | `metadata.tmdb_deep_meta` | **永久** | TMDB「满血版」深度档案 |

- 写：`set_discover_cache(key, data, expire_hours)`（写 L1 + DB）
- 读新鲜：`get_discover_cache(key)`（未过期才返回）
- 读含过期（供降级）：`get_discover_cache_entry(key)`（返回 `fresh` 标记）

---

## 六、Bangumi 缓存细节

### 6.1 TTL 汇总

| 接口 | key | 新鲜期 |
|---|---|---|
| `get_episodes` | `bangumi:episodes:{id}:{type}` | 7 天 |
| `get_related_subjects` | `bangumi:related:{id}` | 7 天 |
| `get_subject_details` | `bangumi:detail:{id}` | 7 天 |
| `get_calendar` | `bangumi:calendar` | 24h |
| `discover` | `bangumi:discover:{hash}` | 首页 24h / 其它 6h |
| `get_seasonal_anime` | `bangumi:seasonal:v2:{year}:{season}` | 24h（本地重算） |
| `get_calendar_from_local` | `bangumi:calendar_local:v2` | 24h（本地重算） |
| 分季·搜索 | `bangumi:seasonsplit:search:{hash}` | 24h |
| 分季·原始条目 | `bangumi:seasonsplit:subject:{id}` | 7 天 |

### 6.2 完结番永久缓存（bangumi_raw_cache）

- `is_long_ended(id)`：`bangumi_data_item.end` 距今 > 30 天。
- 长完结番：`_fetch_subject_raw / _fetch_episodes_raw / _fetch_characters_raw` 优先读 `bangumi_raw_cache`（`subject_data / episodes_data / characters_data`），命中即返回、不再请求官方；未命中才请求并永久写入。
- 在播/新番：无永久 raw 缓存，靠 7 天 + 降级兜底。

---

## 七、TMDB 缓存细节

### 7.1 配置项（设置 → TMDB → 识别在线请求 → cache）

| 配置键 | 默认 | 说明 |
|---|---|---|
| `enabled` | true | TMDB 结构缓存总开关 |
| `search_ttl_hours` | 6 | 搜索 |
| `detail_ttl_hours` | 168（7天） | 详情 / 原始详情 |
| `season_ttl_hours` | 6 | 季集 |
| `alt_titles_ttl_hours` | 6 | 别名表 |

> `enabled=false` 时，受控接口走 `bypass`（实时、不读不写缓存）。

### 7.2 `_fetch` 语义

```python
data, success = await self._fetch(endpoint, params, logs)
# success=False → 网络级失败（超时/连接失败/429/5xx）→ 熔断降级
# success=True 且 data=None → 404 等软失败（不写缓存）
```

### 7.3 `get_subject_raw`（原始详情统一入口）

- 返回 TMDB 原始 JSON（含 `seasons`），带缓存（`tmdb:rawsub:...`，7 天）。
- `lang` 支持多语言（`en-US`/`ja-JP`），各自独立缓存键。
- 服务于：订阅填季接口、AI 工具多语言季名、渲染规则的 TMDB 身份重定向。

### 7.4 `smart_search` 不吃缓存

内部候选检索 `search(..., use_cache=False)` → bypass 实时请求（带重试）；选定后 `get_details` 走缓存。

---

## 八、永久数据仓库（TMDB 满血版）

- 表：`metadata.tmdb_deep_meta`（全量字段）。
- 写入：`tmdbmatefull` 的 `TmdbFullIngestor.fetch_raw()` 直连 `api.themoviedb.org` → `save_to_db()`。
- 跳过：`fetch_and_ingest(force=False)` 且已存在且有 `genre_ids` → 跳过；`force=True` 重抓。
- 消费：离线识别、识别补全（enricher/season）、渲染重定向（先查永久档案，miss 用 `get_subject_raw` 取再回写）。
- 这是**唯一保留的直连 TMDB**（数据仓库写入器，不走 TTL 缓存）。

---

## 九、图片代理（不是 API）

- `/api/system/img?path=...` → 拉 `https://{tmdb_image_domain}/t/p/...`（默认 `image.tmdb.org`）。
- 磁盘缓存 `data/tmp/tmdbimg/{size}/...`，`Cache-Control: max-age=604800`（7 天）。
- 属图片 CDN 缓存，与 `discover_cache` 两套体系。

---

## 十、日志、排查与强制刷新

### 10.1 日志含义

| 日志 | 含义 |
|---|---|
| `⚡️ 缓存命中` | 新鲜缓存直接返回 |
| `🗄️ 降级使用旧缓存 (... 已陈旧 N 天)` | 缓存过期 + 上游失败/冷却，改用旧值 |
| `⏳ 熔断冷却中...` | 熔断期跳过上游请求 |
| `🔄 刷新成功 / 后台刷新` | 后台 single-flight 刷新成功回填 |
| `上游失败(...)，冷却 60s（第 1 次）` | 服务级故障，熔断打开 |

### 10.2 强制刷新 / 清理

```sql
-- 让某条 BGM 详情重新拉取
DELETE FROM public.discover_cache WHERE key = 'bangumi:detail:505550';
-- 让某完结番永久 raw 缓存失效
DELETE FROM public.bangumi_raw_cache WHERE bgm_id = 505550;
-- 清理某类 TMDB 缓存
DELETE FROM public.discover_cache WHERE key LIKE 'tmdb:detail:%';
-- 重抓 TMDB 满血档案
DELETE FROM metadata.tmdb_deep_meta WHERE tmdb_id = 123 AND media_type = 'tv';
```

> `discover_cache` 过期行不会自动删除（用于降级兜底）；非必要不要 `DELETE FROM public.discover_cache;`（会丢失全部兜底数据）。

---

## 十一、参数与代码位置速查

| 项目 | 位置 |
|---|---|
| 缓存引擎（策略/熔断/SWR） | `backend/recognition/data_provider/cache_engine.py` |
| BGM 命名空间（兼容层） | `backend/recognition/data_provider/bangumi/cache_layer.py` |
| BGM 统一入口 | `backend/recognition/data_provider/bangumi/client.py` |
| TMDB 统一入口 | `backend/recognition/data_provider/tmdb/client.py` |
| 存储/表操作 | `backend/metadata/meta_cache.py` |
| TMDB 满血仓库 | `backend/tmdbmatefull/` |
| 图片代理 | `backend/routers/system.py`（`/api/system/img`） |

---

## 十二、FAQ

**Q1：缓存过期后再次访问，会重新请求官方 API 吗？**
会。但**先秒回旧值**再后台刷新；若此时官方挂了就**继续用旧值**（无限期兜底），冷却期内不再反复请求。

**Q2：官方 API 挂了会返回空吗？**
只要**曾成功拉取过**就返回旧缓存（日志带"已陈旧 N 天"）；只有**从未成功拉取过**的冷启动 + 失败才返回空/None。

**Q3：BGM 和 TMDB 的熔断会互相影响吗？**
不会，两者是独立命名空间，熔断/并发互不干扰。

**Q4：完结老番为什么几乎不打 API？**
`bangumi_raw_cache` 永久保存完结超 30 天番的原始响应，命中即返回。

**Q5：识别时 TMDB 搜索为什么每次都打 API？**
识别要"最新候选"，搜索被设计为 `use_cache=False`（bypass）；只有候选详情走缓存。

**Q6：改了缓存策略要改很多地方吗？**
不用。默认 TTL、熔断曲线、SWR 开关集中在 `cache_engine.py`；各接口 key/TTL 在各自 `client.py` 就近维护。

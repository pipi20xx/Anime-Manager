### AniBT 站点源配置指引

> 一句话：AniBT（anibt.net）的官方 RSS 自带 `bgmId / animeTitle / episode / 制作组 / 分辨率 / 字幕语言` 等结构化标签。把订阅源类型选为「AniBT 站点源」后，系统直接采用这些**站点标签直填**识别结果（跳过 TMDB/Bangumi 联网识别），新番没有 TMDB 记录也能正常下载与重命名。

---

## 1. 与普通 RSS 源的区别

| | 普通 RSS 源 | AniBT 站点源 |
| :--- | :--- | :--- |
| 解析方式 | feedparser 解析标题/link | 解析 `anibt:*` + `<torrent>` 命名空间 |
| 识别流程 | 联网 TMDB/Bangumi 识别标题 | **站点标签直填，跳过联网识别** |
| 身份 | `tmdb_id` | `bgm_id` 一等身份（有 tmdb 时兼容） |
| 新番无 TMDB 记录 | 识别失败/卡匹配 | 正常下载 + 按 `animeTitle` 重命名 |

---

## 2. 配置方式

入口：订阅页 → 订阅源 → 新增订阅源。

1. **来源类型** 选「AniBT 站点源」；
2. **Bangumi ID（bgmId）**：填番剧的 Bangumi ID（如 `614640`）；留空 = 全局源（全站最新发布，建议搭配前置包含词 / 下载规则使用）；
3. **字幕组（可选）**：从下拉框搜索选择（数据来自 AniBT 字幕组目录 `GET /api/subtitle-groups`，缓存 7 天，选项显示「名称 · slug · 发布数」）；留空 = 该番全部字幕组；
4. RSS 地址自动生成：
   - 全局：`https://anibt.net/rss/magnets.xml`
   - 按番+组：`https://anibt.net/rss/anime.xml?bgmId=614640&groupSlug=nix-raws`
5. 打开「种子清单复用」开关（推荐）——AniBT 永远提供直链 `.torrent`，推送成功必写清单，整理时直接复用冻结的 `animeTitle/episode/bgm_id` 重命名。

---

## 3. 站点标签 → 项目 8 规格字段映射

| AniBT 标签 | 项目字段 | 示例 |
| :--- | :--- | :--- |
| `resolution` | 分辨率 | `1080p` → `1080P` |
| `groupName` | 制作组 | `Nix-Raws` |
| `customTag=AVC/HEVC/AV1` | 视频编码 | `AVC` → `H.264` |
| `customTag=AAC/EAC3/FLAC/Opus` | 音频编码 | `AAC` → `AAC` |
| `customTag=WEB-DL/BD/Remux` | 介质来源 | `WEB-DL` → `WEB-DL` |
| `customTag=CR/ABEMA/B-Global` | 发布平台 | `CR` → `Crunchyroll` |
| `subtitle` + `language` | 字幕语言 | `INTERNAL`+`CHS` → `简体内封` |
| `subtitle=NONE` | 字幕语言 | → `无字幕`（可在匹配条件里显式筛选） |
| `subtitle` 有值、`language` 缺失 | 字幕语言 | `INTERNAL`→`内封`、`EMBEDDED`→`内嵌`、`EXTERNAL`→`外挂` |

未识别的 `customTag` 不会丢弃，保留在识别快照（`anibt_tags`）中。

---

## 4. 重命名说明（BGM 直通）

AniBT 条目推送时会把以下事实冻结进种子清单库：

- `title` = `anibt:animeTitle`（如 “PSYREN -决战游戏-”）
- `bgm_id`、`episode`、`season=1`、`team`、`resolution`、`subtitle` …

整理任务命中种子清单后**直接复用**这些冻结事实重命名，不再联网识别。日志显示：

```
✅ 识别成功（种子清单复用·保存路径·BGM 直通，跳过联网识别）: PSYREN -决战游戏- | 剧集 S1E7 (ID: BGM: 614640)
```

> 季号说明：Bangumi 条目没有“季”概念，AniBT 直通重命名的 `season` 固定为 1、集号为绝对集号。对新番完全正确；跨季长篇建议等有 TMDB 记录后走常规识别/洗版。

> **集号自动回卷与年份填充（无需手动配置）**
>
> AniBT RSS 条目带的是「发布组连续编号」（跨季时可能发 49-60），而 BGM 身份按本季 1-12 算。系统会自动做回卷，规则：
>
> ```
> 组号 ≤ 回卷基数        → 保持不变
> 组号 > 回卷基数        → ((组号-1) % 回卷基数) + 1
> 例：基数 12 时，49 → 1，60 → 12，9 → 9；区间 49-60 → 1-12
> ```
>
> 回卷基数与年份按以下**三级链路**获取（逐级兜底，全部缓存，失败不阻塞主流程）：
>
> | 级 | 来源 | 缓存 | 提供 |
> | :-- | :--- | :--- | :--- |
> | ① | AniBT 季度目录 `GET /api/seasons/anime` | 本地表 `anibt_season_cache`，7 天 | `episodes`（本季总集数）+ `year`（seasonYear） |
> | ② | AniBT 定向查询 `GET /api/seasons/anime?bgmId=xxx` | 同上，7 天 | 同 ①（用于不在当前季度目录里的旧番/跨季番） |
> | ③ | 项目内 BGM 统一 API（BangumiProvider） | 项目自带 7 天应用缓存 + 完结番永久缓存 | `episodes`（BGM `total_episodes`）+ `year`（`release_date` 年份） |
>
> - 年份写入 `{year}`，重命名模板可用；
> - 该回卷在 AniBT 解析阶段完成，**对追剧订阅与下载规则两条路径都生效**；
> - 全链路失败时按原始集号、无年份处理，不影响下载。

---

## 5. 日志怎么看

| 日志 | 含义 |
| :--- | :--- |
| `🧩 AniBT 站点标签直填: … (BGM: 614640)` | RSS 刷新时站点标签直填成功 |
| `🧩 种子清单: 已写入 …` | 推送后清单写入成功 |
| `✅ 识别成功（种子清单复用·…·BGM 直通）` | 整理命中清单并复用冻结事实 |
| `🧩 种子清单未命中，回退常规识别` | 未命中清单（AniBT 直链必写清单，通常不会出现） |

后台日志（日志控制台）：

| 日志 | 含义 |
| :--- | :--- |
| `[anibt] 季度目录已更新：N 个条目` | 季度目录（集数回卷/年份）缓存刷新成功 |
| `[anibt] 字幕组目录已更新：N 个组` | 字幕组下拉数据缓存刷新成功 |
| `[anibt] 按 bgmId=xxx 定向查询失败，尝试 BGM 兜底` | AniBT 定向查询失败，自动切到项目内 BGM API |

---

## 6. 常见问题

**Q1：AniBT 源一定要填 bgmId 吗？**
不必。留空即订阅全局源 `https://anibt.net/rss/magnets.xml`，每条发布仍自带 `bgmId`，照常直填；建议用前置包含词 / 下载规则限定范围。

**Q2：追剧订阅怎么和 AniBT 联动？**
AniBT 条目按 `bgm_id` 匹配订阅的 `bangumi_id`（订阅里已存在该字段）。订阅按 Bangumi ID 创建即可追更、洗版。

**Q3：AniBT 条目的字幕语言 NONE 会怎样？**
映射为 `无字幕`，会写入 `subtitle` 字段，可在订阅/规则的「字幕语言」条件里显式筛选；原始 `anibt:subtitle=NONE` 保留在识别快照中。

**Q4：字幕组下拉的数据从哪来？**
来自 AniBT 字幕组目录 `GET /api/subtitle-groups`（缓存 7 天，失败沿用旧缓存）。打开订阅源编辑弹窗时加载，按发布数倒序，可搜索；留空 = 该番全部字幕组。

**Q5：集号自动回卷会影响非 AniBT 源吗？**
不会。回卷只发生在「AniBT 站点源」的解析阶段；普通 RSS 源即使填了 AniBT 地址，也按通用源处理，不解析结构化标签、不做回卷。

**Q6：TMDB 屏蔽会影响 AniBT 源吗？**
不会。AniBT 条目走 bgm 身份、无 `tmdb_id`，TMDB 屏蔽（精确作品级、资源条件级、全局条件）都以 `tmdb_id` 存在为前提，对 AniBT 条目不生效。

---

## 7. 详情页「搜索 AniBT」种子浏览（一次性下载）

入口：番剧详情页 → 操作区「搜索 AniBT」→ 独立页面 `/anibt/:bgmId`。

两步流程：
1. **选择种子**：按**制作组**卡片分组展示，进入某个组查看该组种子卡片并多选；组卡片上的「拼接获取完整数据」会用 `anime.xml?bgmId=&groupSlug=` 单独重拉该组，补全因站点 RSS 上限缺失的条目。
2. **设置与预览**：左侧预览每个种子的识别事实与文件清单（`.torrent` 解析），右侧设置下载客户端 / 保存路径 / 分类 / 标签 / 集数偏移；「种子清单模式」默认开启。

> **集号自动归一（本季从 1 开始）**
> 种子浏览页的集号按 Bangumi 章节的 `sort − ep`（本季起点）自动归一成本季 `1..N`：例如第三季 Part.2 站点「第 50 话」显示为「第 1 集」，站点原始号以小字「原号」保留。
> `sort=0`/`ep=0` 的第 0 话不参与锚点。「集数偏移」仅作额外微调，默认留 0。

确认下载后逐条推送到下载客户端（按 info_hash 去重），并写入种子清单，整理时按「种子清单复用·BGM 直通」重命名。数据来源与「补全订阅」同源（AniBT 站点结构化标签），无需 TMDB 识别。

---

## 8. 代理（独立 AniBT 开关）

AniBT 的所有网络请求统一受「设置 → 网络代理设置 → 代理服务 → **AniBT**」独立开关控制（与「RSS 订阅」开关相互独立）：

- **走代理**：AniBT RSS 抓取（RSS 刷新、RSS 探测、订阅直取补全、「搜索 AniBT」浏览、`.torrent` 预览下载），以及**推送时抓取 `.torrent` 写种子清单**（按条目来源判定）；
- **同样走代理**：AniBT 字幕组目录 `GET /api/subtitle-groups`、季度目录 `GET /api/seasons/anime`（含按 bgmId 定向查询）——这两类 API 以前未接代理，现在已纳入；
- **普通源不受影响**：非 AniBT 的 RSS 抓取、`.torrent` 预览/推送抓取仍走「RSS 订阅」开关；磁力链不抓 `.torrent`，不涉及代理。
- 代理地址仍复用全局 `HTTP 代理` 一项，只是新增了按服务勾选。

> 升级说明：老配置里若没有 `anibt` 键，首次加载会**沿用原「RSS 订阅」开关**的值，避免升级后代理突然失效；之后可在设置里单独调整。BGM 兜底请求属 Bangumi 服务，走「Bangumi」开关，不受本开关影响。

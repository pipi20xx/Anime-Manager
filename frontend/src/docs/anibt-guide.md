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
3. **字幕组标识（可选）**：填组 slug（如 `nix-raws`）；留空 = 该番全部字幕组；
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

> **集号自动回卷与年份填充**：系统会缓存 AniBT 季度目录（`GET /api/seasons/anime`，7 天过期），拿到每个 bgmId 的「本季总集数」与「年份（seasonYear）」。当发布组编号跨季（如 49-60）而本季总集数为 12 时，自动映射回 1-12（`((集号-1) % 本季总集数) + 1`）；组号 ≤ 本季总集数时保持不变。条目 bgmId 不在缓存中时，会按 `?bgmId=` 定向查询一次并缓存，因此旧番/跨季番也能补齐集数与年份。无需手动配置。

---

## 5. 日志怎么看

| 日志 | 含义 |
| :--- | :--- |
| `🧩 AniBT 站点标签直填: … (BGM: 614640)` | RSS 刷新时站点标签直填成功 |
| `🧩 种子清单: 已写入 …` | 推送后清单写入成功 |
| `✅ 识别成功（种子清单复用·…·BGM 直通）` | 整理命中清单并复用冻结事实 |
| `🧩 种子清单未命中，回退常规识别` | 未命中清单（AniBT 直链必写清单，通常不会出现） |

---

## 6. 常见问题

**Q1：AniBT 源一定要填 bgmId 吗？**
不必。留空即订阅全局源 `https://anibt.net/rss/magnets.xml`，每条发布仍自带 `bgmId`，照常直填；建议用前置包含词 / 下载规则限定范围。

**Q2：追剧订阅怎么和 AniBT 联动？**
AniBT 条目按 `bgm_id` 匹配订阅的 `bangumi_id`（订阅里已存在该字段）。订阅按 Bangumi ID 创建即可追更、洗版。

**Q3：AniBT 条目的字幕语言 NONE 会怎样？**
映射为 `无字幕`，会写入 `subtitle` 字段，可在订阅/规则的「字幕语言」条件里显式筛选；原始 `anibt:subtitle=NONE` 保留在识别快照中。

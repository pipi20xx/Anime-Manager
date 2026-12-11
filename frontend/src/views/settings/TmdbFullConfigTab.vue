<script setup lang="ts">
/**
 * TmdbFullConfigTab — 系统设置 · TMDB 完整数据
 *
 * 配置 TMDB 完整数据链路的内部设置：
 *  - 抓取：请求语言 / 附加字段 / 超时
 *  - 标题：地区顺序、默认/原始兜底、CN原产原语用原始名、入库即锁定
 *  - 简介：地区顺序、默认兜底
 *  - 自愈：锁定名语言自愈（目标语言 / 触发条件 / 地区顺序 / 追剧自动自愈）
 *
 * 说明：多地区标题/简介来自 append 的 `translations`（一次性返回全语言），
 * 与 language 参数无关；因此 `translations` 为必留项（保存时强制补上）。
 */
import { ref, reactive, onMounted, computed } from 'vue'
import { configApi, userMappingApi } from '@/api'
import { useNotification, useDragSort, useMappingCache } from '@/composables'
import { SectionHeader } from '@/components/common'

defineOptions({ name: 'TmdbFullConfigTab' })

const { success, error: showError } = useNotification()
const { mappingCache, fetchMappingCache } = useMappingCache()

const loading = ref(false)
const saving = ref(false)

const cfg = reactive<any>({ fetch: {}, title: {}, overview: {}, self_heal: { enabled: true }, simplified: { enabled: false }, online: { cache: { enabled: true } } })
const newRegion = reactive<{ title: string; overview: string; heal: string }>({ title: '', overview: '', heal: '' })

const DEFAULT = {
  fetch: { language: 'zh-CN', append_to_response: ['alternative_titles', 'keywords', 'translations', 'credits'], timeout_seconds: 20 },
  title: { region_order: ['CN', 'SG', 'HK', 'TW'], fallback: ['default', 'original'], prefer_original_when_cn_zh: true, lock_on_ingest: true, push_name_to_sytmdb: false },
  overview: { region_order: ['CN', 'SG', 'HK', 'TW'], fallback: ['default'] },
  self_heal: { enabled: true, target_lang: 'zh', trigger: 'ja', region_order: ['CN', 'SG', 'HK', 'TW'], strict_lang: false, auto_on_ingest: false, auto_on_ingest_cooldown_hours: 24 },
  simplified: { enabled: false, mode: 't2s' },
  online: { language: 'zh-CN', search_language: 'zh-CN', timeout_seconds: 10, append_to_response: ['credits', 'external_ids', 'images'], include_image_language: 'en,null', cache: { enabled: true, search_ttl_hours: 6, detail_ttl_hours: 168, season_ttl_hours: 6, alt_titles_ttl_hours: 6 } },
}

const languagePresets = ['zh-CN', 'zh-TW', 'zh-HK', 'en-US', 'ja-JP', 'ko-KR']
const appendPresets = ['alternative_titles', 'keywords', 'translations', 'credits', 'videos', 'external_ids', 'images', 'release_dates', 'recommendations']

// 锁定名语言自愈：目标语言 + 触发条件 + 各语言默认候选地区顺序
const targetLangOptions = [
  { title: '中文 (zh)', value: 'zh' },
  { title: '英语 (en)', value: 'en' },
  { title: '日语 (ja)', value: 'ja' },
]
const triggerOptions = [
  { title: '仅日语（锁定名是日语才自愈）', value: 'ja' },
  { title: '任何非目标语言（到目标语言为止）', value: 'non_target' },
]
const REGION_ORDER_BY_LANG: Record<string, string[]> = {
  zh: ['CN', 'SG', 'HK', 'TW'],
  en: ['US', 'GB', 'AU', 'CA', 'NZ'],
  ja: ['JP'],
}
function onTargetLangChange() {
  const def = REGION_ORDER_BY_LANG[String(cfg.self_heal.target_lang || 'zh')]
  if (def) cfg.self_heal.region_order = [...def]
}

// 国家/地区中文名（来自 user_country_mapping 映射缓存，与「档案条件」同源）
const countryOptions = ref<{ title: string; value: string }[]>([])
function countryLabel(code: string | number) {
  const k = String(code || '').toUpperCase()
  return mappingCache.value.countries?.[k] || k
}
async function loadCountries() {
  await fetchMappingCache()
  try {
    const list: any = await userMappingApi.getCountries()
    const arr = Array.isArray(list) ? list : (list?.items || [])
    countryOptions.value = arr
      .map((c: any) => {
        const code = String(c.code || c.id || '').toUpperCase()
        const name = c.name_zh || c.name_en || c.name || code
        return { title: `${name} (${code})`, value: code }
      })
      .filter((o: any) => o.value)
  } catch { /* 忽略，仍可手动输入地区码 */ }
}

function ensureShape() {
  cfg.fetch ||= {}
  cfg.title ||= {}
  cfg.overview ||= {}
  cfg.self_heal ||= {}
  if (!cfg.fetch.language) cfg.fetch.language = 'zh-CN'
  if (!Array.isArray(cfg.fetch.append_to_response) || !cfg.fetch.append_to_response.length) {
    cfg.fetch.append_to_response = [...DEFAULT.fetch.append_to_response]
  }
  if (cfg.fetch.timeout_seconds == null) cfg.fetch.timeout_seconds = 20
  if (!Array.isArray(cfg.title.region_order)) cfg.title.region_order = [...DEFAULT.title.region_order]
  if (!Array.isArray(cfg.title.fallback)) cfg.title.fallback = [...DEFAULT.title.fallback]
  if (cfg.title.prefer_original_when_cn_zh == null) cfg.title.prefer_original_when_cn_zh = true
  if (cfg.title.lock_on_ingest == null) cfg.title.lock_on_ingest = true
  if (cfg.title.push_name_to_sytmdb == null) cfg.title.push_name_to_sytmdb = false
  if (!Array.isArray(cfg.overview.region_order)) cfg.overview.region_order = [...DEFAULT.overview.region_order]
  if (!Array.isArray(cfg.overview.fallback)) cfg.overview.fallback = [...DEFAULT.overview.fallback]
  if (cfg.self_heal.enabled == null) cfg.self_heal.enabled = true
  if (!cfg.self_heal.target_lang) cfg.self_heal.target_lang = 'zh'
  if (!cfg.self_heal.trigger) cfg.self_heal.trigger = 'ja'
  if (!Array.isArray(cfg.self_heal.region_order)) cfg.self_heal.region_order = [...DEFAULT.self_heal.region_order]
  if (cfg.self_heal.strict_lang == null) cfg.self_heal.strict_lang = false
  if (cfg.self_heal.auto_on_ingest == null) cfg.self_heal.auto_on_ingest = false
  if (cfg.self_heal.auto_on_ingest_cooldown_hours == null) cfg.self_heal.auto_on_ingest_cooldown_hours = 24
  cfg.simplified ||= {}
  if (cfg.simplified.enabled == null) cfg.simplified.enabled = false
  if (!cfg.simplified.mode) cfg.simplified.mode = 't2s'
  cfg.online ||= {}
  if (!cfg.online.language) cfg.online.language = 'zh-CN'
  if (!cfg.online.search_language) cfg.online.search_language = cfg.online.language || 'zh-CN'
  if (cfg.online.timeout_seconds == null) cfg.online.timeout_seconds = 10
  if (!Array.isArray(cfg.online.append_to_response) || !cfg.online.append_to_response.length) {
    cfg.online.append_to_response = [...DEFAULT.online.append_to_response]
  }
  if (cfg.online.include_image_language == null) cfg.online.include_image_language = 'en,null'
  cfg.online.cache ||= {}
  if (cfg.online.cache.enabled == null) cfg.online.cache.enabled = true
  if (cfg.online.cache.search_ttl_hours == null) cfg.online.cache.search_ttl_hours = 6
  if (cfg.online.cache.detail_ttl_hours == null) cfg.online.cache.detail_ttl_hours = 168
  if (cfg.online.cache.season_ttl_hours == null) cfg.online.cache.season_ttl_hours = 6
  if (cfg.online.cache.alt_titles_ttl_hours == null) cfg.online.cache.alt_titles_ttl_hours = 6
}

async function fetchConfig() {
  loading.value = true
  try {
    const data = await configApi.getConfig()
    const full = (data && (data as any).tmdb_full) || {}
    const online = (data && (data as any).tmdb_online) || {}
    Object.assign(cfg, JSON.parse(JSON.stringify(full)))
    cfg.online = JSON.parse(JSON.stringify(online))
    ensureShape()
  } catch {
    showError('读取 TMDB 配置失败')
  } finally {
    loading.value = false
  }
}

function removeRegion(list: string[], i: number | string) {
  const idx = Number(i)
  if (!list || Number.isNaN(idx)) return
  list.splice(idx, 1)
}
function addRegion(key: 'title' | 'overview' | 'heal', list: string[]) {
  const v = String(newRegion[key] || '').trim().toUpperCase()
  if (!v) return
  if (!Array.isArray(list)) return
  if (!list.includes(v)) list.push(v)
  newRegion[key] = ''
}

// 三组地区顺序：卡片拖拽排序（复用 RulesTab 同一套 HTML5 拖拽 composable）
const {
  dragIndex: tDragIndex, dragOverIndex: tDragOverIndex,
  onDragStart: tDragStart, onDragOver: tDragOver, onDragEnd: tDragEnd,
} = useDragSort(() => cfg.title.region_order, {
  onSort: (l) => { cfg.title.region_order = (l as string[]) || [] },
})
const {
  dragIndex: oDragIndex, dragOverIndex: oDragOverIndex,
  onDragStart: oDragStart, onDragOver: oDragOver, onDragEnd: oDragEnd,
} = useDragSort(() => cfg.overview.region_order, {
  onSort: (l) => { cfg.overview.region_order = (l as string[]) || [] },
})
const {
  dragIndex: hDragIndex, dragOverIndex: hDragOverIndex,
  onDragStart: hDragStart, onDragOver: hDragOver, onDragEnd: hDragEnd,
} = useDragSort(() => cfg.self_heal.region_order, {
  onSort: (l) => { cfg.self_heal.region_order = (l as string[]) || [] },
})

function setFallback(group: any, hasDefault: boolean, hasOriginal: boolean) {
  const arr: string[] = []
  if (hasDefault) arr.push('default')
  if (hasOriginal) arr.push('original')
  group.fallback = arr
}

const titleFBDefault = computed({
  get: () => (cfg.title?.fallback || []).includes('default'),
  set: (v: boolean) => setFallback(cfg.title, v, (cfg.title?.fallback || []).includes('original')),
})
const titleFBOriginal = computed({
  get: () => (cfg.title?.fallback || []).includes('original'),
  set: (v: boolean) => setFallback(cfg.title, (cfg.title?.fallback || []).includes('default'), v),
})
const overviewFBDefault = computed({
  get: () => (cfg.overview?.fallback || []).includes('default'),
  set: (v: boolean) => { cfg.overview.fallback = v ? ['default'] : [] },
})

async function save() {
  saving.value = true
  try {
    const append = (cfg.fetch.append_to_response || []).map((x: string) => String(x).trim()).filter(Boolean)
    if (!append.includes('translations')) append.push('translations') // 地区顺序的前提，强制保留
    const body = {
      tmdb_full: {
        fetch: {
          language: String(cfg.fetch.language || 'zh-CN').trim() || 'zh-CN',
          append_to_response: append,
          timeout_seconds: Number(cfg.fetch.timeout_seconds) || 20,
        },
        title: {
          region_order: (cfg.title.region_order || []).filter(Boolean),
          fallback: cfg.title.fallback || [],
          prefer_original_when_cn_zh: !!cfg.title.prefer_original_when_cn_zh,
          lock_on_ingest: !!cfg.title.lock_on_ingest,
          push_name_to_sytmdb: !!cfg.title.push_name_to_sytmdb,
        },
        overview: {
          region_order: (cfg.overview.region_order || []).filter(Boolean),
          fallback: cfg.overview.fallback || [],
        },
        self_heal: {
          enabled: !!cfg.self_heal.enabled,
          target_lang: String(cfg.self_heal.target_lang || 'zh').trim() || 'zh',
          trigger: String(cfg.self_heal.trigger || 'ja').trim() || 'ja',
          region_order: (cfg.self_heal.region_order || []).filter(Boolean),
          strict_lang: !!cfg.self_heal.strict_lang,
          auto_on_ingest: !!cfg.self_heal.auto_on_ingest,
          auto_on_ingest_cooldown_hours: Number(cfg.self_heal.auto_on_ingest_cooldown_hours) || 24,
        },
        simplified: {
          enabled: !!cfg.simplified.enabled,
          mode: cfg.simplified.mode || 't2s',
        },
        online: {
          language: String(cfg.online.language || 'zh-CN').trim() || 'zh-CN',
          search_language: String(cfg.online.search_language || cfg.online.language || 'zh-CN').trim() || 'zh-CN',
          timeout_seconds: Number(cfg.online.timeout_seconds) || 10,
          append_to_response: (cfg.online.append_to_response || []).map((x: string) => String(x).trim()).filter(Boolean),
          include_image_language: String(cfg.online.include_image_language || 'en,null').trim() || 'en,null',
          cache: {
            enabled: !!cfg.online.cache?.enabled,
            search_ttl_hours: Number(cfg.online.cache?.search_ttl_hours) || 6,
            detail_ttl_hours: Number(cfg.online.cache?.detail_ttl_hours) || 168,
            season_ttl_hours: Number(cfg.online.cache?.season_ttl_hours) || 6,
            alt_titles_ttl_hours: Number(cfg.online.cache?.alt_titles_ttl_hours) || 6,
          },
        },
      },
    }
    await configApi.saveConfig(body)
    success('TMDB 设置已保存')
    await fetchConfig()
  } catch (e: any) {
    showError(e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

function resetDefaults() {
  Object.assign(cfg, JSON.parse(JSON.stringify(DEFAULT)))
  ensureShape()
  success('已恢复默认值，点击「保存全部修改」生效')
}

onMounted(() => {
  loadCountries()
  fetchConfig()
})
</script>

<template>
  <div v-if="loading" class="d-flex justify-center pa-8">
    <v-progress-circular indeterminate />
  </div>
  <div v-else>
    <!-- 保存 / 恢复默认（与其它系统设置页一致：顶部操作区） -->
    <div class="d-flex justify-end align-center ga-2 mb-4">
      <v-btn variant="tonal" prepend-icon="mdi-restore" @click="resetDefaults">恢复默认</v-btn>
      <v-btn variant="tonal" color="primary" :loading="saving" @click="save" prepend-icon="mdi-content-save-outline">
        保存全部修改
      </v-btn>
    </div>

    <v-alert type="info" variant="tonal" density="compact" class="mb-4">
      修改后对<b>新入库 / 刷新</b>的记录生效；已有记录需通过「元数据资产 → 刷新筛选结果」重新处理才会按新设置更新。
      地区顺序中的标题/简介来自抓取的 <code>translations</code>（一次性返回全语言），与「请求语言」无关；<code>translations</code> 会强制保留。
    </v-alert>

    <!-- ===== 分组一：TMDB 完整数据设置 ===== -->
    <div class="d-flex align-center ga-2 mt-2 mb-1">
      <v-icon color="primary" size="22">mdi-database-cog-outline</v-icon>
      <span class="text-h6 font-weight-bold">TMDB 完整数据设置</span>
    </div>
    <div class="text-caption text-medium-emphasis mb-3">抓取 TMDB 完整档案并写入数据中心 tmdb_deep_meta（抓取语言、标题/简介地区顺序、锁定与自愈）。</div>

    <!-- 抓取 -->
    <v-card class="glass-card mb-4">
      <SectionHeader card-title icon="mdi-cloud-download-outline" title="抓取请求" />
      <v-card-text class="pa-4">
        <v-row density="compact">
          <v-col cols="12" sm="6">
            <v-combobox v-model="cfg.fetch.language" :items="languagePresets" label="入库请求语言 (language)" density="compact" variant="outlined" hide-details hint="仅影响入库主字段（title/name/overview）的默认语言；多地区标题仍来自 translations" persistent-hint />
          </v-col>
          <v-col cols="12" sm="6">
            <v-text-field v-model="cfg.fetch.timeout_seconds" type="number" label="超时（秒）" density="compact" variant="outlined" hide-details />
          </v-col>
        </v-row>
        <div class="text-subtitle-2 font-weight-medium mt-3 mb-1">附加字段（append_to_response）</div>
        <v-combobox v-model="cfg.fetch.append_to_response" :items="appendPresets" label="选择要附加抓取的数据" density="compact" variant="outlined" multiple chips closable-chips hide-details />
        <div class="text-caption text-medium-emphasis mt-1">
          TMDB 详情接口的附加子数据（多选）。常用：
          <b>translations</b>（全语言标题/简介，地区顺序必需，强制保留）、
          <b>alternative_titles</b>（各地区别名）、
          <b>keywords</b>（关键词）、
          <b>credits</b>（演职员）、
          <b>videos</b>（预告/花絮）、
          <b>external_ids</b>（IMDb/TVDB 等外部 ID）、
          <b>images</b>（剧照/海报）、
          <b>release_dates</b>（上映与分级）。
          选得越多，抓取体积与入库耗时越大。
        </div>
      </v-card-text>
    </v-card>

    <!-- 标题 -->
    <v-card class="glass-card mb-4">
      <SectionHeader card-title icon="mdi-format-title" title="标题选择" />
      <v-card-text class="pa-4">
        <div class="text-caption text-medium-emphasis mb-2">地区顺序（越靠前优先级越高；直接拖动卡片调整顺序）。取第一个非空标题，整段采用</div>
        <div class="region-card-grid">
          <div
            v-for="(reg, i) in (cfg.title.region_order as string[])"
            :key="'t-' + reg"
            class="region-card"
            :class="{ 'drag-sorting': tDragIndex === i, 'drag-over': tDragOverIndex === i }"
            draggable="true"
            @dragstart="tDragStart(i, $event)"
            @dragover="tDragOver(i, $event)"
            @dragend="tDragEnd"
          >
            <v-icon size="15" class="region-card__handle">mdi-drag</v-icon>
            <span class="region-card__name">{{ countryLabel(reg) }}</span>
            <span class="region-card__code">{{ reg }}</span>
            <span class="region-card__order">{{ i + 1 }}</span>
            <v-btn icon size="x-small" variant="text" color="error" @click.stop="removeRegion(cfg.title.region_order, i)"><v-icon size="15">mdi-close</v-icon></v-btn>
          </div>
        </div>
        <div class="d-flex ga-2 align-center mt-2 mb-3">
          <v-combobox v-model="newRegion.title" :items="countryOptions" item-title="title" item-value="value" label="添加地区码" density="compact" variant="outlined" hide-details style="max-width: 220px" @keyup.enter="addRegion('title', cfg.title.region_order)" />
          <v-btn size="small" variant="tonal" prepend-icon="mdi-plus" @click="addRegion('title', cfg.title.region_order)">添加</v-btn>
        </div>
        <div class="text-caption text-medium-emphasis mb-1">兜底来源（当上面所有地区槽位都没有标题时才启用）：勾选后按「默认 → 原始」顺序取第一个非空</div>
        <div class="d-flex ga-6 flex-wrap">
          <v-checkbox v-model="titleFBDefault" label="默认（TMDB 主标题 title/name，受「请求语言」影响）" density="compact" hide-details />
          <v-checkbox v-model="titleFBOriginal" label="原始名（作品原始标题 original_title/name）" density="compact" hide-details />
        </div>
        <v-divider class="my-3" />
        <div class="d-flex ga-6 flex-wrap">
          <v-switch v-model="cfg.title.prefer_original_when_cn_zh" label="原产地 CN 且原语言中文时优先用原始名" color="primary" density="compact" hide-details />
          <v-switch v-model="cfg.title.lock_on_ingest" label="入库即锁定名称" color="primary" density="compact" hide-details />
          <v-switch v-model="cfg.title.push_name_to_sytmdb" label="锁定名称时同步写回 SYTMDB" color="primary" density="compact" hide-details />
        </div>
        <div class="text-caption text-medium-emphasis mt-1">写回 SYTMDB 需在「系统设置 → SYTMDB」配置地址/Token；写回失败只告警，不中断入库。</div>
      </v-card-text>
    </v-card>

    <!-- 简介 -->
    <v-card class="glass-card mb-4">
      <SectionHeader card-title icon="mdi-text-box-outline" title="简介选择" />
      <v-card-text class="pa-4">
        <div class="text-caption text-medium-emphasis mb-2">地区顺序（越靠前优先级越高；直接拖动卡片调整顺序）</div>
        <div class="region-card-grid">
          <div
            v-for="(reg, i) in (cfg.overview.region_order as string[])"
            :key="'o-' + reg"
            class="region-card"
            :class="{ 'drag-sorting': oDragIndex === i, 'drag-over': oDragOverIndex === i }"
            draggable="true"
            @dragstart="oDragStart(i, $event)"
            @dragover="oDragOver(i, $event)"
            @dragend="oDragEnd"
          >
            <v-icon size="15" class="region-card__handle">mdi-drag</v-icon>
            <span class="region-card__name">{{ countryLabel(reg) }}</span>
            <span class="region-card__code">{{ reg }}</span>
            <span class="region-card__order">{{ i + 1 }}</span>
            <v-btn icon size="x-small" variant="text" color="error" @click.stop="removeRegion(cfg.overview.region_order, i)"><v-icon size="15">mdi-close</v-icon></v-btn>
          </div>
        </div>
        <div class="d-flex ga-2 align-center mt-2 mb-3">
          <v-combobox v-model="newRegion.overview" :items="countryOptions" item-title="title" item-value="value" label="添加地区码" density="compact" variant="outlined" hide-details style="max-width: 220px" @keyup.enter="addRegion('overview', cfg.overview.region_order)" />
          <v-btn size="small" variant="tonal" prepend-icon="mdi-plus" @click="addRegion('overview', cfg.overview.region_order)">添加</v-btn>
        </div>
        <v-checkbox v-model="overviewFBDefault" label="兜底：默认（TMDB overview）" density="compact" hide-details />
      </v-card-text>
    </v-card>

    <!-- 自愈 -->
    <v-card class="glass-card mb-4">
      <SectionHeader card-title icon="mdi-auto-fix" title="锁定名语言自愈" />
      <v-card-text class="pa-4">
        <v-switch v-model="cfg.self_heal.enabled" label="启用：锁定名不是目标语言时，按目标语言重选标题（取不到则保留原名）" color="primary" density="compact" hide-details class="mb-2" />
        <v-row density="compact" class="mb-2">
          <v-col cols="12" sm="6" md="4">
            <v-select v-model="cfg.self_heal.target_lang" :items="targetLangOptions" label="目标语言" density="compact" variant="outlined" hide-details @update:model-value="onTargetLangChange" />
          </v-col>
          <v-col cols="12" sm="6" md="4">
            <v-select v-model="cfg.self_heal.trigger" :items="triggerOptions" label="触发条件" density="compact" variant="outlined" hide-details />
          </v-col>
        </v-row>
        <v-switch v-model="cfg.self_heal.strict_lang" label="严格匹配目标语言：候选必须真的命中目标语言才采用（关闭则与原行为一致，允许目标语言槽位里的其它语言，如中文地区槽位里的英文）" color="primary" density="compact" hide-details class="mb-2" />
        <v-switch v-model="cfg.self_heal.auto_on_ingest" label="追剧入库时自动自愈：识别到已有档案且锁定名不是目标语言时，自动重新抓取 TMDB 尝试修复（会修改名称）" color="primary" density="compact" hide-details class="mb-2" />
        <v-text-field v-if="cfg.self_heal.auto_on_ingest" v-model="cfg.self_heal.auto_on_ingest_cooldown_hours" type="number" label="自动自愈冷却时间（小时）" density="compact" variant="outlined" hide-details hint="同一条记录两次自动自愈尝试的最小间隔，防止同一批文件重复请求 TMDB" persistent-hint class="mb-2" style="max-width: 260px" />
        <div class="text-caption text-medium-emphasis mb-2">目标语言候选地区顺序（越靠前优先级越高；直接拖动卡片调整顺序，切换目标语言会重置为对应默认值）</div>
        <div class="region-card-grid">
          <div
            v-for="(reg, i) in (cfg.self_heal.region_order as string[])"
            :key="'h-' + reg"
            class="region-card"
            :class="{ 'drag-sorting': hDragIndex === i, 'drag-over': hDragOverIndex === i }"
            draggable="true"
            @dragstart="hDragStart(i, $event)"
            @dragover="hDragOver(i, $event)"
            @dragend="hDragEnd"
          >
            <v-icon size="15" class="region-card__handle">mdi-drag</v-icon>
            <span class="region-card__name">{{ countryLabel(reg) }}</span>
            <span class="region-card__code">{{ reg }}</span>
            <span class="region-card__order">{{ i + 1 }}</span>
            <v-btn icon size="x-small" variant="text" color="error" @click.stop="removeRegion(cfg.self_heal.region_order, i)"><v-icon size="15">mdi-close</v-icon></v-btn>
          </div>
        </div>
        <div class="d-flex ga-2 align-center mt-2">
          <v-combobox v-model="newRegion.heal" :items="countryOptions" item-title="title" item-value="value" label="添加地区码" density="compact" variant="outlined" hide-details style="max-width: 220px" @keyup.enter="addRegion('heal', cfg.self_heal.region_order)" />
          <v-btn size="small" variant="tonal" prepend-icon="mdi-plus" @click="addRegion('heal', cfg.self_heal.region_order)">添加</v-btn>
        </div>
      </v-card-text>
    </v-card>

    <!-- 简繁转换 -->
    <v-card class="glass-card mb-4">
      <SectionHeader card-title icon="mdi-translate" title="简繁转换（繁 → 简）" />
      <v-card-text class="pa-4">
        <v-switch v-model="cfg.simplified.enabled" label="启用：按 OpenCC 将「锁定名称」的繁体转为简体（默认关闭）" color="primary" density="compact" hide-details class="mb-2" />
        <v-row v-if="cfg.simplified.enabled" density="compact">
          <v-col cols="12" sm="4">
            <v-select v-model="cfg.simplified.mode" :items="[{ title: '通用繁→简 (t2s)', value: 't2s' }, { title: '台湾正体→简 (tw2s)', value: 'tw2s' }, { title: '香港繁体→简 (hk2s)', value: 'hk2s' }]" label="转换模式" density="compact" variant="outlined" hide-details />
          </v-col>
        </v-row>
        <div class="text-caption text-medium-emphasis mt-1">
          仅作用于<b>锁定名称 custom_title</b>；<b>不会</b>修改官方标题列、标题索引、简介、以及 full_data 原始数据。
          优先使用 OpenCC（未安装时回退内置 zhconv）。仅对「新入库 / 刷新」的记录生效。
        </div>
      </v-card-text>
    </v-card>

    <!-- ===== 分组二：TMDB 统一入口设置 ===== -->
    <div class="d-flex align-center ga-2 mt-2 mb-1">
      <v-icon color="primary" size="22">mdi-cloud-search-outline</v-icon>
      <span class="text-h6 font-weight-bold">TMDB 统一入口设置</span>
    </div>
    <div class="text-caption text-medium-emphasis mb-3">识别时在线搜索/详情（TMDBProvider）的请求参数与缓存。</div>

    <!-- TMDB 统一入口：识别在线请求（搜索 / 详情 / 缓存） -->
    <v-card class="glass-card mb-4">
      <SectionHeader card-title icon="mdi-cloud-search-outline" title="识别在线（搜索 / 详情 / 缓存）" />
      <v-card-text class="pa-4">
        <div class="text-caption text-medium-emphasis mb-3">
          识别时若本地档案缺失，会调用 TMDB 在线接口（统一入口）做搜索/详情；结果会写入 discover_cache 缓存。这里配置其请求参数与缓存 TTL（不影响上面的「完整数据入库」）。
        </div>
        <v-row density="compact">
          <v-col cols="12" sm="6" md="3">
            <v-combobox v-model="cfg.online.language" :items="languagePresets" label="在线详情语言 (language)" density="compact" variant="outlined" hide-details hint="识别时在线详情请求返回的标题/简介语言" persistent-hint />
          </v-col>
          <v-col cols="12" sm="6" md="3">
            <v-combobox v-model="cfg.online.search_language" :items="languagePresets" label="搜索默认语言 (search_language)" density="compact" variant="outlined" hide-details />
          </v-col>
          <v-col cols="12" sm="6" md="3">
            <v-text-field v-model="cfg.online.timeout_seconds" type="number" label="超时（秒）" density="compact" variant="outlined" hide-details />
          </v-col>
          <v-col cols="12" sm="6" md="3">
            <v-text-field v-model="cfg.online.include_image_language" label="图片语言过滤 (include_image_language)" density="compact" variant="outlined" hide-details hint="仅当附加字段含 images 时生效；逗号分隔 ISO 语言码，null=无语言图，如 en,null（过滤，非排序）" persistent-hint />
          </v-col>
        </v-row>
        <div class="text-subtitle-2 font-weight-medium mt-3 mb-1">附加字段（append_to_response）</div>
        <v-combobox v-model="cfg.online.append_to_response" :items="appendPresets" label="选择要附加抓取的数据" density="compact" variant="outlined" multiple chips closable-chips hide-details />
        <div class="text-caption text-medium-emphasis mt-1">识别在线详情常用：credits（演职员）、external_ids（外部 ID）、images（图片）、videos（预告）。</div>

        <v-divider class="my-3" />
        <div class="text-subtitle-2 font-weight-medium mb-1">缓存（discover_cache）</div>
        <v-switch v-model="cfg.online.cache.enabled" label="启用在线请求缓存（关闭后每次识别都直连 TMDB，不读不写缓存）" color="primary" density="compact" hide-details class="mb-2" />
        <v-row density="compact">
          <v-col cols="6" sm="3">
            <v-text-field v-model="cfg.online.cache.search_ttl_hours" type="number" label="搜索缓存 (小时)" density="compact" variant="outlined" hide-details />
          </v-col>
          <v-col cols="6" sm="3">
            <v-text-field v-model="cfg.online.cache.detail_ttl_hours" type="number" label="详情缓存 (小时)" density="compact" variant="outlined" hide-details />
          </v-col>
          <v-col cols="6" sm="3">
            <v-text-field v-model="cfg.online.cache.season_ttl_hours" type="number" label="季详情缓存 (小时)" density="compact" variant="outlined" hide-details />
          </v-col>
          <v-col cols="6" sm="3">
            <v-text-field v-model="cfg.online.cache.alt_titles_ttl_hours" type="number" label="别名缓存 (小时)" density="compact" variant="outlined" hide-details />
          </v-col>
        </v-row>
        <div class="text-caption text-medium-emphasis mt-1">缓存存于 discover_cache；详情/别名默认 7 天，搜索/季详情默认 6 小时。</div>
      </v-card-text>
    </v-card>
  </div>
</template>

<style scoped>
.region-card-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.region-card {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  border: 1px solid rgba(var(--v-theme-on-surface), 0.16);
  border-radius: 10px;
  background: rgba(var(--v-theme-on-surface), 0.03);
  cursor: grab;
  user-select: none;
  transition: box-shadow 0.15s ease, border-color 0.15s ease, opacity 0.15s ease;
}
.region-card:active {
  cursor: grabbing;
}
.region-card__handle {
  opacity: 0.45;
}
.region-card__name {
  font-weight: 600;
  font-size: 13px;
  min-width: 26px;
}
.region-card__order {
  font-size: 11px;
  opacity: 0.55;
}
.region-card__code {
  font-size: 11px;
  opacity: 0.5;
  font-family: 'JetBrains Mono', 'Consolas', monospace;
}
.region-card.drag-sorting {
  opacity: 0.45;
}
.region-card.drag-over {
  border-color: rgb(var(--v-theme-primary));
  box-shadow: 0 0 0 2px rgba(var(--v-theme-primary), 0.25);
}
</style>

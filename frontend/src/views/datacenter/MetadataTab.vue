<script setup lang="ts">
/**
 * MetadataTab — 元数据资产
 *
 * 功能: 搜索/分页浏览 TMDB 离线库, 编辑弹窗含完整数据展示, 无限滚动, 全量刷新按钮, SYTMDB 同步
 */
import { ref, reactive, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { dataCenterApi } from '@/api'
import { useNotification, useConfirm, getImg, useMappingCache } from '@/composables'
import { AsyncState, EmptyState, DialogTitle, ArchiveCriteriaFields } from '@/components/common'

const { success, error: showError, warning } = useNotification()
const { confirm } = useConfirm()
const { mappingCache, fetchMappingCache, translateIds } = useMappingCache()

// --- 浏览列表 ---
const browserData = ref<any[]>([])
const browserTotal = ref(0)
const browserPage = ref(1)
const browserSearch = ref('')
const browserLoading = ref(false)
const browserHasMore = ref(true)
const BROWSE_PAGE_SIZE = 20

// --- 筛选：媒体类型 / 标题语言（独立控件） + 档案条件（复用 ArchiveCriteriaFields，按作品 TMDB 档案匹配）---
const filters = reactive({
  media_type: undefined as string | undefined,
  title_lang: undefined as string | undefined,
})
const mediaTypeFilter = ref<'all' | 'movie' | 'tv'>('all')
const titleLangFilter = ref<'all' | 'zh' | 'non_zh' | 'ja'>('all')

// 档案条件：流派/公司/关键词/国家/语言/名称/年份，键同二级分类规则 criteria，
// 与「添加屏蔽条目」共用同一个 ArchiveCriteriaFields 组件与匹配口径。
const archiveCriteria = ref<Record<string, any>>({})
const showArchivePanel = ref(false)
let filterTimer: ReturnType<typeof setTimeout> | null = null
let suppressArchiveWatch = false

const titleLangOptions = [
  { title: '全部', value: 'all' },
  { title: '仅中文', value: 'zh' },
  { title: '仅非中文', value: 'non_zh' },
  { title: '仅日语', value: 'ja' },
]

const ARCHIVE_KEYS = ['genre_ids', 'company_ids', 'keyword_ids', 'origin_country', 'original_language', 'title', 'year']
const activeArchiveCount = computed(() =>
  ARCHIVE_KEYS.filter((k) => {
    const v = archiveCriteria.value?.[k]
    return v !== undefined && v !== null && String(v).trim() !== ''
  }).length,
)

const activeFilterCount = computed(() => {
  let n = activeArchiveCount.value
  if (filters.media_type) n++
  if (filters.title_lang) n++
  return n
})

// 档案条件 → 查询参数（年份 single/range 统一转 year_from / year_to）
function buildArchiveParams(): Record<string, any> {
  const c = archiveCriteria.value || {}
  const p: Record<string, any> = {}
  for (const k of ['genre_ids', 'company_ids', 'keyword_ids', 'origin_country', 'original_language', 'title']) {
    const v = c[k]
    if (v !== undefined && v !== null && String(v).trim() !== '') p[k] = String(v).trim()
  }
  const y = c.year !== undefined && c.year !== null ? String(c.year).trim() : ''
  if (y) {
    if (y.includes('-')) {
      const [a, b] = y.split('-')
      if (a && !isNaN(Number(a))) p.year_from = Number(a)
      if (b && !isNaN(Number(b))) p.year_to = Number(b)
    } else if (!isNaN(Number(y))) {
      p.year_from = Number(y); p.year_to = Number(y)
    }
  }
  return p
}

function applyFilters(immediate = false) {
  if (filterTimer) clearTimeout(filterTimer)
  if (immediate) { fetchBrowserData(false); return }
  filterTimer = setTimeout(() => fetchBrowserData(false), 350)
}

function onMediaTypeChange(val: any) {
  mediaTypeFilter.value = val
  filters.media_type = val === 'all' ? undefined : val
  applyFilters(true)
}

function onTitleLangChange(val: 'all' | 'zh' | 'non_zh' | 'ja') {
  titleLangFilter.value = val || 'all'
  filters.title_lang = val === 'all' ? undefined : val
  applyFilters(true)
}

// 档案条件变化 → 防抖重查（重新从第 1 页开始）
watch(archiveCriteria, () => { if (!suppressArchiveWatch) applyFilters() }, { deep: true })

function clearFilters() {
  suppressArchiveWatch = true
  filters.media_type = undefined
  filters.title_lang = undefined
  mediaTypeFilter.value = 'all'
  titleLangFilter.value = 'all'
  archiveCriteria.value = {}
  suppressArchiveWatch = false
  applyFilters(true)
}

// --- 编辑弹窗 ---
const showEditModal = ref(false)
const isEditing = ref(false)
const editTab = ref('edit')
const editForm = reactive<Record<string, any>>({
  id: '', type: 'tv', title: '', poster_path: '', overview: '', manual: true, full_data: null,
})

// --- 单条刷新 ---
const refreshSingleId = ref<string | null>(null)

// --- 原始 JSON 折叠 ---
const showRawJson = ref(false)

// --- 状态映射 ---
const STATUS_MAP: Record<string, string> = {
  'Returning Series': '连载中',
  'Ended': '已完结',
  'Canceled': '已取消',
  'Pilot': '试播',
  'In Production': '制作中',
  'Planned': '计划中',
  'Released': '已上映',
  'Post Production': '后期制作',
  'Rumored': '传闻中',
}

// --- 全量刷新弹窗（作用于当前筛选结果，不再另设一套筛选）---
const showRefreshModal = ref(false)
const refreshForm = reactive({
  older_than_days: undefined as number | undefined,
})

// 当前筛选摘要（用于刷新确认弹窗展示）
const currentFilterSummary = computed(() => {
  const parts: string[] = []
  if (browserSearch.value) parts.push(`搜索「${browserSearch.value}」`)
  if (filters.media_type) parts.push(filters.media_type === 'movie' ? '电影' : '剧集')
  if (filters.title_lang) parts.push(({ zh: '仅中文', non_zh: '仅非中文', ja: '仅日语' } as Record<string, string>)[filters.title_lang] || filters.title_lang)
  const c = archiveCriteria.value || {}
  const fieldLabels: Record<string, string> = {
    genre_ids: '流派', company_ids: '制作公司', keyword_ids: '关键词',
    origin_country: '原始国家', original_language: '原始语言', title: '名称匹配', year: '年份/范围',
  }
  const mapOf: Record<string, 'genres' | 'companies' | 'keywords' | 'countries' | 'languages'> = {
    genre_ids: 'genres', company_ids: 'companies', keyword_ids: 'keywords',
    origin_country: 'countries', original_language: 'languages',
  }
  for (const k of Object.keys(fieldLabels)) {
    const v = c[k]
    if (v === undefined || v === null || String(v).trim() === '') continue
    const raw = String(v)
    const shown = mapOf[k] ? translateIds(raw, mapOf[k]) : raw
    parts.push(`${fieldLabels[k]}：${shown}`)
  }
  return parts.length ? parts.join('；') : '无（全部数据）'
})

watch(showEditModal, (val) => {
  if (val) {
    editTab.value = 'edit'
    showRawJson.value = false
    fetchMappingCache()
  }
})

const fullData = computed<any>(() => {
  const raw = editForm.full_data
  if (!raw) return null
  if (typeof raw === 'string') { try { return JSON.parse(raw) } catch { return null } }
  return raw
})

const translationList = computed(() => {
  if (!fullData.value) return []
  return (fullData.value.translations?.translations || [])
    .map((tr: any) => ({ country: tr.iso_3166_1 || '', lang: tr.iso_639_1 || '', langName: tr.name || tr.english_name || '', title: tr.data?.title || tr.data?.name || '', overview: tr.data?.overview || '' }))
    .filter((t: any) => t.title)
})

const altTitleList = computed(() => {
  if (!fullData.value) return []
  const alt = fullData.value.alternative_titles
  const list = alt?.titles || alt?.results || []
  return list.map((a: any) => ({ country: a.iso_3166_1 || '', title: a.title || a.name || '', type: a.type || '' })).filter((t: any) => t.title)
})

const castList = computed(() => {
  if (!fullData.value) return []
  return (fullData.value.credits?.cast || []).map((c: any) => ({ id: c.id, name: c.name || '', character: c.character || '', profilePath: c.profile_path || '' }))
})

const keywordList = computed(() => {
  if (!fullData.value) return []
  const kwRaw = fullData.value.keywords || {}
  const list = kwRaw.keywords || kwRaw.results || []
  return list.map((k: any) => ({ id: k.id, name: mappingCache.value.keywords?.[String(k.id)] || k.name || String(k.id) }))
})

// --- 数据获取 ---
async function fetchBrowserData(append = false) {
  if (append && !browserHasMore.value) return
  if (!append) { browserPage.value = 1; browserData.value = []; browserHasMore.value = true }
  browserLoading.value = true
  try {
    const params: any = { page: browserPage.value, page_size: BROWSE_PAGE_SIZE }
    if (browserSearch.value) params.search = browserSearch.value
    if (filters.media_type) params.media_type = filters.media_type
    Object.assign(params, buildArchiveParams())
    if (filters.title_lang) params.title_lang = filters.title_lang
    const res = await dataCenterApi.browseMeta(params)
    const items = res?.items || []
    browserTotal.value = res?.total || 0
    if (items.length < BROWSE_PAGE_SIZE) browserHasMore.value = false
    if (append) browserData.value.push(...items)
    else browserData.value = items
    browserPage.value++
  } catch (e) { showError('加载离线库失败') }
  finally { browserLoading.value = false }
}

function searchBrowse() { fetchBrowserData(false) }

function openCreate() {
  isEditing.value = false
  Object.assign(editForm, { id: '', type: 'tv', title: '', poster_path: '', overview: '', manual: true, full_data: null })
  showEditModal.value = true
}

function openEdit(item: any) {
  isEditing.value = true
  Object.assign(editForm, { ...item, id: item.tmdb_id, type: item.media_type, poster_path: item.poster_path || '', overview: item.overview || '', manual: true })
  showEditModal.value = true
}

const savingMetadata = ref(false)

async function saveMetadata() {
  if (!editForm.id || !editForm.title) { warning('ID 和标题为必填项'); return }
  if (savingMetadata.value) return
  savingMetadata.value = true
  try {
    await dataCenterApi.saveMetadata(editForm)
    success('保存成功'); showEditModal.value = false; fetchBrowserData()
  } catch (e) { showError('保存失败') } finally { savingMetadata.value = false }
}

async function deleteMetadata(item: any) {
  const type = item.media_type || item.type
  const id = item.tmdb_id || item.id
  const ok = await confirm({ title: '确认删除', content: `确定要移除「${item.title}」吗？`, confirmColor: 'error' })
  if (!ok) return
  try { await dataCenterApi.deleteMetadata(type, String(id)); success('已移除'); fetchBrowserData() }
  catch (e) { showError('删除失败') }
}

async function refreshSingle(item: any) {
  const tmdbId = item.tmdb_id || item.id
  const mediaType = item.media_type || item.type
  if (!tmdbId || !mediaType) return
  const ok = await confirm({ title: '确认刷新', content: `确定要从 TMDB 云端刷新「${item.title}」的元数据吗？刷新后除固定标题外，所有数据将被最新值覆盖（若锁定名为日语会自动修复）。` })
  if (!ok) return
  refreshSingleId.value = String(tmdbId)
  try {
    const res = await dataCenterApi.refreshAll({ tmdb_id: String(tmdbId), media_type: mediaType })
    success(res?.message || '刷新任务已启动'); fetchBrowserData()
  } catch (e) { showError('刷新失败') } finally { refreshSingleId.value = null }
}

function handleExecuteRefresh() {
  // 直接沿用「当前筛选页面」的条件，刷新这批数据；不再有独立筛选
  const body: any = { ...buildArchiveParams() }
  if (browserSearch.value) body.search = browserSearch.value
  if (filters.media_type) body.media_type = filters.media_type
  if (filters.title_lang) body.title_lang = filters.title_lang
  if (refreshForm.older_than_days) body.older_than_days = refreshForm.older_than_days
  dataCenterApi.refreshAll(body).then((res: any) => {
    success(res?.message || '刷新任务已启动')
  }).catch(() => showError('触发刷新失败'))
  showRefreshModal.value = false
  refreshForm.older_than_days = undefined
}

// --- 无限滚动 ---
const sentinelRef = ref<HTMLElement | null>(null)
let observer: IntersectionObserver | null = null

function setupObserver() {
  cleanupObserver()
  nextTick(() => {
    const el = sentinelRef.value
    if (!el) return
    observer = new IntersectionObserver((entries) => {
      if (entries[0].isIntersecting && !browserLoading.value && browserHasMore.value) fetchBrowserData(true)
    }, { rootMargin: '300px' })
    observer.observe(el)
  })
}
function cleanupObserver() { if (observer) { observer.disconnect(); observer = null } }
watch(() => browserData.value.length, () => { if (browserHasMore.value) setupObserver() })

onMounted(() => {
  fetchBrowserData()
  fetchMappingCache()
})

onUnmounted(() => {
  cleanupObserver()
  if (filterTimer) clearTimeout(filterTimer)
})
</script>

<template>
  <!-- 工具栏：搜索 + 媒体类型 + 标题语言 + 档案条件开关 -->
  <div class="d-flex ga-2 mb-3 flex-wrap align-center">
    <v-text-field
      v-model="browserSearch"
      label="搜索标题或 TMDB ID..."
      density="compact" variant="outlined" prepend-inner-icon="mdi-magnify"
      clearable hide-details class="flex-grow-1" style="min-width: 200px"
      @keyup.enter="searchBrowse" @click:clear="browserSearch = ''; searchBrowse()"
    />
    <v-btn-toggle
      v-model="mediaTypeFilter"
      density="compact" variant="outlined" divided mandatory
      class="flex-shrink-0"
      @update:model-value="onMediaTypeChange"
    >
      <v-btn value="all" size="small">全部</v-btn>
      <v-btn value="movie" size="small" prepend-icon="mdi-movie-open-outline">电影</v-btn>
      <v-btn value="tv" size="small" prepend-icon="mdi-television-classic">剧集</v-btn>
    </v-btn-toggle>
    <v-select
      v-model="titleLangFilter"
      :items="titleLangOptions"
      label="标题语言"
      density="compact" variant="outlined" hide-details
      class="flex-grow-0" style="width: 130px"
      @update:model-value="onTitleLangChange"
    />
    <v-btn
      variant="tonal"
      :color="activeArchiveCount ? 'primary' : undefined"
      :prepend-icon="showArchivePanel ? 'mdi-chevron-up' : 'mdi-filter-variant'"
      @click="showArchivePanel = !showArchivePanel"
    >档案条件{{ activeArchiveCount ? ` (${activeArchiveCount})` : '' }}</v-btn>
    <v-btn v-if="activeFilterCount" size="small" variant="text" color="error" prepend-icon="mdi-filter-off-outline" @click="clearFilters">清除筛选 ({{ activeFilterCount }})</v-btn>
    <v-btn color="warning" variant="tonal" prepend-icon="mdi-refresh" @click="showRefreshModal = true">刷新筛选结果</v-btn>
    <v-btn variant="tonal" color="primary" prepend-icon="mdi-plus" @click="openCreate">手动新增</v-btn>
  </div>

  <!-- 档案条件面板（复用 ArchiveCriteriaFields：按作品 TMDB 档案匹配，与「添加屏蔽条目」同一套条件） -->
  <v-card v-if="showArchivePanel" class="glass-card pa-3 mb-4" variant="flat">
    <ArchiveCriteriaFields v-model="archiveCriteria" />
    <div class="text-caption text-medium-emphasis mt-2">
      多个条件需同时满足；全部留空 = 不按档案筛选。条件语义与「添加屏蔽条目 → 档案条件」完全一致。
    </div>
  </v-card>

  <!-- 卡片网格 -->
  <AsyncState
    :loading="browserLoading && browserData.length === 0"
    :empty="!browserLoading && browserData.length === 0"
    empty-icon="mdi-database-off-outline"
    empty-title="暂无元数据"
    empty-description='使用"刷新筛选结果"从 TMDB 云端同步数据'
  >
    <template #loading><v-skeleton-loader type="card@6" /></template>
    <div class="media-card-grid">
    <v-card
      v-for="item in browserData"
      :key="item.tmdb_id + item.media_type"
      class="glass-card media-card cursor-pointer"
      @click="openEdit(item)"
    >
      <div class="media-card__poster">
        <v-img
          v-if="item.poster_path"
          :src="getImg(item.poster_path)"
          cover
        >
          <template #placeholder>
            <v-skeleton-loader type="image" />
          </template>
        </v-img>
        <div v-else class="media-card__poster-placeholder">
          <v-icon size="36" :color="item.media_type === 'movie' ? 'error' : 'primary'">
            {{ item.media_type === 'movie' ? 'mdi-movie-open-outline' : 'mdi-television-classic' }}
          </v-icon>
        </div>
        <span class="media-card__type" :class="item.media_type === 'movie' ? 'media-card__type--tmdb-movie' : 'media-card__type--tmdb-tv'">
          {{ item.media_type === 'movie' ? '电影' : '剧集' }}
        </span>
      </div>
      <div class="media-card__info">
        <div class="media-card__title" :title="item.title || item.name">
          <v-icon v-if="item.custom_title" size="13" color="warning" class="mr-1" aria-label="已锁定名称">mdi-lock</v-icon>{{ item.title || item.name || '-' }}
        </div>
        <div class="media-card__year">{{ item.first_air_date?.slice(0, 4) || item.year || '-' }}</div>
      </div>
      <div class="media-card__actions">
        <v-btn size="small" variant="tonal" color="info" prepend-icon="mdi-refresh" :loading="refreshSingleId === String(item.tmdb_id)" @click.stop="refreshSingle(item)">刷新</v-btn>
        <v-btn size="small" variant="tonal" color="error" prepend-icon="mdi-delete-outline" @click.stop="deleteMetadata(item)">删除</v-btn>
      </div>
    </v-card>
  </div>
  </AsyncState>

  <!-- 无限滚动哨兵 -->
  <div ref="sentinelRef" class="dc-sentinel">
    <div v-if="browserLoading && browserData.length > 0" class="text-center pa-4">
      <v-progress-circular indeterminate size="24" class="mr-2" />加载中...
    </div>
    <div v-else-if="!browserHasMore && browserData.length > 0" class="text-center pa-4 text-caption text-medium-emphasis">
      已全部加载（共 {{ browserTotal }} 条）
    </div>
  </div>

  <!-- 刷新当前筛选结果弹窗（筛选逻辑与页面一致，不另设筛选） -->
  <v-dialog v-model="showRefreshModal" max-width="520" scrollable>
    <v-card class="glass-card">
<DialogTitle icon="mdi-sync" icon-color="primary" title="刷新当前筛选结果" @close="showRefreshModal = false" />
      <v-divider />
      <v-card-text class="pa-4">
        <v-alert type="info" variant="tonal" density="compact" class="mb-3">
          将按「当前筛选条件」强制从 TMDB 刷新数据（命中约 {{ browserTotal }} 条）。筛选逻辑与页面完全一致，无需再单独设置。
        </v-alert>
        <div class="text-body-2 mb-3">
          <span class="text-medium-emphasis">当前筛选：</span>{{ currentFilterSummary }}
        </div>
        <v-text-field v-model="refreshForm.older_than_days" label="仅刷新 N 天前更新的（可选）" type="number" placeholder="留空 = 不限制更新时间" variant="outlined" density="compact" hint="在现有筛选基础上再按更新时间过滤" persistent-hint />
      </v-card-text>
      <v-divider />
      <v-card-actions class="pa-4">
        <v-spacer />
        <v-btn variant="tonal" prepend-icon="mdi-close" @click="showRefreshModal = false">取消</v-btn>
        <v-btn color="warning" variant="tonal" prepend-icon="mdi-refresh" @click="handleExecuteRefresh">开始刷新</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>

  <!-- 编辑/新增元数据弹窗 -->
  <v-dialog v-model="showEditModal" max-width="900" scrollable>
    <v-card class="glass-card">
<DialogTitle icon="mdi-pencil-outline" icon-color="primary" :title="isEditing ? '修正元数据' : '手动新增元数据'" @close="showEditModal = false" />
      <v-divider />
      <v-card-text class="pa-4">
        <v-tabs v-model="editTab" density="compact" class="mb-4">
          <v-tab value="edit">编辑元数据</v-tab>
          <v-tab v-if="isEditing" value="fulldata">完整数据</v-tab>
        </v-tabs>

        <v-window v-model="editTab">
          <!-- 编辑 -->
          <v-window-item value="edit">
            <v-row density="compact">
              <v-col cols="12" sm="6"><v-text-field v-model="editForm.id" label="TMDB ID" variant="outlined" density="compact" :disabled="isEditing" class="mb-3" /></v-col>
              <v-col cols="12" sm="6"><v-select v-model="editForm.type" label="媒体类型" :items="[{ title: '剧集', value: 'tv' }, { title: '电影', value: 'movie' }]" variant="outlined" density="compact" class="mb-3" /></v-col>
            </v-row>
            <v-text-field v-model="editForm.title" label="显示标题" variant="outlined" density="compact" class="mb-3" />
          </v-window-item>

          <!-- 完整数据展示 -->
          <v-window-item value="fulldata" class="tmdb-detail-view">
            <template v-if="fullData">
              <!-- 头部：海报 + 基本信息 -->
              <div class="d-flex ga-4 mb-5">
                <div style="flex-shrink:0">
                  <v-img v-if="editForm.poster_path" :src="getImg(editForm.poster_path)" width="140" height="210" cover style="border-radius:12px">
                    <template #placeholder><v-skeleton-loader type="image" /></template>
                  </v-img>
                </div>
                <div class="flex-grow-1">
                  <h3 class="text-h6 font-weight-bold mb-1">{{ fullData.title || fullData.name || editForm.title }}</h3>
                  <div v-if="fullData.original_title || fullData.original_name" class="text-caption text-medium-emphasis mb-2">{{ fullData.original_title || fullData.original_name }}</div>
                  <div v-if="fullData.tagline" class="text-body-2 text-primary mb-2" style="font-style:italic">"{{ fullData.tagline }}"</div>
                  <div class="d-flex ga-2 flex-wrap">
                    <v-chip v-if="fullData.vote_average" size="small" variant="tonal" color="info">★ {{ fullData.vote_average.toFixed(1) }}</v-chip>
                    <v-chip v-if="fullData.vote_count" size="small" variant="tonal">{{ fullData.vote_count }} 人评分</v-chip>
                    <v-chip v-if="fullData.release_date || fullData.first_air_date" size="small" variant="tonal">{{ fullData.release_date || fullData.first_air_date }}</v-chip>
                    <v-chip v-if="fullData.status" size="small" variant="tonal" color="info">{{ STATUS_MAP[fullData.status] || fullData.status }}</v-chip>
                    <v-chip v-if="fullData.adult" size="small" variant="tonal" color="error">R18</v-chip>
                  </div>
                </div>
              </div>

              <!-- 信息网格 -->
              <div class="dc-info-grid mb-5">
                <div class="dc-info-item"><span class="dc-info-label">TMDB ID</span><span class="dc-info-value">{{ editForm.id }}</span></div>
                <div v-if="fullData.release_date || fullData.first_air_date" class="dc-info-item"><span class="dc-info-label">首播日期</span><span class="dc-info-value">{{ fullData.release_date || fullData.first_air_date }}</span></div>
                <div v-if="fullData.last_air_date" class="dc-info-item"><span class="dc-info-label">完结日期</span><span class="dc-info-value">{{ fullData.last_air_date }}</span></div>
                <div v-if="fullData.imdb_id" class="dc-info-item"><span class="dc-info-label">IMDb ID</span><span class="dc-info-value">{{ fullData.imdb_id }}</span></div>
                <div v-if="fullData.runtime" class="dc-info-item"><span class="dc-info-label">时长</span><span class="dc-info-value">{{ fullData.runtime }} 分钟</span></div>
                <div v-if="fullData.episode_run_time?.length" class="dc-info-item"><span class="dc-info-label">单集时长</span><span class="dc-info-value">{{ fullData.episode_run_time[0] }} 分钟</span></div>
                <div v-if="fullData.number_of_seasons" class="dc-info-item"><span class="dc-info-label">季数</span><span class="dc-info-value">{{ fullData.number_of_seasons }}</span></div>
                <div v-if="fullData.number_of_episodes" class="dc-info-item"><span class="dc-info-label">总集数</span><span class="dc-info-value">{{ fullData.number_of_episodes }}</span></div>
                <div class="dc-info-item"><span class="dc-info-label">类型</span><span class="dc-info-value">{{ editForm.type === 'movie' ? '电影' : '剧集' }}</span></div>
                <div v-if="fullData.original_language" class="dc-info-item"><span class="dc-info-label">原始语言</span><span class="dc-info-value">{{ mappingCache.languages[fullData.original_language] || fullData.original_language }}</span></div>
              </div>

              <!-- 流派 -->
              <div v-if="fullData.genres?.length" class="mb-4">
                <div class="text-subtitle-2 font-weight-bold text-primary mb-2">流派</div>
                <div class="d-flex ga-1 flex-wrap">
                  <v-chip v-for="g in fullData.genres" :key="g.id" size="small" variant="tonal" color="primary">{{ mappingCache.genres[String(g.id)] || g.name || g.id }}</v-chip>
                </div>
              </div>

              <!-- 简介 -->
              <div v-if="fullData.overview" class="mb-4">
                <div class="text-subtitle-2 font-weight-bold text-primary mb-2">简介</div>
                <div class="text-body-2">{{ fullData.overview }}</div>
              </div>

              <!-- 制作公司 -->
              <div v-if="fullData.production_companies?.length" class="mb-4">
                <div class="dc-section-title">制作公司</div>
                <div class="d-flex ga-3 flex-wrap">
                  <div v-for="c in fullData.production_companies" :key="c.id" class="dc-meta-box dc-meta-box--bordered d-flex align-center ga-2">
                    <v-img v-if="c.logo_path" :src="getImg(c.logo_path)" width="32" height="32" contain />
                    <div><div class="text-body-2 font-weight-medium">{{ c.name }}</div><div v-if="c.origin_country" class="text-caption text-medium-emphasis">{{ mappingCache.countries[c.origin_country.toUpperCase()] || c.origin_country }}</div></div>
                  </div>
                </div>
              </div>

              <!-- 电视网络 -->
              <div v-if="fullData.networks?.length" class="mb-4">
                <div class="dc-section-title">电视网络</div>
                <div class="d-flex ga-3 flex-wrap">
                  <div v-for="nw in fullData.networks" :key="nw.id" class="dc-meta-box dc-meta-box--bordered d-flex align-center ga-2">
                    <v-img v-if="nw.logo_path" :src="getImg(nw.logo_path)" width="32" height="32" contain />
                    <div><div class="text-body-2 font-weight-medium">{{ nw.name }}</div></div>
                  </div>
                </div>
              </div>

              <!-- 关键词 -->
              <div v-if="keywordList.length" class="mb-4">
                <div class="dc-section-title">关键词 ({{ keywordList.length }})</div>
                <div class="d-flex ga-1 flex-wrap"><v-chip v-for="k in keywordList" :key="k.id" size="small" variant="tonal" color="primary">{{ k.name }}</v-chip></div>
              </div>

              <!-- 全语言标题 -->
              <div v-if="translationList.length" class="mb-4">
                <div class="dc-section-title">全语言标题 ({{ translationList.length }})</div>
                <div class="d-flex flex-column ga-1">
                  <div v-for="t in translationList" :key="`${t.country}-${t.lang}`" class="dc-meta-box d-flex align-center ga-3">
                    <v-chip size="x-small" variant="tonal" color="primary">{{ mappingCache.countries[t.country.toUpperCase()] || t.country }}</v-chip>
                    <span v-if="t.lang" class="text-caption text-medium-emphasis dc-meta-lang">{{ mappingCache.languages[t.lang.toLowerCase()] || t.lang }}</span>
                    <span class="text-body-2 font-weight-medium">{{ t.title }}</span>
                  </div>
                </div>
              </div>

              <!-- 全语言别名 -->
              <div v-if="altTitleList.length" class="mb-4">
                <div class="dc-section-title">全语言别名 ({{ altTitleList.length }})</div>
                <div class="d-flex flex-column ga-1">
                  <div v-for="(a, i) in altTitleList" :key="i" class="dc-meta-box d-flex align-center ga-3">
                    <v-chip size="x-small" variant="tonal" color="primary">{{ mappingCache.countries[a.country.toUpperCase()] || a.country || '—' }}</v-chip>
                    <span v-if="a.type" class="text-caption text-medium-emphasis">{{ a.type }}</span>
                    <span class="text-body-2 font-weight-medium">{{ a.title }}</span>
                  </div>
                </div>
              </div>

              <!-- 演员 -->
              <div v-if="castList.length" class="mb-4">
                <div class="dc-section-title">演员 ({{ castList.length }})</div>
                <div class="cast-card-grid">
                  <v-card
                    v-for="c in castList.slice(0, 20)"
                    :key="c.id || c.name"
                    class="glass-card media-card"
                    variant="flat"
                  >
                    <div class="media-card__poster">
                      <v-img
                        v-if="c.profilePath"
                      :src="getImg(c.profilePath)"
                      cover
                      >
                        <template #placeholder>
                          <v-skeleton-loader type="image" />
                        </template>
                      </v-img>
                      <div v-else class="cast-card__placeholder">
                        <v-icon icon="mdi-account" size="36" />
                      </div>
                    </div>
                    <div class="media-card__info">
                      <div class="media-card__title">{{ c.name }}</div>
                      <div v-if="c.character" class="media-card__subtitle">{{ c.character }}</div>
                    </div>
                  </v-card>
                </div>
              </div>

              <!-- 季度信息 -->
              <div v-if="fullData.seasons?.length" class="mb-4">
                <div class="dc-section-title">季度信息</div>
                <div class="d-flex flex-column ga-2">
                  <div v-for="s in fullData.seasons" :key="s.id" class="dc-meta-box d-flex ga-3">
                    <v-img v-if="s.poster_path" :src="getImg(s.poster_path)" width="40" height="60" cover class="dc-season-poster">
                      <template #placeholder><v-skeleton-loader type="image" /></template>
                    </v-img>
                    <div v-else class="dc-season-poster-placeholder d-flex align-center justify-center"><span class="text-caption font-weight-bold">S{{ s.season_number }}</span></div>
                    <div>
                      <div class="text-body-2 font-weight-medium">{{ s.name }}</div>
                      <div class="text-caption text-medium-emphasis">{{ s.episode_count }} 集<span v-if="s.air_date"> · {{ s.air_date }}</span></div>
                      <div v-if="s.overview" class="text-caption text-medium-emphasis mt-1 text-truncate-2">{{ s.overview }}</div>
                    </div>
                  </div>
                </div>
              </div>

            </template>

            <!-- 原始 JSON 展示 -->
            <div v-if="fullData" class="mb-4">
              <div class="d-flex align-center justify-space-between mb-2">
                <div class="dc-section-title mb-0">原始 JSON 数据</div>
                <v-btn size="small" variant="tonal" color="info" :prepend-icon="showRawJson ? 'mdi-chevron-up' : 'mdi-chevron-down'" @click="showRawJson = !showRawJson">{{ showRawJson ? '收起' : '展开' }}</v-btn>
              </div>
              <pre v-if="showRawJson" class="dc-json-viewer">{{ JSON.stringify(fullData, null, 2) }}</pre>
            </div>

            <v-empty-state v-else title="暂无完整数据" text="请执行刷新以从 TMDB 获取" />
          </v-window-item>
        </v-window>
      </v-card-text>
      <v-divider />
      <v-card-actions class="pa-4">
        <v-spacer />
        <v-btn variant="tonal" prepend-icon="mdi-close" @click="showEditModal = false">取消</v-btn>
        <v-btn variant="tonal" color="primary" prepend-icon="mdi-content-save-outline" :loading="savingMetadata" :disabled="savingMetadata" @click="saveMetadata">保存并固定</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<style scoped>
/* .media-card__poster-placeholder / .media-card__actions / 两行截断
   已统一使用全局定义（cards.css §33 / utilities.css），不再重复定义 */
/* 无限滚动哨兵 */
.dc-sentinel { min-height: 1px; }

/* 信息网格 */
.dc-info-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 10px 16px;
  padding: 0;
}
.dc-info-item { display: flex; align-items: center; gap: 6px; }
.dc-info-label { font-size: 12px; color: rgb(var(--v-theme-on-surface)); white-space: nowrap; }
.dc-info-value { font-size: 13px; font-weight: 500; }

/* 完整数据 — 区块标题（与全局 .section-title 数值不同，属本页变体） */
.dc-section-title {
  font-size: 14px;
  font-weight: 700;
  color: rgb(var(--v-theme-primary));
  margin-bottom: 8px;
}

/* 完整数据 — 通用条目容器 */
.dc-meta-box {
  padding: 8px 12px;
  border-radius: 8px;
}

/* 完整数据 — 带边框变体 */
.dc-meta-box--bordered {
  border: 1px solid rgba(var(--v-theme-on-surface), 0.1);
}

/* 完整数据 — 语言标签宽度 */
.dc-meta-lang {
  width: 80px;
  flex-shrink: 0;
}

/* 完整数据 — 季度海报 */
.dc-season-poster {
  border-radius: 4px;
  flex-shrink: 0;
}
.dc-season-poster-placeholder {
  width: 40px;
  height: 60px;
  background: rgba(var(--v-theme-on-surface), 0.08);
  border-radius: 4px;
  flex-shrink: 0;
}

/* 完整数据 — 原始 JSON 查看器 */
.dc-json-viewer {
  max-height: 500px;
  overflow: auto;
  padding: 12px 16px;
  border-radius: 8px;
  background: rgba(var(--v-theme-on-surface), 0.06);
  border: 1px solid rgba(var(--v-theme-on-surface), 0.1);
  font-family: 'JetBrains Mono', 'Fira Code', 'Consolas', monospace;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
  margin: 0;
}
</style>

<script setup lang="ts">
/**
 * SubscriptionHistoryTab — 订阅历史（独立页面组件）
 *
 * 数据源：subscription_history_events（追加式事件流水）
 * - 列表：时间 / 番剧 / 季集 / 类型 / 规格 / 质量分 / 种子 / 来源
 * - 筛选：关键词、事件类型、日期范围
 * - 统计：按事件类型 + 按番 TOP
 * - 详情：完整快照（规格、订阅设置、下载、来源）
 */
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import { subscriptionApi } from '@/api'
import { useNotification } from '@/composables'
import { getImg } from '@/composables/useDataCenter'
import { AsyncState } from '@/components/common'

defineOptions({ name: 'SubscriptionHistoryTab' })

const { error: showError } = useNotification()

interface HistoryEvent {
  id: number
  event_type: string
  event_at: string
  trigger?: string | null
  task_id?: string | null
  matched_by?: string | null
  subscription_id?: number | null
  subscription_title?: string | null
  tmdb_id?: string | null
  bgm_id?: string | null
  media_type?: string | null
  anime_title?: string | null
  anime_title_original?: string | null
  year?: string | null
  poster_path?: string | null
  category?: string | null
  season?: number | null
  episode?: number | null
  end_episode?: number | null
  is_batch?: boolean | null
  episode_title?: string | null
  release_title?: string | null
  resolution?: string | null
  team?: string | null
  source?: string | null
  video_encode?: string | null
  audio_encode?: string | null
  subtitle?: string | null
  video_effect?: string | null
  platform?: string | null
  quality_score?: number | null
  quality_profile_id?: number | null
  info_hash?: string | null
  torrent_filename?: string | null
  torrent_size?: number | null
  client_id?: string | null
  client_name?: string | null
  save_path?: string | null
  download_state?: string | null
  error_message?: string | null
  guid?: string | null
  feed_id?: number | null
  feed_title?: string | null
  pub_date?: string | null
  settings_snapshot?: Record<string, any> | null
}

const EVENT_META: Record<string, { label: string; color: string; icon: string }> = {
  download: { label: '下载', color: 'success', icon: 'mdi-download' },
  upgrade: { label: '洗版', color: 'deep-purple', icon: 'mdi-swap-vertical-bold' },
  fill: { label: '补全', color: 'info', icon: 'mdi-auto-fix' },
  emby_exists: { label: 'Emby已有', color: 'blue-grey', icon: 'mdi-check-decagram' },
  tmdb_blocked: { label: 'TMDB屏蔽', color: 'warning', icon: 'mdi-block-helper' },
  notified: { label: '播出提醒', color: 'grey', icon: 'mdi-bell-outline' },
  download_failed: { label: '推送失败', color: 'error', icon: 'mdi-alert-circle-outline' },
}
const TRIGGER_LABEL: Record<string, string> = {
  rss: 'RSS 订阅',
  jackett_fill: 'Jackett 补全',
  anibt_fill: 'AniBT 补全',
  notifier: '播出提醒',
}

function eventMeta(t: string) {
  return EVENT_META[t] || { label: t, color: 'grey', icon: 'mdi-history' }
}

const loading = ref(false)
const rows = ref<HistoryEvent[]>([])
const total = ref(0)
const limit = ref(30)
const offset = ref(0)

const filters = ref({
  keyword: '',
  event_type: '',
  start_date: '',
  end_date: '',
})
const eventTypeItems = [
  { title: '全部类型', value: '' },
  ...Object.entries(EVENT_META).map(([value, m]) => ({ title: m.label, value })),
]

const stats = ref<any>({ total: 0, by_type: {}, top_anime: [] })

const page = computed({
  get: () => Math.floor(offset.value / limit.value) + 1,
  set: (p: number) => { offset.value = (p - 1) * limit.value; fetchHistory() },
})
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / limit.value)))

function buildParams(extra: Record<string, any> = {}) {
  const p: Record<string, any> = { limit: limit.value, offset: offset.value, ...extra }
  if (filters.value.keyword) p.keyword = filters.value.keyword.trim()
  if (filters.value.event_type) p.event_type = filters.value.event_type
  // 后端 datetime 需要 ISO 时间，日期补上时分秒
  if (filters.value.start_date) p.start_time = `${filters.value.start_date}T00:00:00`
  if (filters.value.end_date) p.end_time = `${filters.value.end_date}T23:59:59`
  return p
}

async function fetchHistory() {
  loading.value = true
  try {
    const data = await subscriptionApi.getSubscriptionHistory(buildParams())
    rows.value = data?.items || []
    total.value = data?.total || 0
  } catch (e: any) {
    showError('加载订阅历史失败: ' + (e?.message || ''))
    rows.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

async function fetchStats() {
  try {
    const p: Record<string, any> = {}
    if (filters.value.keyword) p.keyword = filters.value.keyword.trim()
    if (filters.value.event_type) p.event_type = filters.value.event_type
    if (filters.value.start_date) p.start_time = `${filters.value.start_date}T00:00:00`
    if (filters.value.end_date) p.end_time = `${filters.value.end_date}T23:59:59`
    stats.value = await subscriptionApi.getSubscriptionHistoryStats(p)
  } catch { /* ignore */ }
}

function doSearch() {
  offset.value = 0
  fetchHistory()
  fetchStats()
}

function resetFilters() {
  filters.value = { keyword: '', event_type: '', start_date: '', end_date: '' }
}

// 筛选条件变化自动生效（防抖，无需手动点「查询」）
let filterDebounce: ReturnType<typeof setTimeout> | null = null
watch(filters, () => {
  if (filterDebounce) clearTimeout(filterDebounce)
  filterDebounce = setTimeout(doSearch, 400)
}, { deep: true })

onBeforeUnmount(() => {
  if (filterDebounce) clearTimeout(filterDebounce)
})

// 详情
const showDetail = ref(false)
const detail = ref<HistoryEvent | null>(null)
function openDetail(row: HistoryEvent) {
  detail.value = row
  showDetail.value = true
}

// 时间线（单部番的完整历史，含洗版轨迹）
const showTimeline = ref(false)
const timelineRows = ref<HistoryEvent[]>([])
const timelineTitle = ref('')
const timelineLoading = ref(false)
async function openTimeline(row: HistoryEvent) {  const params: Record<string, any> = {}
  if (row.tmdb_id) params.tmdb_id = row.tmdb_id
  else if (row.bgm_id) params.bgm_id = row.bgm_id
  else { showError('该事件没有 TMDB/BGM 身份，无法查看时间线'); return }
  timelineTitle.value = row.anime_title || row.release_title || ''
  showTimeline.value = true
  timelineLoading.value = true
  try {
    timelineRows.value = (await subscriptionApi.getSubscriptionHistoryTimeline(params)) || []
  } catch {
    showError('加载时间线失败')
    timelineRows.value = []
  } finally {
    timelineLoading.value = false
  }
}
function openTimelineFromDetail() {
  if (detail.value) openTimeline(detail.value)
}

function fmtTime(s?: string | null) {
  if (!s) return '-'
  try { return new Date(s).toLocaleString() } catch { return s }
}
function seasonEpisode(row: HistoryEvent) {
  if ((row.media_type || '') === 'movie' || (row.season === 0 && (row.episode || 0) === 0)) return '电影'
  const s = row.season ?? 1
  if (row.episode === null || row.episode === undefined) return `S${s}`
  if (row.end_episode && row.end_episode !== row.episode) return `S${s} E${row.episode}-${row.end_episode}`
  return `S${s} E${row.episode}`
}
function shortHash(h?: string | null) {
  return h ? h.slice(0, 10) : ''
}
function fmtSize(n?: number | null) {
  if (!n || n <= 0) return ''
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let v = n; let i = 0
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++ }
  return `${v.toFixed(1)} ${units[i]}`
}

onMounted(() => { fetchHistory(); fetchStats() })

defineExpose({ fetchHistory, fetchStats })
</script>

<template>
  <div>
    <!-- 筛选栏 -->
    <v-row density="compact" align="center" class="mb-3">
      <v-col cols="12" sm="3">
        <v-text-field
          v-model="filters.keyword" label="搜索番剧 / 资源标题 / 订阅名"
          variant="outlined" density="compact" hide-details clearable
          prepend-inner-icon="mdi-magnify" @keyup.enter="doSearch"
        />
      </v-col>
      <v-col cols="6" sm="2">
        <v-select v-model="filters.event_type" :items="eventTypeItems" label="事件类型"
          variant="outlined" density="compact" hide-details />
      </v-col>
      <v-col cols="6" sm="2">
        <v-text-field v-model="filters.start_date" label="开始日期" type="date"
          variant="outlined" density="compact" hide-details />
      </v-col>
      <v-col cols="6" sm="2">
        <v-text-field v-model="filters.end_date" label="结束日期" type="date"
          variant="outlined" density="compact" hide-details />
      </v-col>
      <v-col cols="12" sm="3" class="d-flex justify-end ga-2">
        <v-btn variant="tonal" prepend-icon="mdi-filter-off-outline" @click="resetFilters">重置</v-btn>
      </v-col>
    </v-row>

    <!-- 统计 -->
    <div class="d-flex flex-wrap ga-2 mb-3">
      <v-chip size="small" variant="tonal" label>总事件 {{ stats.total ?? 0 }}</v-chip>
      <v-chip
        v-for="(cnt, type) in (stats.by_type || {})" :key="type"
        size="small" variant="tonal" :color="eventMeta(String(type)).color" label
      >{{ eventMeta(String(type)).label }} {{ cnt }}</v-chip>
    </div>

    <AsyncState
      :loading="loading && rows.length === 0"
      :empty="!loading && rows.length === 0"
      empty-icon="mdi-history"
      empty-title="暂无订阅历史"
      empty-description="订阅触发的推送、洗版等事件会记录在这里"
    >
      <template #loading><v-skeleton-loader type="list-item@4" /></template>
      <div class="sub-history-list">
      <v-card
        v-for="row in rows" :key="row.id"
        class="org-history-item glass-card mb-3 pa-4 cursor-pointer am-cv-auto"
        @click="openDetail(row)"
      >
        <!-- 头部：海报 + 番剧名 + 类型 + 时间 -->
        <div class="d-flex align-start justify-space-between ga-3">
          <div class="d-flex align-center ga-3 flex-grow-1 min-width-0">
            <v-avatar v-if="row.poster_path" size="52" rounded class="flex-shrink-0">
              <v-img :src="getImg(row.poster_path)" cover>
                <template #placeholder><v-skeleton-loader type="image" /></template>
              </v-img>
            </v-avatar>
            <div class="min-width-0">
              <div class="d-flex align-center ga-2 flex-wrap">
                <span class="text-subtitle-1 font-weight-bold text-truncate">{{ row.anime_title || row.release_title || '-' }}</span>
                <v-chip size="x-small" variant="tonal" :color="eventMeta(row.event_type).color" label>
                  <v-icon start size="12">{{ eventMeta(row.event_type).icon }}</v-icon>{{ eventMeta(row.event_type).label }}
                </v-chip>
              </div>
              <div
                v-if="row.release_title && row.release_title !== row.anime_title"
                class="text-caption text-truncate mt-1"
                :title="row.release_title"
              >{{ row.release_title }}</div>
            </div>
          </div>
          <div class="d-flex align-center ga-2 flex-shrink-0">
            <span class="text-caption">{{ fmtTime(row.event_at) }}</span>
          </div>
        </div>

        <!-- 规格/来源信息 -->
        <div class="d-flex ga-2 flex-wrap align-center mt-3">
          <v-chip size="x-small" variant="tonal" label>{{ seasonEpisode(row) }}</v-chip>
          <v-chip v-if="row.resolution" size="x-small" variant="tonal" color="primary" label>{{ row.resolution }}</v-chip>
          <v-chip v-if="row.team" size="x-small" variant="tonal" label>{{ row.team }}</v-chip>
          <v-chip v-if="row.source" size="x-small" variant="tonal" label>{{ row.source }}</v-chip>
          <v-chip v-if="row.subtitle" size="x-small" variant="tonal" color="secondary" label>{{ row.subtitle }}</v-chip>
          <v-chip v-if="row.quality_score" size="x-small" variant="tonal" color="brown" label>分 {{ row.quality_score }}</v-chip>
          <v-chip v-if="row.info_hash" size="x-small" variant="tonal" label :title="row.info_hash">
            <v-icon start size="12">mdi-fingerprint</v-icon>{{ shortHash(row.info_hash) }}<span v-if="row.torrent_size"> · {{ fmtSize(row.torrent_size) }}</span>
          </v-chip>
          <v-chip v-if="row.client_name || row.client_id" size="x-small" variant="tonal" label :title="row.client_id || ''">
            {{ row.client_name || row.client_id }}
          </v-chip>
          <v-chip size="x-small" variant="tonal" color="grey" label>{{ TRIGGER_LABEL[row.trigger || ''] || row.trigger || '-' }}</v-chip>
          <v-chip v-if="row.subscription_title" size="x-small" variant="tonal" color="info" label>{{ row.subscription_title }}</v-chip>
        </div>

        <!-- 操作 -->
        <div class="d-flex align-center justify-end ga-1 mt-3">
          <v-btn size="small" variant="tonal" color="primary" prepend-icon="mdi-information-outline" @click.stop="openDetail(row)">详情</v-btn>
          <v-btn size="small" variant="tonal" color="info" prepend-icon="mdi-timeline-clock-outline" @click.stop="openTimeline(row)">时间线</v-btn>
        </div>
      </v-card>
      </div>
    </AsyncState>

    <div v-if="total > limit" class="d-flex justify-center mt-3">
      <v-pagination v-model="page" :length="pageCount" density="compact" total-visible="7" />
    </div>

    <!-- 详情抽屉 -->
    <v-dialog v-model="showDetail" max-width="760" scrollable>
      <v-card v-if="detail">
        <v-card-title class="d-flex align-center ga-2">
          <v-icon :color="eventMeta(detail.event_type).color">{{ eventMeta(detail.event_type).icon }}</v-icon>
          <span class="text-body-1">{{ detail.anime_title || detail.release_title }}</span>
          <v-chip size="x-small" variant="tonal" :color="eventMeta(detail.event_type).color" label class="ml-2">{{ eventMeta(detail.event_type).label }}</v-chip>
        </v-card-title>
        <v-divider />
        <v-card-text>
          <v-row density="compact">
            <v-col cols="6"><div class="text-caption">时间</div><div>{{ fmtTime(detail.event_at) }}</div></v-col>
            <v-col cols="6"><div class="text-caption">季集</div><div>{{ seasonEpisode(detail) }}</div></v-col>
            <v-col cols="6"><div class="text-caption">原始标题</div><div class="text-caption">{{ detail.release_title || '-' }}</div></v-col>
            <v-col cols="6"><div class="text-caption">订阅</div><div>{{ detail.subscription_title || '-' }}</div></v-col>
            <v-col cols="6"><div class="text-caption">规格</div><div>{{ [detail.resolution, detail.team, detail.source, detail.video_encode, detail.audio_encode, detail.subtitle].filter(Boolean).join(' · ') || '-' }}</div></v-col>
            <v-col cols="6"><div class="text-caption">质量分</div><div>{{ detail.quality_score ?? 0 }}</div></v-col>
            <v-col cols="12"><div class="text-caption">种子</div><div class="text-caption">{{ detail.info_hash || '无' }} <span v-if="detail.torrent_size">· {{ fmtSize(detail.torrent_size) }}</span> <span v-if="detail.torrent_filename">· {{ detail.torrent_filename }}</span></div></v-col>
            <v-col cols="6"><div class="text-caption">下载客户端</div><div class="text-caption">{{ detail.client_name || detail.client_id || '-' }}</div></v-col>
            <v-col cols="6"><div class="text-caption">保存路径</div><div class="text-caption">{{ detail.save_path || '-' }}</div></v-col>
            <v-col cols="6"><div class="text-caption">来源</div><div class="text-caption">{{ TRIGGER_LABEL[detail.trigger || ''] || detail.trigger || '-' }}<span v-if="detail.feed_id"> · 源#{{ detail.feed_id }}</span></div></v-col>
            <v-col v-if="detail.error_message" cols="12"><div class="text-caption text-error">错误：{{ detail.error_message }}</div></v-col>
            <v-col v-if="detail.settings_snapshot" cols="12">
              <v-divider class="my-2" />
              <div class="text-caption mb-1">订阅设置快照</div>
              <pre class="text-caption history-snapshot">{{ JSON.stringify(detail.settings_snapshot, null, 2) }}</pre>
            </v-col>
          </v-row>
        </v-card-text>
        <v-card-actions>
          <v-btn variant="tonal" color="primary" prepend-icon="mdi-timeline-clock-outline" @click="openTimelineFromDetail">该番时间线</v-btn>
          <v-spacer />
          <v-btn variant="tonal" @click="showDetail = false">关闭</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>

    <!-- 时间线 / 洗版轨迹 -->
    <v-dialog v-model="showTimeline" max-width="860" scrollable>
      <v-card>
        <v-card-title class="d-flex align-center ga-2">
          <v-icon color="primary">mdi-timeline-clock-outline</v-icon>
          <span class="text-body-1">时间线 · {{ timelineTitle || '该番订阅历史' }}</span>
        </v-card-title>
        <v-divider />
        <v-card-text>
          <v-skeleton-loader v-if="timelineLoading" type="list-item-two-line@3" />
          <v-timeline v-else density="compact" side="end" truncate-line="both">
            <v-timeline-item
              v-for="ev in timelineRows" :key="ev.id"
              :dot-color="eventMeta(ev.event_type).color" size="small"
            >
              <div class="d-flex align-center ga-2 flex-wrap">
                <v-chip size="x-small" variant="tonal" :color="eventMeta(ev.event_type).color" label>
                  {{ eventMeta(ev.event_type).label }}
                </v-chip>
                <span class="text-caption">{{ fmtTime(ev.event_at) }}</span>
                <span class="text-caption">{{ seasonEpisode(ev) }}</span>
                <v-chip v-if="ev.quality_score" size="x-small" variant="tonal" color="brown" label>分 {{ ev.quality_score }}</v-chip>
              </div>
              <div class="text-caption">{{ [ev.resolution, ev.team, ev.subtitle].filter(Boolean).join(' · ') || '-' }}</div>
              <div class="text-caption text-truncate" style="max-width: 620px" :title="ev.release_title || ''">{{ ev.release_title }}</div>
            </v-timeline-item>
            <v-timeline-item v-if="!timelineRows.length" dot-color="grey" size="small">
              <div class="text-caption">暂无该番历史</div>
            </v-timeline-item>
          </v-timeline>
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn variant="tonal" @click="showTimeline = false">关闭</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>
  </div>
</template>

<style scoped>
.history-snapshot {
  background: rgba(var(--v-theme-on-surface), 0.04);
  border-radius: 8px;
  padding: 8px;
  white-space: pre-wrap;
  word-break: break-all;
}
.min-width-0 { min-width: 0; }
</style>

<script setup lang="ts">
/**
 * OrganizeHistoryTab — 整理历史
 *
 * 功能对齐全旧前端:
 * - 元数据 Tags (季集/类型/分辨率/编码/字幕组)
 * - 路径容器 (源→目标 竖向布局)
 * - 底部详情 (转移方式/文件大小/时间/TMDB链接/失败原因)
 * - 识别日志查看弹框 (task_id 关联)
 * - 删除确认带物理删除选项
 * - 跳过/失败消息行
 */
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { organizerApi, taskHistoryApi } from '@/api'
import { useNotification, useConfirm } from '@/composables'
import ExecutionLogModal from './ExecutionLogModal.vue'
import { AsyncState, MetaTag } from '@/components/common'

defineOptions({ name: 'OrganizeHistoryTab' })

const { success, error: showError, warning, info } = useNotification()
const { confirm } = useConfirm()

const historyList = ref<any[]>([])
const historyLoading = ref(false)
const historyStats = ref<{ total: number; today_total: number; today_failed: number; by_status?: Record<string, number> } | null>(null)
const historyPage = ref(1)
const historyTotal = ref(0)
const HISTORY_PAGE_SIZE = 20
const historyHasMore = ref(true)
const historyStatusFilter = ref<string>('all')
const historySearch = ref('')
// 筛选模式: all=全部时间 / top=最近N条 / days=最近N天 / range=自定义日期范围
const historyFilterMode = ref<string>('all')
const historyTopCount = ref<number>(100)
const historyDaysCount = ref<number>(30)
const historyStartDate = ref('')
const historyEndDate = ref('')

// --- 统计卡片（对标联动记录页） ---
const historyStatChips = computed(() => {
  const s = historyStats.value
  if (!s) return []
  const by = s.by_status || {}
  return [
    { label: '累计事件', value: s.total, color: 'primary', icon: 'mdi-format-list-numbered' },
    { label: '今日新增', value: s.today_total, color: 'info', icon: 'mdi-calendar-today' },
    { label: '今日失败', value: s.today_failed, color: s.today_failed ? 'error' : 'grey', icon: 'mdi-alert-outline' },
    { label: '成功', value: by.success || 0, color: 'success', icon: 'mdi-check-circle-outline' },
    { label: '失败', value: by.failed || 0, color: 'error', icon: 'mdi-alert-circle-outline' },
    { label: '跳过', value: by.skipped || 0, color: 'warning', icon: 'mdi-skip-next' },
  ]
})

async function fetchHistoryStats() {
  // 统计随当前筛选联动；「最近 N 条」只是分页口径，不计入统计筛选
  const params = buildFilterParams()
  delete params.top
  try {
    historyStats.value = await organizerApi.getHistoryStats(params)
  } catch {
    /* 统计失败不打断列表 */
  }
}

// --- 日志查看弹框 ---
const showLogModal = ref(false)
const logTaskId = ref('')

/** 组装当前筛选对应的查询参数（列表查询与批量联动共用） */
function buildFilterParams(): Record<string, any> {
  const p: Record<string, any> = {}
  if (historyStatusFilter.value !== 'all') p.status = historyStatusFilter.value
  if (historySearch.value) p.search = historySearch.value
  if (historyFilterMode.value === 'top') {
    if (historyTopCount.value > 0) p.top = historyTopCount.value
  } else if (historyFilterMode.value === 'days') {
    if (historyDaysCount.value > 0) p.days = historyDaysCount.value
  } else if (historyFilterMode.value === 'range') {
    if (historyStartDate.value) p.start_date = historyStartDate.value
    if (historyEndDate.value) p.end_date = historyEndDate.value
  }
  return p
}

async function fetchHistory(isRefresh = false) {
  if (historyLoading.value) return
  if (isRefresh) {
    historyPage.value = 1
    historyHasMore.value = true
  }
  if (!historyHasMore.value && !isRefresh) return

  historyLoading.value = true
  try {
    const filters = buildFilterParams()
    // "最近 N 条"模式下一次拉全，无分页
    const isTopMode = historyFilterMode.value === 'top' && !!filters.top
    const data = await organizerApi.getHistory(
      isTopMode
        ? { page: 1, page_size: filters.top, ...filters }
        : { page: historyPage.value, page_size: HISTORY_PAGE_SIZE, ...filters },
    )
    const items = Array.isArray(data) ? data : (data?.items || [])
    if (isRefresh) {
      historyList.value = items
    } else {
      historyList.value = [...historyList.value, ...items]
    }
    // 「最近 N 条」模式按实际拉取的条数展示；其余模式展示服务端返回的总数
    historyTotal.value = isTopMode ? items.length : (data?.total ?? items.length)
    historyHasMore.value = isTopMode
      ? false
      : items.length >= HISTORY_PAGE_SIZE && historyList.value.length < historyTotal.value
    historyPage.value += 1
    fetchHistoryStats()
  } catch (e) {
    // 静默
  } finally {
    historyLoading.value = false
  }
}

function filterHistory(status?: string) {
  historyStatusFilter.value = status || 'all'
  fetchHistory(true)
}

function searchHistory() {
  fetchHistory(true)
}

async function retryHistoryItem(item: any) {
  const pure = !!item?.pure_move
  const ok = await confirm({
    title: '确认重试',
    content: pure
      ? '将按纯搬运方式重新搬运（不识别，绕过历史去重）。进度可在「任务历史」中查看。'
      : '将根据源路径重新执行识别与整理流程（绕过历史去重）。进度可在「任务历史」中查看。',
    confirmText: '确定重试',
  })
  if (!ok) return
  try {
    const data = await organizerApi.retryHistory(item.id)
    if (data?.success) {
      success(data.message || '重试已启动')
    } else {
      showError(data?.message || '重试失败')
    }
  } catch (e: any) {
    showError('重试失败: ' + e.message)
  }
}

async function deleteHistoryItem(item: any) {
  let deleteFile = false
  const ok = await confirm({
    title: '确认删除',
    content: '确定要删除这条整理记录吗？',
    confirmColor: 'error',
  })
  if (!ok) return
  try {
    await organizerApi.deleteHistory(item.id, deleteFile)
    success('已删除')
    historyList.value = historyList.value.filter((h: any) => h.id !== item.id)
    historyTotal.value = Math.max(0, historyTotal.value - 1)
    fetchHistoryStats()
  } catch (e) {
    showError('删除失败')
  }
}

async function clearAllHistory() {
  const ok = await confirm({ title: '确认清空', content: '确定要清空所有整理历史记录吗？此操作不可逆，不会影响磁盘上的文件。', confirmColor: 'error' })
  if (!ok) return
  try {
    await organizerApi.clearHistory()
    success('历史记录已清空')
    historyList.value = []
    historyPage.value = 1
    historyTotal.value = 0
    historyHasMore.value = false
    historyStats.value = null
    fetchHistoryStats()
  } catch (e) {
    showError('清空失败')
  }
}

// --- 日志查看 ---
function viewTaskLog(item: any) {
  if (!item.task_id) {
    warning('该记录未关联识别日志（旧数据不支持查看日志）')
    return
  }
  logTaskId.value = item.task_id
  showLogModal.value = true
}

// --- STRM 联动（单条独立生成 / 按筛选批量生成，避免全库遍历） ---
const strmLinkLoadingId = ref<number | null>(null)
const strmLinkBatchLoading = ref(false)

function currentStrmFilters() {
  return { select_all: true, ...buildFilterParams() }
}

async function strmLinkItem(item: any) {
  const ok = await confirm({
    title: '确认生成 STRM',
    content: '将对该记录的目标文件执行 STRM 联动：匹配 STRM 任务后生成 STRM，并同步源目录中已存在的元数据/字幕（不会向 TMDB 拉取新元数据）。进度可在「任务历史」中查看。',
    confirmText: '开始执行',
  })
  if (!ok) return
  strmLinkLoadingId.value = item.id
  try {
    const data = await organizerApi.strmLinkHistory({ history_ids: [item.id] })
    if (data?.success) {
      success('已提交后台执行，进度可在「任务历史」中查看')
    } else {
      showError(data?.message || '提交失败')
    }
  } catch (e: any) {
    showError('提交失败: ' + e.message)
  } finally {
    strmLinkLoadingId.value = null
  }
}

/** 按当前筛选条件批量执行 STRM 联动（服务端按条件全量处理，不依赖已加载条数） */
async function strmLinkFiltered() {
  strmLinkBatchLoading.value = true
  let matched = 0
  try {
    const data = await organizerApi.strmLinkHistory({ ...currentStrmFilters(), count_only: true })
    matched = data?.matched ?? 0
  } catch (e: any) {
    showError('查询命中数量失败: ' + e.message)
    strmLinkBatchLoading.value = false
    return
  }
  strmLinkBatchLoading.value = false

  if (!matched) {
    warning('当前筛选条件下没有可处理的记录（需为成功/跳过状态且有目标路径）')
    return
  }
  const ok = await confirm({
    title: '按筛选条件批量生成 STRM',
    content: `当前筛选条件下共命中 ${matched} 条记录（成功/跳过），将逐条匹配 STRM 任务并生成 STRM + 同步源目录已存在的元数据/字幕。进度可在「任务历史」中查看。`,
    confirmText: `开始执行 (${matched})`,
  })
  if (!ok) return
  strmLinkBatchLoading.value = true
  try {
    const data = await organizerApi.strmLinkHistory(currentStrmFilters())
    if (data?.success) {
      success(`已提交后台执行，共 ${data.matched} 条，进度可在「任务历史」中查看`)
    } else {
      showError(data?.message || '提交失败')
    }
  } catch (e: any) {
    showError('提交失败: ' + e.message)
  } finally {
    strmLinkBatchLoading.value = false
  }
}

// --- 辅助函数 ---
function historyStatusColor(status: string): string {
  if (status === 'success') return 'success'
  if (status === 'failed' || status === 'error') return 'error'
  if (status === 'skipped') return 'warning'
  return 'default'
}

function historyStatusLabel(status: string): string {
  if (status === 'success') return '成功'
  if (status === 'failed' || status === 'error') return '失败'
  if (status === 'skipped') return '跳过'
  return status || '-'
}

function getActionLabel(type: string): string {
  const map: Record<string, string> = {
    move: '移动',
    copy: '复制',
    link: '硬链',
    symlink: '符号链接',
    hardlink: '硬链接',
    cd2_move: 'CD2移动',
    cd2_copy: 'CD2复制',
  }
  return map[type] || type || '-'
}

function formatTime(timeStr: string): string {
  if (!timeStr) return '-'
  return timeStr.replace('T', ' ').split('.')[0]
}

function getTmdbUrl(item: any): string {
  if (!item.tmdb_id) return ''
  const type = item.media_type === '电影' ? 'movie' : 'tv'
  return `https://www.themoviedb.org/${type}/${item.tmdb_id}`
}

function getBangumiUrl(item: any): string {
  if (!item.bgm_id) return ''
  return `https://bangumi.tv/subject/${item.bgm_id}`
}

// --- 无限滚动（与元数据资产同款：IntersectionObserver 哨兵触底自动加载） ---
const historySentinelRef = ref<HTMLElement | null>(null)
let historyObserver: IntersectionObserver | null = null

function setupHistoryObserver() {
  cleanupHistoryObserver()
  nextTick(() => {
    const el = historySentinelRef.value
    if (!el) return
    historyObserver = new IntersectionObserver((entries) => {
      if (entries[0].isIntersecting && !historyLoading.value && historyHasMore.value) {
        fetchHistory()
      }
    }, { rootMargin: '300px' })
    historyObserver.observe(el)
  })
}

function cleanupHistoryObserver() {
  if (historyObserver) {
    historyObserver.disconnect()
    historyObserver = null
  }
}

// 列表长度变化（首屏/刷新/追加）后重新绑定哨兵
watch(() => historyList.value.length, () => {
  if (historyHasMore.value) setupHistoryObserver()
})

// 首次挂载时自动加载数据
onMounted(() => {
  if (historyList.value.length === 0) {
    fetchHistory()
  }
})

onUnmounted(cleanupHistoryObserver)

// 暴露 fetchHistory 给父组件
defineExpose({ fetchHistory })
</script>

<template>
  <div>
    <!-- 统计概览 -->
    <div v-if="historyStatChips.length" class="d-flex ga-2 mb-4 flex-wrap">
      <v-chip v-for="chip in historyStatChips" :key="chip.label" variant="tonal" :color="chip.color" size="small">
        <v-icon start size="14">{{ chip.icon }}</v-icon>
        {{ chip.label }} {{ chip.value }}
      </v-chip>
    </div>

    <!-- 筛选栏 -->
    <div class="d-flex ga-2 mb-4 flex-wrap align-center">
      <v-text-field
        v-model="historySearch"
        label="搜索标题或文件名"
        density="compact"
        variant="outlined"
        prepend-inner-icon="mdi-magnify"
        clearable
        hide-details
        class="org-search-field"
        enterkeyhint="search"
        @keydown.enter.prevent="searchHistory"
        @click:clear="historySearch = ''; searchHistory()"
      />
      <!-- 移动端软键盘不一定触发 Enter 键事件，这里补一个可见的搜索按钮 -->
      <v-btn variant="tonal" size="small" prepend-icon="mdi-magnify" @click="searchHistory">搜索</v-btn>
      <v-chip :color="historyStatusFilter === 'all' ? 'primary' : undefined" :variant="historyStatusFilter === 'all' ? 'flat' : 'outlined'" size="small" label class="cursor-pointer history-filter-chip" @click="filterHistory()">全部</v-chip>
      <v-chip :color="historyStatusFilter === 'success' ? 'primary' : undefined" :variant="historyStatusFilter === 'success' ? 'flat' : 'outlined'" size="small" label class="cursor-pointer history-filter-chip" @click="filterHistory('success')">成功</v-chip>
      <v-chip :color="historyStatusFilter === 'failed' ? 'primary' : undefined" :variant="historyStatusFilter === 'failed' ? 'flat' : 'outlined'" size="small" label class="cursor-pointer history-filter-chip" @click="filterHistory('failed')">失败</v-chip>
      <v-chip :color="historyStatusFilter === 'skipped' ? 'primary' : undefined" :variant="historyStatusFilter === 'skipped' ? 'flat' : 'outlined'" size="small" label class="cursor-pointer history-filter-chip" @click="filterHistory('skipped')">跳过</v-chip>
      <v-spacer />
      <v-btn
        variant="tonal" color="info" size="small"
        prepend-icon="mdi-link-variant"
        :loading="strmLinkBatchLoading"
        @click="strmLinkFiltered"
      >按筛选生成 STRM</v-btn>
      <v-select
        v-model="historyFilterMode"
        :items="[
          { title: '全部时间', value: 'all' },
          { title: '最近 N 条', value: 'top' },
          { title: '最近 N 天', value: 'days' },
          { title: '日期范围', value: 'range' },
        ]"
        label="时间"
        density="compact"
        variant="outlined"
        hide-details
        style="max-width: 130px"
        @update:model-value="fetchHistory(true)"
      />
      <v-text-field
        v-if="historyFilterMode === 'top'"
        v-model.number="historyTopCount"
        label="条数"
        type="number"
        min="1"
        density="compact"
        variant="outlined"
        hide-details
        style="max-width: 100px"
        @keyup.enter="fetchHistory(true)"
        @blur="fetchHistory(true)"
      />
      <v-text-field
        v-if="historyFilterMode === 'days'"
        v-model.number="historyDaysCount"
        label="天数"
        type="number"
        min="1"
        density="compact"
        variant="outlined"
        hide-details
        style="max-width: 100px"
        @keyup.enter="fetchHistory(true)"
        @blur="fetchHistory(true)"
      />
      <template v-if="historyFilterMode === 'range'">
        <v-text-field
          v-model="historyStartDate"
          label="开始日期"
          type="date"
          density="compact"
          variant="outlined"
          hide-details
          style="max-width: 150px"
          @change="fetchHistory(true)"
        />
        <v-text-field
          v-model="historyEndDate"
          label="结束日期"
          type="date"
          density="compact"
          variant="outlined"
          hide-details
          style="max-width: 150px"
          @change="fetchHistory(true)"
        />
      </template>
      <v-btn variant="tonal" color="error" size="small" prepend-icon="mdi-delete-sweep-outline" @click="clearAllHistory">清空历史</v-btn>
    </div>

    <AsyncState
      :loading="historyLoading && historyList.length === 0"
      :empty="!historyLoading && historyList.length === 0"
      empty-icon="mdi-history"
      empty-title="暂无整理历史"
      empty-description="执行整理任务后，历史记录会显示在这里"
    >
      <template #loading><v-skeleton-loader type="list-item@5" /></template>
      <div>
      <v-card
        v-for="item in historyList"
        :key="item.id"
        class="org-history-item glass-card mb-3 pa-4 am-cv-auto"
      >
        <!-- 1. Header: Title + Meta Tags + Status -->
        <div class="d-flex align-center justify-space-between ga-2">
          <div class="d-flex align-center ga-2 flex-wrap flex-grow-1 min-width-0">
            <span class="text-subtitle-1 font-weight-bold text-truncate">{{ item.title || item.filename || '-' }}</span>
            <span v-if="item.year" class="text-caption text-medium-emphasis">({{ item.year }})</span>
            <!-- 元数据 Tags -->
            <MetaTag v-if="item.season || item.episode" label="季集" class="meta-tag meta-tag--season">
              S{{ String(item.season || 0).padStart(2, '0') }}E{{ item.episode || '?' }}
            </MetaTag>
            <MetaTag v-if="item.media_type" label="媒体类型" class="meta-tag meta-tag--type">
              {{ item.media_type }}
            </MetaTag>
            <MetaTag v-if="item.resolution" label="分辨率" class="meta-tag meta-tag--resolution">
              {{ item.resolution }}
            </MetaTag>
            <MetaTag v-if="item.video_encode" label="视频编码" class="meta-tag meta-tag--encode">
              {{ item.video_encode }}
            </MetaTag>
            <MetaTag v-if="item.team" label="制作组" class="meta-tag meta-tag--team">
              {{ item.team }}
            </MetaTag>
          </div>
          <div class="d-flex align-center ga-2 flex-shrink-0">
            <v-chip v-if="item.pure_move" size="x-small" color="info" variant="tonal" class="flex-shrink-0">
              <v-icon start size="x-small">mdi-folder-move</v-icon>纯搬运
            </v-chip>
            <v-chip v-if="item.is_retry" size="x-small" color="deep-purple" variant="tonal" class="flex-shrink-0">
              <v-icon start size="x-small">mdi-refresh</v-icon>重试
            </v-chip>
            <v-chip size="small" :color="historyStatusColor(item.status)" variant="tonal" class="flex-shrink-0">
              {{ historyStatusLabel(item.status) }}
            </v-chip>
          </div>
        </div>

        <!-- 跳过消息 -->
        <v-alert v-if="item.status === 'skipped' && item.message" type="warning" density="compact" variant="tonal" class="mt-2" :text="item.message" />

        <!-- 失败消息 -->
        <v-alert v-if="(item.status === 'failed' || item.status === 'error') && item.message" type="error" density="compact" variant="tonal" class="mt-2" :text="item.message" />

        <!-- 2. Paths (Vertical Stacked) -->
        <div v-if="item.source_path" class="org-path-container mt-3">
          <div class="org-path-item">
            <v-chip
              v-if="item.source_via"
              size="x-small"
              variant="flat"
              class="meta-tag flex-shrink-0"
              :class="item.source_via === 'cd2' ? 'meta-tag--via-cd2' : 'meta-tag--via-local'"
            >
              {{ item.source_via === 'cd2' ? 'CD2' : '本地' }}
            </v-chip>
            <span class="org-path-text" :title="item.source_path">{{ item.source_path }}</span>
          </div>
          <div class="org-path-divider">
            <v-icon size="14">mdi-arrow-down</v-icon>
          </div>
          <div v-if="item.target_path" class="org-path-item">
            <v-chip
              v-if="item.target_via"
              size="x-small"
              variant="flat"
              class="meta-tag flex-shrink-0"
              :class="item.target_via === 'cd2' ? 'meta-tag--via-cd2' : 'meta-tag--via-local'"
            >
              {{ item.target_via === 'cd2' ? 'CD2' : '本地' }}
            </v-chip>
            <span class="org-path-text org-path-target" :title="item.target_path">{{ item.target_path }}</span>
          </div>
        </div>

        <!-- 随行文件（字幕/音轨）去向 -->
        <div v-if="item.related_files?.length" class="mt-2 related-files-box">
          <div class="related-files-title">
            <v-icon size="13" class="mr-1">mdi-paperclip</v-icon>随行文件 ({{ item.related_files.length }})
          </div>
          <div v-for="(rf, i) in item.related_files" :key="i" class="related-file-item">
            <div class="related-file-head">
              <v-icon size="13" :color="rf.status === 'success' ? 'success' : (rf.status === 'skipped' ? 'warning' : 'error')">
                {{ rf.status === 'success' ? 'mdi-check-circle' : (rf.status === 'skipped' ? 'mdi-skip-next' : 'mdi-alert-circle') }}
              </v-icon>
              <span class="related-file-name">{{ rf.filename }}</span>
            </div>
            <div v-if="rf.target_path" class="related-file-target" :title="rf.target_path">→ {{ rf.target_path }}</div>
            <div v-if="rf.subset === 'missing'" class="related-file-subset related-file-subset--warn">
              <v-icon size="12" class="mr-1">mdi-format-font</v-icon>
              未内嵌字体（缺：{{ (rf.missing_fonts || []).join('、') || '未知' }}）
            </div>
            <div v-else-if="rf.subset === 'success'" class="related-file-subset">
              <v-icon size="12" class="mr-1">mdi-check-decagram-outline</v-icon>
              已内嵌字体
            </div>
          </div>
        </div>

        <!-- 3. Footer: Details + Actions -->
        <div class="d-flex align-center justify-space-between flex-wrap ga-2 mt-3">
          <div class="d-flex align-center ga-2 flex-wrap min-width-0">
            <MetaTag label="操作类型" class="meta-tag meta-tag--action" v-if="item.action_type">
              {{ getActionLabel(item.action_type) }}
            </MetaTag>
            <MetaTag label="文件大小" class="meta-tag meta-tag--size" v-if="item.file_size">
              {{ item.file_size }}
            </MetaTag>
            <MetaTag label="处理时间" class="meta-tag meta-tag--time" v-if="item.processed_at">
              {{ formatTime(item.processed_at) }}
            </MetaTag>
            <MetaTag
              v-if="item.tmdb_id"
              label="TMDB ID"
              :href="getTmdbUrl(item)"
              target="_blank"
              class="meta-tag meta-tag--tmdb"
            >
              TMDB: {{ item.tmdb_id }}
            </MetaTag>
            <MetaTag
              v-if="item.bgm_id"
              label="BGM ID"
              :href="getBangumiUrl(item)"
              target="_blank"
              class="meta-tag meta-tag--bgm"
            >
              BGM: {{ item.bgm_id }}
            </MetaTag>
          </div>
          <div class="d-flex align-center ga-1 flex-shrink-0">
            <v-btn
              v-if="item.target_path && item.status !== 'failed'"
              size="small" variant="tonal" color="success"
              prepend-icon="mdi-link-variant"
              :loading="strmLinkLoadingId === item.id"
              @click="strmLinkItem(item)"
            >STRM</v-btn>
            <v-btn v-if="item.task_id" size="small" variant="tonal" color="info" prepend-icon="mdi-file-document-outline" @click="viewTaskLog(item)">日志</v-btn>
            <v-btn size="small" variant="tonal" color="warning" prepend-icon="mdi-refresh" @click="retryHistoryItem(item)">重试</v-btn>
            <v-btn size="small" variant="tonal" color="error" prepend-icon="mdi-delete-outline" @click="deleteHistoryItem(item)">删除</v-btn>
          </div>
        </div>
      </v-card>

      <div ref="historySentinelRef" style="min-height: 1px">
        <div v-if="historyLoading && historyList.length > 0" class="text-center pa-4">
          <v-progress-circular indeterminate size="24" class="mr-2" />加载中...
        </div>
        <div v-else-if="!historyHasMore && historyList.length > 0" class="text-center pa-4 text-caption text-medium-emphasis">
          已全部加载（共 {{ historyTotal }} 条）
        </div>
      </div>
      </div>
    </AsyncState>

    <!-- 识别日志查看弹框 -->
    <ExecutionLogModal v-model="showLogModal" :task-id="logTaskId" />
  </div>
</template>

<!-- scoped 样式已迁移至 styles/cards.css（.history-filter-chip / .related-files-*，与 RapidRetryTab、ExecutionLogModal 共用） -->

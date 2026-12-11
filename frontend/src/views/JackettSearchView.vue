<script setup lang="ts">
/**
 * JackettSearchView — Jackett 资源搜索
 *
 * 功能: 全网资源聚合搜索与下载
 */
import { ref, computed, nextTick, onMounted, onUnmounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { clientsApi, api } from '@/api'
import { useNotification } from '@/composables'
import { useNavigationStore } from '@/stores'
import { MetaTag, EmptyState } from '@/components/common'
import DownloadTaskDialog from '@/components/download/DownloadTaskDialog.vue'
import ResourceProcessDialog from '@/components/download/ResourceProcessDialog.vue'

defineOptions({ name: 'JackettSearchView' })

const { error: showError, info: showInfo } = useNotification()
const navStore = useNavigationStore()
const router = useRouter()

const keyword = ref('')
const loading = ref(false)
const results = ref<any[]>([])
const searched = ref(false)
// 分页 / 触底加载
const PAGE_SIZE = 30
const total = ref(0)
const hasMore = ref(true)
const loadingMore = ref(false)
const clients = ref<any[]>([])
const downloadDialog = ref<InstanceType<typeof DownloadTaskDialog> | null>(null)
const processDialog = ref<InstanceType<typeof ResourceProcessDialog> | null>(null)
// 批量处理：在搜索结果里提前勾选
const selectedKeys = ref<Set<string>>(new Set())
const indexers = ref<any[]>([])
const selectedIndexerId = ref<string>('all')

// Jackett 配置状态：资源搜索 / 订阅补全 共用同一套配置，没配就搜不到东西
const jackettConfigured = ref(true)
const jackettUrl = ref('')

async function fetchJackettStatus() {
  try {
    const data = await api.get<any>('/api/jackett/status')
    jackettConfigured.value = !!data?.configured
    jackettUrl.value = data?.url || ''
  } catch { /* 状态查询失败不阻塞页面 */ }
}

function goJackettSettings() {
  router.push('/settings')
}

async function fetchIndexers() {
  try {
    const data = await api.get<any[]>('/api/jackett/indexers')
    indexers.value = [{ id: 'all', name: '所有站点' }, ...(data || [])]
  } catch (e) {
    console.error('Failed to fetch indexers', e)
  }
}

async function fetchClients() {
  try {
    clients.value = await clientsApi.getClients()
  } catch (e) {
    console.error('Failed to fetch clients', e)
  }
}

async function fetchPage(append = false) {
  if (append && (!hasMore.value || loadingMore.value || loading.value)) return
  const kw = (keyword.value ?? '').trim()
  if (!append) {
    loading.value = true
    results.value = []
    total.value = 0
    hasMore.value = true
    recognizedMap.value = {}
    recognizingKey.value = null
    selectedKeys.value = new Set()
  } else {
    loadingMore.value = true
  }
  try {
    const data = await api.get<any>('/api/jackett/search', {
      params: {
        keyword: kw,
        indexer: selectedIndexerId.value,
        offset: append ? results.value.length : 0,
        limit: PAGE_SIZE,
      },
    })
    const items: any[] = Array.isArray(data?.items) ? data.items : Array.isArray(data) ? data : []
    const totalCount = typeof data?.total === 'number' ? data.total : items.length
    results.value = append ? results.value.concat(items) : items
    total.value = totalCount
    hasMore.value = results.value.length < totalCount
    searched.value = true
  } catch (e) {
    showError('搜索失败')
    if (!append) hasMore.value = false
  } finally {
    loading.value = false
    loadingMore.value = false
  }
}

function handleSearch() {
  fetchPage(false)
}

// ---------- 触底自动加载（与元数据资产同款：IntersectionObserver 哨兵） ----------
const sentinelRef = ref<HTMLElement | null>(null)
let observer: IntersectionObserver | null = null

function setupObserver() {
  cleanupObserver()
  nextTick(() => {
    const el = sentinelRef.value
    if (!el) return
    observer = new IntersectionObserver(
      (entries) => {
        if (entries[0].isIntersecting && !loading.value && !loadingMore.value && hasMore.value) {
          fetchPage(true)
        }
      },
      { rootMargin: '300px' },
    )
    observer.observe(el)
  })
}
function cleanupObserver() {
  if (observer) {
    observer.disconnect()
    observer = null
  }
}
watch(
  () => results.value.length,
  () => {
    if (hasMore.value) setupObserver()
    else cleanupObserver()
  },
)
onUnmounted(cleanupObserver)

function openDownload(item: any) {
  downloadDialog.value?.open({
    url: item.link,
    title: item.title,
    defaultTags: 'JackettSearch',
    context: item,
  })
}

// ---------- 批量处理：搜索结果提前勾选 ----------
const selectedResults = computed<any[]>(() =>
  results.value.filter((it: any) => selectedKeys.value.has(itemKey(it))),
)

function isRowSelected(item: any): boolean {
  return selectedKeys.value.has(itemKey(item))
}

function toggleRow(item: any, value?: boolean | null) {
  const key = itemKey(item)
  const next = new Set(selectedKeys.value)
  const on = value === undefined ? !next.has(key) : !!value
  if (on) next.add(key)
  else next.delete(key)
  selectedKeys.value = next
}

function selectAllRows() {
  selectedKeys.value = new Set(results.value.map((it: any) => itemKey(it)))
}

function clearRows() {
  selectedKeys.value = new Set()
}

function openBatchProcess() {
  const list = selectedResults.value.map((it: any) => ({
    title: it.title,
    link: it.link,
    description: it.description || null,
    guid: it.guid || null,
    fallback_link: it.fallback_link || null,
    size: it.size ?? null,
  }))
  if (!list.length) return
  processDialog.value?.open(list)
}

async function pushDownload(p: {
  clientId: string
  url: string
  savePath?: string
  category?: string
  tags?: string
}) {
  const data: any = await clientsApi.manualDownload({
    client_id: p.clientId,
    url: p.url,
    save_path: p.savePath,
    category: p.category,
    tags: p.tags,
  })
  return { ok: !!data?.success, message: data?.message }
}

// ---------- 单条识别（与订阅补全共用同一套识别实现） ----------
const recognizingKey = ref<string | null>(null)
const recognizedMap = ref<Record<string, any>>({})

function itemKey(item: any): string {
  return item.guid || item.link || item.title
}

function recognizedOf(item: any) {
  return recognizedMap.value[itemKey(item)]
}

function isRecognizing(item: any): boolean {
  return recognizingKey.value === itemKey(item)
}

function tmdbUrl(result: any): string {
  const type = result?.media_type === 'movie' ? 'movie' : 'tv'
  return `https://www.themoviedb.org/${type}/${result?.tmdb_id}`
}

async function handleRecognize(item: any) {
  const key = itemKey(item)
  recognizingKey.value = key
  try {
    const data = await api.post<any>('/api/jackett/recognize', {
      title: item.title,
      description: item.description || null,
    })
    if (data?.success && data.result) {
      recognizedMap.value = { ...recognizedMap.value, [key]: data.result }
    } else {
      recognizedMap.value = { ...recognizedMap.value, [key]: { failed: true } }
      showInfo(data?.message || '未识别到匹配的番剧')
    }
  } catch (e: any) {
    showError('识别失败: ' + (e?.message || '未知错误'))
  } finally {
    recognizingKey.value = null
  }
}

function formatSize(sizeStr: string) {
  const size = parseInt(sizeStr)
  if (isNaN(size) || size === 0) return 'Unknown'
  const i = Math.floor(Math.log(size) / Math.log(1024))
  return (size / Math.pow(1024, i)).toFixed(2) + ' ' + ['B', 'KB', 'MB', 'GB', 'TB'][i]
}

// 记忆搜索状态
watch(keyword, (v) => {
  if (v) localStorage.setItem('apm_jackett_last_keyword', v)
  else localStorage.removeItem('apm_jackett_last_keyword')
})
watch(selectedIndexerId, (v) => {
  if (v) localStorage.setItem('apm_jackett_last_indexer', v)
})

onMounted(() => {
  fetchJackettStatus()
  fetchClients()
  fetchIndexers()
  // 优先使用从详情页传递过来的搜索关键词（仅填入，不自动搜索）
  if (navStore.searchKeyword) {
    keyword.value = navStore.searchKeyword
    navStore.searchKeyword = '' // 消费后清空，避免下次进入仍填充
    return
  }
  // 恢复上次搜索关键词（仅填入，不自动搜索）
  const lastKeyword = localStorage.getItem('apm_jackett_last_keyword')
  if (lastKeyword) {
    keyword.value = lastKeyword
  }
})
</script>

<template>
  <v-container fluid class="pa-4 pa-md-6">
    <!-- Jackett 未配置提示（资源搜索 / 订阅补全共用同一套 Jackett 配置） -->
    <v-alert
      v-if="!jackettConfigured"
      type="warning"
      variant="tonal"
      density="compact"
      class="mb-4"
      icon="mdi-magnify-scan"
    >
      <div class="font-weight-medium">Jackett 未配置 —— 资源搜索、订阅补全都依赖它</div>
      <div class="text-caption mt-1">
        请到「系统设置 → 基础配置 → Jackett 设置」填写 Jackett URL 与 API Key；未配置时搜索只会返回空结果（不会报错）。
      </div>
      <template #append>
        <v-btn size="small" variant="tonal" color="warning" prepend-icon="mdi-cog-outline" @click="goJackettSettings">去设置</v-btn>
      </template>
    </v-alert>

    <!-- 搜索栏 -->
    <v-card class="glass-card mb-4">
      <v-card-text class="pa-4">
        <v-row align="center">
          <v-col cols="12" md="8">
            <v-text-field
              v-model="keyword"
              placeholder="输入动画名称、电影关键字..."
              prepend-inner-icon="mdi-magnify"
              variant="outlined"
              density="comfortable"
              hide-details
              clearable
              @keyup.enter="handleSearch"
            >
              <template #append-inner>
                <v-btn variant="tonal" color="primary" size="small" :loading="loading" @click="handleSearch">
                  搜索
                </v-btn>
              </template>
            </v-text-field>
          </v-col>
          <v-col cols="12" md="4">
            <v-select
              v-model="selectedIndexerId"
              :items="indexers.map(i => ({ title: i.name, value: i.id }))"
              label="搜索范围"
              variant="outlined"
              density="comfortable"
              hide-details
            />
          </v-col>
        </v-row>
      </v-card-text>
    </v-card>

    <!-- 搜索结果 -->
    <div v-if="loading" class="d-flex justify-center pa-8">
      <v-progress-circular indeterminate color="primary" size="32" />
    </div>

    <template v-else>
      <div v-if="results.length > 0" class="d-flex flex-column ga-3">
        <!-- 批量选择工具条 -->
        <v-card class="glass-card pa-3" flat>
          <div class="d-flex align-center ga-3 flex-wrap">
            <v-chip size="small" variant="tonal">已选 {{ selectedResults.length }} · 已加载 {{ results.length }} / {{ total }}</v-chip>
            <v-spacer />
            <v-btn size="small" variant="text" @click="selectAllRows">全选</v-btn>
            <v-btn size="small" variant="text" @click="clearRows">清空</v-btn>
            <v-btn
              size="small"
              variant="tonal"
              color="primary"
              prepend-icon="mdi-tune-variant"
              :disabled="!selectedResults.length"
              @click="openBatchProcess"
            >
              批量处理（{{ selectedResults.length }}）
            </v-btn>
          </div>
        </v-card>

        <v-card v-for="item in results" :key="item.guid" class="glass-card hover-lift" variant="flat">
          <v-card-text class="pa-4">
            <div class="d-flex align-start justify-space-between ga-3">
              <v-checkbox
                :model-value="isRowSelected(item)"
                density="compact"
                hide-details
                class="flex-shrink-0 mt-1"
                @update:model-value="(v) => toggleRow(item, v)"
              />
              <div class="flex-grow-1 min-width-0">
                <div class="text-subtitle-1 font-weight-bold text-truncate-2" :title="item.title">{{ item.title }}</div>
                <div v-if="item.description" class="text-body-2 text-medium-emphasis mt-1" style="line-height: 1.5; word-break: break-all">{{ item.description }}</div>
                <div class="meta-tags mt-2">
                  <MetaTag v-if="item.indexer" label="索引站" class="meta-tag meta-tag--feed">{{ item.indexer }}</MetaTag>
                  <MetaTag label="文件大小" class="meta-tag meta-tag--size">{{ formatSize(item.size) }}</MetaTag>
                </div>

                <!-- 识别结果（版式对齐「订阅源详情」：🎯标题行 + meta-tags 标签行） -->
                <div v-if="recognizedOf(item)" class="mt-2">
                  <template v-if="recognizedOf(item).failed">
                    <div class="meta-tags">
                      <MetaTag label="识别状态" variant="tonal" class="meta-tag meta-tag--miss">未识别</MetaTag>
                    </div>
                  </template>
                  <template v-else>
                    <div class="text-caption font-weight-bold text-truncate">
                      🎯 {{ recognizedOf(item).title || '-' }}<span v-if="recognizedOf(item).year" class="text-medium-emphasis">（{{ recognizedOf(item).year }}）</span>
                    </div>
                    <div class="meta-tags mt-1">
                      <MetaTag v-if="recognizedOf(item).tmdb_id" label="TMDB ID" :href="tmdbUrl(recognizedOf(item))" target="_blank" class="meta-tag meta-tag--tmdb">
                        ID: {{ recognizedOf(item).tmdb_id }}
                      </MetaTag>
                      <MetaTag label="媒体类型" class="meta-tag meta-tag--type">
                        {{ recognizedOf(item).media_type === 'movie' ? '电影' : '剧集' }}
                      </MetaTag>
                      <MetaTag v-if="recognizedOf(item).media_type !== 'movie'" label="季集" class="meta-tag meta-tag--season">
                        S{{ recognizedOf(item).season || 1 }} E{{ recognizedOf(item).episode || '-' }}
                      </MetaTag>
                      <MetaTag v-if="recognizedOf(item).team" label="制作组" class="meta-tag meta-tag--team">{{ recognizedOf(item).team }}</MetaTag>
                      <MetaTag v-if="recognizedOf(item).source" label="介质来源" class="meta-tag meta-tag--source">{{ recognizedOf(item).source }}</MetaTag>
                      <MetaTag v-if="recognizedOf(item).platform" label="发布平台" class="meta-tag meta-tag--source">{{ recognizedOf(item).platform }}</MetaTag>
                      <MetaTag v-if="recognizedOf(item).resolution" label="分辨率" class="meta-tag meta-tag--resolution">{{ recognizedOf(item).resolution }}</MetaTag>
                      <MetaTag v-if="recognizedOf(item).video_effect" label="视频特效" class="meta-tag meta-tag--encode">{{ recognizedOf(item).video_effect }}</MetaTag>
                      <MetaTag v-if="recognizedOf(item).video_encode" label="视频编码" class="meta-tag meta-tag--encode">{{ recognizedOf(item).video_encode }}</MetaTag>
                      <MetaTag v-if="recognizedOf(item).audio_encode" label="音频编码" class="meta-tag meta-tag--encode">{{ recognizedOf(item).audio_encode }}</MetaTag>
                      <MetaTag v-if="recognizedOf(item).subtitle" label="字幕语言" class="meta-tag meta-tag--encode">{{ recognizedOf(item).subtitle }}</MetaTag>
                    </div>
                  </template>
                </div>
              </div>

              <div class="d-flex flex-column ga-2 flex-shrink-0">
                <v-btn
                  color="success"
                  variant="tonal"
                  size="small"
                  prepend-icon="mdi-tag-search"
                  :loading="isRecognizing(item)"
                  @click="handleRecognize(item)"
                >
                  识别
                </v-btn>
                <v-btn
                  color="primary"
                  variant="tonal"
                  size="small"
                  prepend-icon="mdi-download"
                  @click="openDownload(item)"
                >
                  下载
                </v-btn>
              </div>
            </div>
          </v-card-text>
        </v-card>

        <!-- 触底加载哨兵 + 状态 -->
        <div ref="sentinelRef"></div>
        <div v-if="loadingMore" class="d-flex justify-center pa-3">
          <v-progress-circular indeterminate color="primary" size="24" />
        </div>
        <div v-else-if="!hasMore" class="text-center text-caption text-medium-emphasis pa-2">
          已加载全部（共 {{ total }} 条）
        </div>
      </div>

      <v-card v-else-if="!searched" class="glass-card">
        <EmptyState
          icon="mdi-magnify"
          title="开始搜索"
          description="输入动画 / 电影关键词，选择搜索范围后开始搜索"
        />
      </v-card>
      <v-card v-else class="glass-card">
        <EmptyState
          icon="mdi-file-search-outline"
          icon-color="warning"
          title="没有找到相关资源"
          description="换个关键词或调整搜索范围再试试"
        />
      </v-card>
    </template>

    <DownloadTaskDialog ref="downloadDialog" :clients="clients" :submit="pushDownload" title="下载" />
    <ResourceProcessDialog ref="processDialog" />
  </v-container>
</template>



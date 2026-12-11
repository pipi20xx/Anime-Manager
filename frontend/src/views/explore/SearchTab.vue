<script setup lang="ts">
/**
 * SearchTab — 聚合搜索
 *
 * 对标旧前端 SearchTabDesktop:
 * - 两个开关（TMDB / Bangumi）自由选择搜索源，勾选什么就搜什么
 * - 结果分组展示: Bangumi (番剧) / TMDB (电影) / TMDB (剧集)
 * - 已订阅状态标记
 * - 记忆搜索关键词
 */
import { ref, computed, onMounted } from 'vue'
import { exploreApi, subscriptionApi } from '@/api'
import { useNotification } from '@/composables'
import { getImg } from '@/composables/useDataCenter'
import { useNavigationStore } from '@/stores'
import { EmptyState, PosterImage } from '@/components/common'

defineOptions({ name: 'SearchTab' })

const { error: showError } = useNotification()
const navStore = useNavigationStore()

const keyword = ref('')
const SEARCH_HISTORY_KEY = 'apm_explore_search_history'
const searchHistory = ref<string[]>([])
function loadSearchHistory() {
  try {
    const raw = localStorage.getItem(SEARCH_HISTORY_KEY)
    if (raw) searchHistory.value = JSON.parse(raw) || []
  } catch { /* ignore */ }
}
function pushSearchHistory(kw: string) {
  const k = String(kw || '').trim()
  if (!k) return
  searchHistory.value = [k, ...searchHistory.value.filter(x => x !== k)].slice(0, 8)
  try { localStorage.setItem(SEARCH_HISTORY_KEY, JSON.stringify(searchHistory.value)) } catch { /* ignore */ }
}
function clearSearchHistory() {
  searchHistory.value = []
  try { localStorage.removeItem(SEARCH_HISTORY_KEY) } catch { /* ignore */ }
}
function searchFromHistory(kw: string) {
  keyword.value = kw
  doSearch()
}
loadSearchHistory()
const loading = ref(false)
const error = ref<string | null>(null)
const hasSearched = ref(false)
const subscriptions = ref<any[]>([])

// 搜索源开关：勾选哪个就搜哪个
const sourceTmdb = ref(true)
const sourceBgm = ref(true)

/** 当前勾选的数据源（用于传给后端） */
const selectedSources = computed<string[]>(() => {
  const s: string[] = []
  if (sourceTmdb.value) s.push('tmdb')
  if (sourceBgm.value) s.push('bangumi')
  return s
})

/** 搜索目标描述（用于占位符 / 加载文案） */
const searchTargetLabel = computed(() => {
  if (sourceTmdb.value && sourceBgm.value) return 'TMDB 和 Bangumi'
  if (sourceTmdb.value) return 'TMDB'
  if (sourceBgm.value) return 'Bangumi'
  return '（请先选择搜索源）'
})

const results = ref<{
  bangumi: any[]
  tmdb_movie: any[]
  tmdb_tv: any[]
}>({
  bangumi: [],
  tmdb_movie: [],
  tmdb_tv: [],
})

async function fetchSubscriptions() {
  try {
    subscriptions.value = (await subscriptionApi.getSubscriptions()) || []
  } catch { /* */ }
}

function isSubscribed(item: any, source: 'tmdb' | 'bangumi' = 'tmdb') {
  if (source === 'bangumi') {
    return subscriptions.value.some((s: any) => s.bangumi_id && String(s.bangumi_id) === String(item.id))
  }
  return subscriptions.value.some((s: any) => String(s.tmdb_id) === String(item.id))
}

async function doSearch(retryCount = 0) {
  if (!keyword.value.trim()) return
  if (loading.value) return
  if (!sourceTmdb.value && !sourceBgm.value) {
    showError('请至少勾选一个搜索源（TMDB / Bangumi）')
    return
  }

  loading.value = true
  error.value = null
  hasSearched.value = true
  results.value = { bangumi: [], tmdb_movie: [], tmdb_tv: [] }
  const MAX_RETRIES = 3

  // 记忆搜索关键词（历史列表）
  pushSearchHistory(keyword.value)

  try {
    await fetchSubscriptions()
    const data = await exploreApi.search(keyword.value, selectedSources.value)
    results.value = {
      bangumi: data?.bangumi || [],
      tmdb_movie: data?.tmdb_movie || [],
      tmdb_tv: data?.tmdb_tv || [],
    }
  } catch (err: any) {
    const errMsg = String(err?.message || err)
    // 网络错误时自动重试
    if (retryCount < MAX_RETRIES - 1 &&
        (errMsg.includes('fetch') || errMsg.includes('network') || errMsg.includes('timeout'))) {
      console.log(`[Search] 请求失败，${retryCount + 1}/${MAX_RETRIES} 秒后重试...`)
      await new Promise(r => setTimeout(r, 1000 * (retryCount + 1)))
      return doSearch(retryCount + 1)
    }
    error.value = err?.message || '搜索失败，请检查网络连接'
    console.error('[Search] 搜索失败:', err)
  } finally {
    loading.value = false
  }
}

function openTmdb(item: any, type: string) {
  navStore.openTmdbDetail(item.id, type)
}

function openBangumi(item: any) {
  navStore.openBangumiDetail(item.id)
}

function getTmdbPoster(item: any): string {
  if (!item.poster_path) return ''
  return getImg(item.poster_path)
}

function getBgmPoster(item: any): string {
  if (!item.image && !item.poster_path) return ''
  return getImg(item.image || item.poster_path)
}

onMounted(() => {
  // 恢复上次搜索关键词（仅填入，不自动搜索）
  const lastKeyword = localStorage.getItem('apm_explore_last_keyword')
  if (lastKeyword) {
    keyword.value = lastKeyword
  } else if (navStore.searchKeyword) {
    keyword.value = navStore.searchKeyword
  }
})
</script>

<template>
  <div class="search-tab pa-4">
    <!-- 搜索源开关 -->
    <div class="d-flex justify-center ga-6 mb-2">
      <v-switch
        v-model="sourceTmdb"
        label="TMDB"
        color="primary"
        density="compact"
        hide-details
        inset
      />
      <v-switch
        v-model="sourceBgm"
        label="Bangumi (BGM)"
        color="primary"
        density="compact"
        hide-details
        inset
      />
    </div>

    <!-- 搜索栏 -->
    <div class="d-flex ga-2 mb-6 justify-center">
      <v-text-field
        v-model="keyword"
        :placeholder="`输入名称搜索 ${searchTargetLabel}...`"
        prepend-inner-icon="mdi-magnify"
        variant="outlined"
        density="comfortable"
        hide-details
        clearable
        style="max-width: 600px"
        class="flex-grow-1"
        @keydown.enter="doSearch()"
      >
        <template #append-inner>
          <v-btn variant="tonal" color="primary" size="small" :loading="loading" @click="doSearch()">
            搜索
          </v-btn>
        </template>
      </v-text-field>
    </div>

    <!-- 最近搜索 -->
    <div v-if="searchHistory.length" class="d-flex align-center ga-2 flex-wrap justify-center mb-6">
      <span class="text-caption text-medium-emphasis">最近搜索：</span>
      <v-chip
        v-for="kw in searchHistory"
        :key="kw"
        size="small"
        variant="tonal"
        label
        class="cursor-pointer"
        @click="searchFromHistory(kw)"
      >{{ kw }}</v-chip>
      <v-btn size="x-small" variant="text" @click="clearSearchHistory">清空</v-btn>
    </div>

    <!-- 加载中 -->
    <div v-if="loading" class="text-center pa-12">
      <v-progress-circular indeterminate size="48" color="primary" />
      <div class="text-body-2 text-medium-emphasis mt-4">正在搜索 {{ searchTargetLabel }}...</div>
    </div>

    <!-- 错误状态 -->
    <EmptyState
      v-else-if="error"
      pad="large"
      icon="mdi-alert-circle-outline"
      icon-color="error"
      title="搜索失败"
      :description="error"
    >
      <template #actions>
        <v-btn color="primary" prepend-icon="mdi-refresh" @click="doSearch()">重新搜索</v-btn>
      </template>
    </EmptyState>

    <!-- 搜索结果 -->
    <div v-else-if="hasSearched">
      <!-- 无结果 -->
      <EmptyState v-if="!results.bangumi.length && !results.tmdb_movie.length && !results.tmdb_tv.length" icon="mdi-magnify-close" title="未找到相关结果" description="换个关键词试试？" pad="large" />

      <!-- Bangumi 结果 -->
      <div v-if="results.bangumi.length > 0" class="mb-8">
        <div class="d-flex align-center mb-3">
          <v-icon start size="small" color="info">mdi-star-outline</v-icon>
          <span class="text-subtitle-1 font-weight-bold">Bangumi (番剧)</span>
          <span class="text-caption text-medium-emphasis ml-2">({{ results.bangumi.length }})</span>
        </div>
        <div class="media-card-grid">
          <v-card v-for="item in results.bangumi" :key="'bgm-' + item.id" class="glass-card media-card cursor-pointer" @pointerenter="navStore.prefetchDetail('bangumi')" @click="openBangumi(item)">
              <div class="media-card__poster">
                <PosterImage v-if="getBgmPoster(item)" :src="getBgmPoster(item)" cover />
                <span v-if="item.platform" class="media-card__type media-card__type--bgm">{{ item.platform }}</span>
                <span v-if="item.vote_average || item.rating" class="media-card__rating">⭐ {{ Number(item.vote_average || item.rating).toFixed(1) }}</span>
                <!-- 播出时间徽章 -->
                <span v-if="item.broadcast_time === 'END'" class="media-card__broadcast media-card__broadcast--end">END</span>
                <span v-else-if="item.broadcast_time" class="media-card__broadcast">
                  <v-icon size="10" style="color: inherit">mdi-clock-outline</v-icon>
                  {{ item.broadcast_time }}
                </span>
                <div v-if="isSubscribed(item, 'bangumi')" class="media-card__sub-badge">
                  <v-icon size="14" color="white">mdi-check-circle</v-icon>
                </div>
              </div>
              <div class="media-card__info">
                <div class="media-card__title">{{ item.title || item.name }}</div>
                <div class="media-card__year">{{ (item.air_date || '').slice(0, 4) }}</div>
              </div>
            </v-card>
        </div>
      </div>

      <!-- TMDB 电影结果 -->
      <div v-if="results.tmdb_movie.length > 0" class="mb-8">
        <div class="d-flex align-center mb-3">
          <v-icon start size="small" color="primary">mdi-movie-open-outline</v-icon>
          <span class="text-subtitle-1 font-weight-bold">TMDB (电影)</span>
          <span class="text-caption text-medium-emphasis ml-2">({{ results.tmdb_movie.length }})</span>
        </div>
        <div class="media-card-grid">
          <v-card v-for="item in results.tmdb_movie" :key="'mv-' + item.id" class="glass-card media-card cursor-pointer" @pointerenter="navStore.prefetchDetail('tmdb')" @click="openTmdb(item, 'movie')">
            <div class="media-card__poster">
              <PosterImage v-if="getTmdbPoster(item)" :src="getTmdbPoster(item)" cover />
              <span class="media-card__type media-card__type--tmdb-movie">电影</span>
              <span v-if="item.vote_average" class="media-card__rating">⭐ {{ item.vote_average?.toFixed(1) }}</span>
              <div v-if="isSubscribed(item, 'tmdb')" class="media-card__sub-badge">
                <v-icon size="14" color="white">mdi-check-circle</v-icon>
              </div>
            </div>
            <div class="media-card__info">
              <div class="media-card__title">{{ item.title || item.name }}</div>
              <div class="media-card__year">{{ (item.release_date || '').slice(0, 4) }}</div>
            </div>
          </v-card>
        </div>
      </div>

      <!-- TMDB 剧集结果 -->
      <div v-if="results.tmdb_tv.length > 0" class="mb-8">
        <div class="d-flex align-center mb-3">
          <v-icon start size="small" color="info">mdi-television-classic</v-icon>
          <span class="text-subtitle-1 font-weight-bold">TMDB (剧集)</span>
          <span class="text-caption text-medium-emphasis ml-2">({{ results.tmdb_tv.length }})</span>
        </div>
        <div class="media-card-grid">
          <v-card v-for="item in results.tmdb_tv" :key="'tv-' + item.id" class="glass-card media-card cursor-pointer" @pointerenter="navStore.prefetchDetail('tmdb')" @click="openTmdb(item, 'tv')">
            <div class="media-card__poster">
              <PosterImage v-if="getTmdbPoster(item)" :src="getTmdbPoster(item)" cover />
              <span class="media-card__type media-card__type--tmdb-tv">剧集</span>
              <span v-if="item.vote_average" class="media-card__rating">⭐ {{ item.vote_average?.toFixed(1) }}</span>
              <div v-if="isSubscribed(item, 'tmdb')" class="media-card__sub-badge">
                <v-icon size="14" color="white">mdi-check-circle</v-icon>
              </div>
            </div>
            <div class="media-card__info">
              <div class="media-card__title">{{ item.title || item.name }}</div>
              <div class="media-card__year">{{ (item.first_air_date || item.release_date || '').slice(0, 4) }}</div>
            </div>
          </v-card>
        </div>
      </div>
    </div>

    <!-- 初始空状态 -->
    <EmptyState v-else icon="mdi-magnify" title="输入关键词搜索" :description="`搜索 ${searchTargetLabel} 的番剧、电影数据`" pad="large" />
  </div>
</template>



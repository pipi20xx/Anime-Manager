<script setup lang="ts">
/** TMDB 搜索弹框（通用资源处理独立实现）：用默认名称搜索，卡片列表选择后回填 TMDB ID。 */
import { ref, watch } from 'vue'
import { tmdbApi } from '@/api'
import { getImg } from '@/composables'
import { DialogTitle, EmptyState } from '@/components/common'

defineOptions({ name: 'ResourceTmdbSearchDialog' })

interface TmdbResult {
  id?: number | string
  title?: string
  name?: string
  original_title?: string
  original_name?: string
  media_type?: string
  type?: string
  year?: string
  release_date?: string
  poster_path?: string
  overview?: string
  vote_average?: number
}

const open = defineModel<boolean>({ default: false })
const props = withDefaults(
  defineProps<{ defaultQuery?: string; defaultType?: string }>(),
  { defaultQuery: '', defaultType: 'tv' },
)

const emit = defineEmits<{
  (e: 'select', payload: { tmdb_id: string; media_type: string; title: string }): void
}>()

const query = ref('')
const type = ref('tv')
const loading = ref(false)
const error = ref('')
const searched = ref(false)
const results = ref<TmdbResult[]>([])

const typeItems = [
  { title: '剧集', value: 'tv' },
  { title: '电影', value: 'movie' },
  { title: '全部', value: 'multi' },
]

async function runSearch() {
  if (!query.value.trim()) return
  loading.value = true
  error.value = ''
  try {
    const data = await tmdbApi.search({ query: query.value.trim(), type: type.value })
    results.value = data?.results || []
    searched.value = true
  } catch (e: any) {
    error.value = e?.message || '搜索失败'
  } finally {
    loading.value = false
  }
}

function pick(item: TmdbResult) {
  if (item.id === undefined || item.id === null) return
  emit('select', {
    tmdb_id: String(item.id),
    media_type: item.media_type || item.type || 'tv',
    title: item.title || item.name || '',
  })
  open.value = false
}

function titleOf(item: TmdbResult) {
  return item.title || item.name || '(无标题)'
}
function yearOf(item: TmdbResult) {
  return item.year || (item.release_date || '').slice(0, 4)
}
function kindLabel(item: TmdbResult) {
  return (item.media_type || item.type) === 'movie' ? '电影' : '剧集'
}

watch(open, (value) => {
  if (!value) return
  type.value = props.defaultType === 'movie' ? 'movie' : 'tv'
  query.value = props.defaultQuery || ''
  results.value = []
  searched.value = false
  error.value = ''
  if (query.value.trim()) void runSearch()
})
</script>

<template>
  <v-dialog v-model="open" max-width="720" scrollable>
    <v-card class="glass-card">
      <DialogTitle icon="mdi-magnify" icon-color="primary" title="搜索 TMDB" @close="open = false" />
      <v-divider />
      <v-card-text class="pa-4">
        <div class="d-flex align-center ga-2 mb-3 flex-wrap">
          <v-text-field
            v-model="query"
            density="compact"
            variant="outlined"
            hide-details
            placeholder="输入名称搜索"
            class="flex-grow-1"
            style="min-width: 200px"
            @keyup.enter="runSearch"
          />
          <v-select
            v-model="type"
            :items="typeItems"
            density="compact"
            variant="outlined"
            hide-details
            style="max-width: 130px"
          />
          <v-btn color="primary" :loading="loading" prepend-icon="mdi-magnify" @click="runSearch">搜索</v-btn>
        </div>

        <div v-if="error" class="text-caption text-error mb-2">{{ error }}</div>

        <EmptyState
          v-if="!loading && searched && !results.length"
          icon="mdi-movie-search-outline"
          title="没有找到结果"
          description="换个关键词或类型再试试"
        />

        <div v-else class="d-flex flex-column ga-2">
          <v-card
            v-for="item in results"
            :key="String(item.id) + ':' + (item.media_type || item.type)"
            class="glass-card tmdb-result"
            flat
            @click="pick(item)"
          >
            <v-card-text class="d-flex ga-3">
              <div class="tmdb-result__poster">
                <v-img v-if="item.poster_path" :src="getImg(item.poster_path)" cover>
                  <template #placeholder><v-skeleton-loader type="image" /></template>
                </v-img>
                <div v-else class="tmdb-result__ph"><v-icon icon="mdi-image-off-outline" size="18" /></div>
              </div>
              <div class="flex-grow-1" style="min-width: 0">
                <div class="d-flex align-center ga-2 flex-wrap">
                  <span class="text-body-1 font-weight-medium">{{ titleOf(item) }}</span>
                  <v-chip size="x-small" variant="tonal" color="primary">{{ kindLabel(item) }}</v-chip>
                  <v-chip v-if="yearOf(item)" size="x-small" variant="tonal">{{ yearOf(item) }}</v-chip>
                  <v-chip v-if="item.vote_average" size="x-small" variant="tonal" color="info">
                    ⭐ {{ Number(item.vote_average).toFixed(1) }}
                  </v-chip>
                </div>
                <div v-if="item.original_title || item.original_name" class="text-caption">
                  {{ item.original_title || item.original_name }}
                </div>
                <div class="text-caption">TMDB ID: {{ item.id }}</div>
                <div v-if="item.overview" class="text-caption tmdb-result__overview">{{ item.overview }}</div>
              </div>
              <v-icon icon="mdi-chevron-right" size="20" class="flex-shrink-0" />
            </v-card-text>
          </v-card>
        </div>
      </v-card-text>
    </v-card>
  </v-dialog>
</template>

<style scoped>
.tmdb-result {
  border-radius: var(--glass-radius, 12px);
  cursor: pointer;
  transition: box-shadow 0.15s ease;
}
.tmdb-result:hover {
  box-shadow: var(--am-surface-hover-shadow);
}
.tmdb-result__poster {
  flex: 0 0 56px;
  width: 56px;
  height: 84px;
  border-radius: 8px;
  overflow: hidden;
  background: rgba(var(--v-theme-on-surface), 0.06);
}
.tmdb-result__poster .v-img {
  width: 100%;
  height: 100%;
}
.tmdb-result__ph {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
}
.tmdb-result__overview {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  line-height: 1.5;
}
</style>

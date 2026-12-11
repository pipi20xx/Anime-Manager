<script setup lang="ts">
/** BGM 搜索弹框：输入 Bangumi ID 查询条目，回填 bgm_id。 */
import { ref, watch } from 'vue'
import { bangumiApi } from '@/api'
import { getImg } from '@/composables'
import { DialogTitle, EmptyState } from '@/components/common'

defineOptions({ name: 'BgmSearchDialog' })

const open = defineModel<boolean>({ default: false })
const props = withDefaults(defineProps<{ defaultQuery?: string }>(), { defaultQuery: '' })

const emit = defineEmits<{
  (e: 'select', payload: { bgm_id: number; title: string; year: number | null; poster_path?: string | null }): void
}>()

const bgmId = ref('')
const loading = ref(false)
const error = ref('')
const searched = ref(false)
const result = ref<any | null>(null)

function yearOf(data: any): number | null {
  const text = String(data?.release_date || '').slice(0, 4)
  return /^\d{4}$/.test(text) ? Number(text) : null
}

async function runSearch() {
  const id = String(bgmId.value || '').trim()
  if (!id) return
  if (!/^\d+$/.test(id)) {
    error.value = 'BGM ID 必须是数字'
    return
  }
  loading.value = true
  error.value = ''
  result.value = null
  try {
    result.value = await bangumiApi.getSubject(id)
    searched.value = true
  } catch (e: any) {
    error.value = e?.message || '查询失败'
    searched.value = true
  } finally {
    loading.value = false
  }
}

function pick() {
  const data = result.value
  if (!data?.id) return
  emit('select', {
    bgm_id: Number(data.id),
    title: data.title || data.original_title || '',
    year: yearOf(data),
    poster_path: data.poster_path || null,
  })
  open.value = false
}

watch(open, (value) => {
  if (!value) return
  bgmId.value = props.defaultQuery || ''
  result.value = null
  searched.value = false
  error.value = ''
  if (bgmId.value.trim()) void runSearch()
})
</script>

<template>
  <v-dialog v-model="open" max-width="560" scrollable>
    <v-card class="glass-card">
      <DialogTitle icon="mdi-pound" icon-color="primary" title="输入 BGM ID" @close="open = false" />
      <v-divider />
      <v-card-text class="pa-4 d-flex flex-column ga-3">
        <div class="d-flex align-center ga-2">
          <v-text-field
            v-model="bgmId"
            density="compact"
            variant="outlined"
            hide-details
            placeholder="Bangumi 条目 ID（数字）"
            class="flex-grow-1"
            @keyup.enter="runSearch"
          />
          <v-btn color="primary" :loading="loading" prepend-icon="mdi-magnify" @click="runSearch">查询</v-btn>
        </div>

        <div v-if="error" class="text-caption text-error">{{ error }}</div>

        <EmptyState
          v-if="!loading && searched && !result"
          icon="mdi-movie-search-outline"
          title="没有找到条目"
          description="确认 BGM ID 是否正确"
        />

        <v-card
          v-if="result"
          class="glass-card bgm-result"
          flat
          @click="pick"
        >
          <v-card-text class="d-flex ga-3">
            <div class="bgm-result__poster">
              <v-img v-if="result.poster_path" :src="getImg(result.poster_path)" cover>
                <template #placeholder><v-skeleton-loader type="image" /></template>
              </v-img>
              <div v-else class="bgm-result__ph"><v-icon icon="mdi-image-off-outline" size="18" /></div>
            </div>
            <div class="flex-grow-1" style="min-width: 0">
              <div class="text-body-1 font-weight-medium">{{ result.title || result.original_title || '(无标题)' }}</div>
              <div v-if="result.original_title" class="text-caption">{{ result.original_title }}</div>
              <div class="text-caption">BGM ID: {{ result.id }}<span v-if="yearOf(result)"> · {{ yearOf(result) }}</span></div>
              <div v-if="result.overview" class="text-caption bgm-result__overview">{{ result.overview }}</div>
            </div>
            <v-icon icon="mdi-chevron-right" size="20" class="flex-shrink-0" />
          </v-card-text>
        </v-card>
      </v-card-text>
    </v-card>
  </v-dialog>
</template>

<style scoped>
.bgm-result {
  border-radius: var(--glass-radius, 12px);
  cursor: pointer;
}
.bgm-result__poster {
  flex: 0 0 56px;
  width: 56px;
  height: 84px;
  border-radius: 8px;
  overflow: hidden;
  background: rgba(var(--v-theme-on-surface), 0.06);
}
.bgm-result__poster .v-img {
  width: 100%;
  height: 100%;
}
.bgm-result__ph {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
}
.bgm-result__overview {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  line-height: 1.5;
}
</style>

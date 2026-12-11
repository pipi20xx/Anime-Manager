<script setup lang="ts">
/** 第 2 步设置卡片：下载客户端、保存路径、分类/标签、集数偏移、种子清单模式。 */
import { computed, ref } from 'vue'
import { SectionHeader } from '@/components/common'
import FolderBrowserModal from '@/views/organizer/FolderBrowserModal.vue'
import TmdbSearchDialog from './TmdbSearchDialog.vue'

defineOptions({ name: 'AniBtSettingsPanel' })

interface AniBtClientOption {
  id: string
  name: string
  type?: string
  default_save_path?: string
}

const props = withDefaults(defineProps<{
  clients: AniBtClientOption[]
  submitting?: boolean
}>(), {
  submitting: false,
})

const clientId = defineModel<string>('clientId', { default: '' })
const savePath = defineModel<string>('savePath', { default: '' })
const category = defineModel<string>('category', { default: '' })
const tags = defineModel<string>('tags', { default: '' })
const manifest = defineModel<boolean>('manifest', { default: true })
const episodeOffset = defineModel<number>('episodeOffset', { default: 0 })
const mediaType = defineModel<string>('mediaType', { default: 'tv' })
const season = defineModel<number>('season', { default: 1 })
const tmdbId = defineModel<string>('tmdbId', { default: '' })
const title = defineModel<string>('title', { default: '' })

const mediaTypeItems = [
  { title: '剧集', value: 'tv' },
  { title: '电影', value: 'movie' },
]

function onSeasonInput(value: string) {
  const num = Number(value)
  season.value = Number.isFinite(num) ? Math.trunc(num) : 0
}

function onMediaTypeChange(value: string) {
  mediaType.value = value
}

const showTmdbSearch = ref(false)
const showFolderBrowser = ref(false)

const selectedClientType = computed(() => {
  const c = props.clients.find((x) => x.id === clientId.value)
  return String(c?.type || 'qbittorrent').toLowerCase()
})
const browseVia = computed<'local' | 'cd2'>(() => (selectedClientType.value === 'cd2' ? 'cd2' : 'local'))

function onFolderSelected(path: string) {
  savePath.value = path
}

function onTmdbSelect(payload: { tmdb_id: string; media_type: string; title: string }) {
  tmdbId.value = payload.tmdb_id
  if (payload.media_type === 'tv' || payload.media_type === 'movie') mediaType.value = payload.media_type
}

const clientItems = computed(() =>
  props.clients.map((c) => ({ title: `${c.name}（${c.type || 'qbittorrent'}）`, value: c.id })),
)

function onClientChange(id: string) {
  clientId.value = id
  const client = props.clients.find((c) => c.id === id)
  // 切换下载客户端后，保存路径始终跟随该客户端的默认路径（无默认则清空）
  savePath.value = client?.default_save_path || ''
}

function onOffsetInput(value: string) {
  const num = Number(value)
  episodeOffset.value = Number.isFinite(num) ? Math.trunc(num) : 0
}
</script>

<template>
  <v-card class="glass-card anibt-settings" flat>
    <v-card-text class="d-flex flex-column ga-4">
      <SectionHeader icon="mdi-cog-outline" title="下载设置" />

      <v-select
        :model-value="clientId"
        :items="clientItems"
        label="下载客户端"
        variant="outlined"
        density="compact"
        hide-details
        :menu-props="{ maxHeight: 320 }"
        @update:model-value="onClientChange"
      >
        <template #no-data>
          <span class="text-caption">未配置下载客户端</span>
        </template>
      </v-select>

      <v-text-field
        v-model="savePath"
        label="保存路径（留空用下载客户端默认）"
        variant="outlined"
        density="compact"
        hide-details
        append-inner-icon="mdi-folder-open-outline"
        @click:append-inner="showFolderBrowser = true"
      />

      <div class="d-flex ga-2">
        <v-text-field v-model="category" label="分类" variant="outlined" density="compact" hide-details />
        <v-text-field v-model="tags" label="标签" variant="outlined" density="compact" hide-details />
      </div>

      <v-text-field
        v-model="title"
        label="名称（入库标题，可修改）"
        variant="outlined"
        density="compact"
        hide-details
      />

      <v-divider />

      <div class="text-caption font-weight-medium">识别锁定（可选）</div>

      <div class="d-flex ga-2">
        <v-select
          :model-value="mediaType"
          :items="mediaTypeItems"
          label="类型"
          variant="outlined"
          density="compact"
          hide-details
          @update:model-value="onMediaTypeChange"
        />
        <v-text-field
          :model-value="String(season)"
          type="number"
          label="季度"
          variant="outlined"
          density="compact"
          hide-details
          @update:model-value="onSeasonInput"
        />
      </div>

      <v-text-field
        v-model="tmdbId"
        label="TMDB ID（留空则沿用站点 BGM 身份）"
        variant="outlined"
        density="compact"
        hide-details
      >
        <template #append-inner>
          <v-btn icon size="x-small" variant="text" title="搜索 TMDB" @click.stop="showTmdbSearch = true">
            <v-icon>mdi-magnify</v-icon>
          </v-btn>
        </template>
      </v-text-field>

      <TmdbSearchDialog
        v-model="showTmdbSearch"
        :default-query="title"
        :default-type="mediaType"
        @select="onTmdbSelect"
      />

      <v-text-field
        :model-value="String(episodeOffset)"
        type="number"
        label="集数偏移（可选，默认 0）"
        variant="outlined"
        density="compact"
        hide-details
        @update:model-value="onOffsetInput"
      />
      <div class="text-caption text-medium-emphasis">
        集号会按本季起点自动归一（Bangumi sort − ep）；此处仅作额外微调，一般留 0。
      </div>

      <v-switch v-model="manifest" color="primary" density="compact" hide-details>
        <template #label>
          <div>
            <span class="font-weight-medium">种子清单模式</span>
            <span class="text-caption ml-1">写入种子清单，整理时复用识别事实（推荐）</span>
          </div>
        </template>
      </v-switch>

      <div v-if="!clients.length" class="text-caption text-warning">
        未检测到下载客户端，请先在「系统设置 → 下载客户端」配置后再试。
      </div>
    </v-card-text>
  </v-card>

  <FolderBrowserModal
    v-model="showFolderBrowser"
    :via="browseVia"
    title="选择保存目录"
    :initial-path="savePath"
    @select="onFolderSelected"
  />
</template>

<style scoped>
.anibt-settings {
  border-radius: var(--glass-radius, 12px);
}
</style>

<script setup lang="ts">
/**
 * 通用资源处理 — 批量共享作品身份卡。
 *
 * 多选按「同一部作品」处理，身份以第一个识别结果为准，可在此统一修改。
 * 名称/类型/季/TMDB/BGM 对整批生效；每条资源只保留自己的集号。
 */
import { ref } from 'vue'
import type { BatchIdentity } from '@/composables'
import { SectionHeader } from '@/components/common'
import TmdbSearchDialog from './TmdbSearchDialog.vue'
import BgmSearchDialog from './BgmSearchDialog.vue'

defineOptions({ name: 'ResourceIdentityPanel' })

const props = defineProps<{ identity: BatchIdentity }>()

const showTmdb = ref(false)
const showBgm = ref(false)

const mediaTypeItems = [
  { title: '剧集', value: 'tv' },
  { title: '电影', value: 'movie' },
]

function onMediaType(value: string) {
  props.identity.media_type = value
}
function onSeason(value: string) {
  const num = Number(value)
  props.identity.season = Number.isFinite(num) ? Math.trunc(num) : 1
}

function onTmdbSelect(payload: { tmdb_id: string; media_type: string; title: string }) {
  props.identity.tmdb_id = payload.tmdb_id
  props.identity.bgm_id = ''
  if (payload.media_type === 'tv' || payload.media_type === 'movie') props.identity.media_type = payload.media_type
  if (payload.title) props.identity.title = payload.title
}

function onBgmSelect(payload: { bgm_id: number; title: string; year: number | null }) {
  props.identity.bgm_id = String(payload.bgm_id)
  props.identity.tmdb_id = ''
  props.identity.media_type = 'tv'
  if (payload.title) props.identity.title = payload.title
}
</script>

<template>
  <v-card class="glass-card resource-identity" flat>
    <v-card-text class="d-flex flex-column ga-3">
      <SectionHeader icon="mdi-account-edit-outline" title="作品身份（整批统一，以第一个识别为准）" />

      <v-row dense>
        <v-col cols="12" sm="8">
          <v-text-field
            :model-value="identity.title"
            label="名称"
            variant="outlined"
            density="compact"
            hide-details
            @update:model-value="(v) => (identity.title = v)"
          />
        </v-col>
        <v-col cols="6" sm="4">
          <v-select
            :model-value="identity.media_type || 'tv'"
            :items="mediaTypeItems"
            label="类型"
            variant="outlined"
            density="compact"
            hide-details
            @update:model-value="onMediaType"
          />
        </v-col>
        <v-col cols="6" sm="4">
          <v-text-field
            :model-value="String(identity.season ?? 1)"
            type="number"
            label="季度"
            variant="outlined"
            density="compact"
            hide-details
            @update:model-value="onSeason"
          />
        </v-col>
        <v-col cols="12" sm="4">
          <v-text-field
            :model-value="identity.tmdb_id"
            label="TMDB ID"
            variant="outlined"
            density="compact"
            hide-details
            @update:model-value="(v) => (identity.tmdb_id = v)"
          >
            <template #append-inner>
              <v-btn icon size="x-small" variant="text" title="搜索 TMDB" @click.stop="showTmdb = true">
                <v-icon>mdi-magnify</v-icon>
              </v-btn>
            </template>
          </v-text-field>
        </v-col>
        <v-col cols="12" sm="4">
          <v-text-field
            :model-value="identity.bgm_id"
            label="BGM ID"
            variant="outlined"
            density="compact"
            hide-details
            @update:model-value="(v) => (identity.bgm_id = v)"
          >
            <template #append-inner>
              <v-btn icon size="x-small" variant="text" title="查询 BGM" @click.stop="showBgm = true">
                <v-icon>mdi-magnify</v-icon>
              </v-btn>
            </template>
          </v-text-field>
        </v-col>
      </v-row>
      <div class="text-caption text-medium-emphasis">
        多选视为同一作品：身份统一用这里，TMDB / BGM 二者填一个即可（填一个会清掉另一个）。每条资源的集号在下方各自调整。
      </div>
    </v-card-text>
  </v-card>

  <TmdbSearchDialog
    v-model="showTmdb"
    :default-query="identity.title"
    :default-type="identity.media_type || 'tv'"
    @select="onTmdbSelect"
  />
  <BgmSearchDialog v-model="showBgm" :default-query="identity.bgm_id" @select="onBgmSelect" />
</template>

<style scoped>
.resource-identity {
  border-radius: var(--glass-radius, 12px);
}
</style>

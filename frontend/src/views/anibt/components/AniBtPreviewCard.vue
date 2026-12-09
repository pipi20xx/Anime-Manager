<script setup lang="ts">
/** 第 2 步预览卡片：展示识别事实；文件清单按需加载（不自动下载种子）。 */
import type { AniBtDownloadResult, AniBtManifest, AniBtSeed } from '@/api/anibt'
import { formatBytes, formatDate } from '../format'

defineOptions({ name: 'AniBtPreviewCard' })

withDefaults(defineProps<{
  seed: AniBtSeed
  manifest?: AniBtManifest
  loading?: boolean
  error?: string
  result?: AniBtDownloadResult
}>(), {
  loading: false,
  error: '',
})

defineEmits<{ (e: 'retry'): void }>()
</script>

<template>
  <v-card class="glass-card anibt-preview-card" flat>
    <v-card-text class="d-flex flex-column ga-2">
      <div class="d-flex align-start ga-2">
        <div class="flex-grow-1" style="min-width: 0">
          <div class="text-body-1 font-weight-medium" style="word-break: break-word">{{ seed.title }}</div>
          <div v-if="seed.group_name" class="text-caption">{{ seed.group_name }}</div>
        </div>
        <v-chip v-if="result" size="small" :color="result.ok ? 'success' : 'error'" variant="tonal">
          {{ result.ok ? '已提交' : '失败' }}
        </v-chip>
      </div>

      <div class="d-flex flex-wrap ga-1">
        <v-chip size="x-small" color="primary" variant="tonal">
          {{ seed.is_batch ? `合集 ${seed.episode || ''}` : `E${seed.episode ?? '?'}` }}
        </v-chip>
        <v-chip v-if="seed.resolution" size="x-small" variant="tonal" color="info">{{ seed.resolution }}</v-chip>
        <v-chip v-if="seed.subtitle" size="x-small" variant="tonal">{{ seed.subtitle }}</v-chip>
        <v-chip v-if="seed.source" size="x-small" variant="tonal">{{ seed.source }}</v-chip>
        <v-chip v-if="seed.year" size="x-small" variant="tonal">{{ seed.year }}</v-chip>
        <v-chip v-if="seed.pub_date" size="x-small" variant="tonal" prepend-icon="mdi-clock-outline">{{ formatDate(seed.pub_date) }}</v-chip>
      </div>

      <div v-if="result && !result.ok && result.message" class="text-caption text-error">{{ result.message }}</div>

      <div class="anibt-preview-card__files">
        <div v-if="loading" class="text-caption d-flex align-center ga-2">
          <v-progress-circular indeterminate size="16" color="primary" /> 正在获取种子文件…
        </div>
        <div v-else-if="error" class="d-flex align-center ga-2">
          <span class="text-caption text-error">{{ error }}</span>
          <v-btn size="x-small" variant="text" prepend-icon="mdi-refresh" @click="$emit('retry')">重试</v-btn>
        </div>
        <template v-else-if="manifest">
          <div class="text-caption">
            {{ manifest.root_name }} · {{ manifest.video_count }} 视频 / {{ manifest.subtitle_count }} 字幕 · {{ formatBytes(manifest.total_size) }}
          </div>
          <div class="text-caption" style="word-break: break-all">info_hash: {{ manifest.info_hash }}</div>
        </template>
        <div v-else class="d-flex align-center ga-2">
          <span class="text-caption">未加载文件清单</span>
          <v-btn size="x-small" variant="text" prepend-icon="mdi-file-tree-outline" @click="$emit('retry')">加载文件清单</v-btn>
        </div>
      </div>
    </v-card-text>
  </v-card>
</template>

<style scoped>
.anibt-preview-card {
  border-radius: var(--glass-radius, 12px);
}
.anibt-preview-card__files {
  border-top: 1px dashed rgba(var(--v-theme-on-surface), 0.12);
  padding-top: 8px;
}
</style>

<script setup lang="ts">
/**
 * 通用资源处理 — 第 2 步：单条资源预览（集号 + 文件清单）。
 *
 * 作品身份在「作品身份」卡里整批统一，这里每条只保留自己的集号与技术信息。
 * 集数偏移（全局）会实时叠加到显示的集号上。
 */
import { computed } from 'vue'
import type { ProcessItem } from '@/composables'
import { formatBytes } from './format'

defineOptions({ name: 'ResourcePreviewCard' })

const props = withDefaults(defineProps<{ item: ProcessItem; index: number; offset?: number }>(), {
  offset: 0,
})
const emit = defineEmits<{
  (e: 'expand'): void
  (e: 'retry'): void
}>()

const facts = computed<Record<string, any>>(() => props.item.facts || {})

function setEpisodeText(value: string) {
  // 直接交给后端 normalize_facts 重新解析范围（避免残留旧的 is_batch/end_episode）
  const next: Record<string, any> = { ...(props.item.facts || {}), episode: value }
  delete next.is_batch
  delete next.end_episode
  props.item.facts = next
}

/** 合集：显示范围 begin-end（而不是只显示 begin）。 */
const isBatch = computed(() => !!facts.value.is_batch)
const episodeDisplay = computed(() => {
  if (isBatch.value) {
    const begin = facts.value.episode
    const end = facts.value.end_episode
    if (begin != null || end != null) return `${begin ?? ''}-${end ?? ''}`
  }
  return facts.value.episode != null ? String(facts.value.episode) : ''
})

/** 集数偏移后的实际集号（合集/无数字集号不计算）；offset 为 0 时不显示。 */
const resultEpisode = computed<number | null>(() => {
  if (facts.value.is_batch) return null
  const raw = facts.value.episode
  if (raw === null || raw === undefined || String(raw).trim() === '') return null
  const num = Number(raw)
  if (!Number.isFinite(num)) return null
  const off = props.offset || 0
  return off === 0 ? null : num + off
})

// ---------- 文件清单集号/跳过（集号会叠加全局集数偏移） ----------
const hasManualOverride = computed(() =>
  Object.values(props.item.fileOverrides || {}).some((o) => o.manual || o.skip),
)

function effectiveEpisode(file: { rel_path: string; episode_guess?: number | null }): number | null {
  const override = props.item.fileOverrides?.[file.rel_path]
  if (override?.manual) return override.episode
  const guess = file.episode_guess
  if (guess === null || guess === undefined) return null
  return guess + (props.offset || 0)
}
function episodeOf(file: { rel_path: string; episode_guess?: number | null }): string {
  const value = effectiveEpisode(file)
  return value === null ? '' : String(value)
}
function isSkip(file: { rel_path: string }): boolean {
  return !!props.item.fileOverrides?.[file.rel_path]?.skip
}
function setFileEpisode(file: { rel_path: string; episode_guess?: number | null }, value: string) {
  const next = { ...(props.item.fileOverrides || {}) }
  const current = next[file.rel_path] || { episode: null, skip: false, manual: false }
  const num = value === '' ? null : Number(value)
  next[file.rel_path] = {
    ...current,
    episode: num !== null && Number.isFinite(num) ? Math.trunc(num) : null,
    manual: true,
  }
  props.item.fileOverrides = next
}
function setFileSkip(file: { rel_path: string }, value: boolean | null) {
  const next = { ...(props.item.fileOverrides || {}) }
  const current = next[file.rel_path] || { episode: null, skip: false, manual: false }
  next[file.rel_path] = { ...current, skip: !!value }
  props.item.fileOverrides = next
}

function kindLabel(kind: string): string {
  if (kind === 'subtitle') return '字幕'
  if (kind === 'font') return '字体'
  if (kind === 'video') return '视频'
  return '其他'
}
</script>

<template>
  <v-card class="glass-card resource-preview-card" flat>
    <v-card-text class="d-flex flex-column ga-2">
      <!-- 头部：标题 + 状态 -->
      <div class="d-flex align-start ga-2">
        <v-chip size="x-small" variant="tonal" color="primary" class="mt-1">#{{ index + 1 }}</v-chip>
        <div class="flex-grow-1" style="min-width: 0">
          <div class="text-body-2 font-weight-medium" style="word-break: break-word">
            {{ facts.title || item.title }}
          </div>
          <div class="d-flex flex-wrap ga-1 mt-1">
            <v-chip v-if="item.recognizing" size="x-small" color="info" variant="tonal">
              <v-progress-circular indeterminate size="12" width="2" class="mr-1" />识别中…
            </v-chip>
            <v-chip v-else-if="item.recognized" size="x-small" color="success" variant="tonal">已识别</v-chip>
            <v-chip v-else size="x-small" color="warning" variant="tonal">未识别 · 用整批身份</v-chip>
            <v-chip v-if="facts.resolution" size="x-small" variant="tonal" color="info">{{ facts.resolution }}</v-chip>
            <v-chip v-if="facts.team" size="x-small" variant="tonal">{{ facts.team }}</v-chip>
            <v-chip v-if="facts.subtitle" size="x-small" variant="tonal">{{ facts.subtitle }}</v-chip>
            <v-chip v-if="facts.source" size="x-small" variant="tonal">{{ facts.source }}</v-chip>
            <v-chip v-if="facts.year" size="x-small" variant="tonal">{{ facts.year }}</v-chip>
          </div>
        </div>
        <v-chip v-if="item.result" size="small" :color="item.result.ok ? 'success' : 'error'" variant="tonal">
          {{ item.result.ok ? '已提交' : '失败' }}
        </v-chip>
      </div>

      <div v-if="item.result && !item.result.ok && item.result.message" class="text-caption text-error">
        {{ item.result.message }}
      </div>

      <div class="d-flex align-center ga-3 flex-wrap">
        <v-chip
          v-if="isBatch"
          size="small"
          color="warning"
          variant="tonal"
          prepend-icon="mdi-layers-triple-outline"
        >
          合集
        </v-chip>
        <v-text-field
          :model-value="episodeDisplay"
          :label="isBatch ? '集（合集范围）' : '集'"
          variant="outlined"
          density="compact"
          hide-details
          placeholder="如 5 或 1-12"
          style="max-width: 200px"
          @update:model-value="setEpisodeText"
        />
        <v-chip v-if="resultEpisode !== null" size="small" color="primary" variant="tonal">
          E{{ facts.episode }} → E{{ resultEpisode }}
        </v-chip>
        <span class="text-caption text-medium-emphasis">集数偏移在右侧「下载设置」统一调整</span>
      </div>

      <!-- 文件清单 -->
      <div class="resource-preview-card__files">
        <div class="d-flex align-center ga-2">
          <v-btn
            size="small"
            variant="text"
            :prepend-icon="item.expanded ? 'mdi-chevron-up' : 'mdi-chevron-down'"
            :loading="item.loading"
            @click="emit('expand')"
          >
            {{ item.manifest ? (item.expanded ? '收起种子文件清单' : '展开种子文件清单') : '加载种子文件清单' }}
          </v-btn>
          <span v-if="item.manifest" class="text-caption">
            {{ item.manifest.root_name }} · {{ item.manifest.video_count }} 视频 / {{ item.manifest.subtitle_count }} 字幕
            · {{ formatBytes(item.manifest.total_size) }}
          </span>
        </div>

        <div v-if="item.loading" class="text-caption d-flex align-center ga-2 mt-2">
          <v-progress-circular indeterminate size="16" color="primary" /> 正在获取种子文件…
        </div>
        <div v-else-if="item.expandError" class="d-flex align-center ga-2 mt-2">
          <span class="text-caption text-error">{{ item.expandError }}</span>
          <v-btn size="x-small" variant="text" prepend-icon="mdi-refresh" @click="emit('retry')">重试</v-btn>
        </div>
        <template v-else-if="item.manifest && item.expanded">
          <div class="text-caption mt-1" style="word-break: break-all">info_hash: {{ item.manifest.info_hash }}</div>
          <div class="resource-file-editor">
            <div v-for="file in item.manifest.files" :key="file.rel_path" class="resource-file-row">
              <span class="text-truncate" :title="file.rel_path">{{ file.rel_path }}</span>
              <span class="resource-file-size">{{ formatBytes(file.size) }}</span>
              <template v-if="file.kind === 'video'">
                <v-text-field
                  :model-value="episodeOf(file)"
                  type="number"
                  density="compact"
                  variant="outlined"
                  hide-details
                  placeholder="集"
                  class="resource-file-ep"
                  @update:model-value="(v) => setFileEpisode(file, v)"
                />
                <v-checkbox
                  :model-value="isSkip(file)"
                  density="compact"
                  hide-details
                  label="跳过"
                  class="resource-file-skip"
                  @update:model-value="(v) => setFileSkip(file, v)"
                />
              </template>
              <v-chip v-else size="x-small" variant="tonal">{{ kindLabel(file.kind) }}</v-chip>
            </div>
          </div>
          <div v-if="hasManualOverride" class="text-caption text-medium-emphasis mt-1">
            已手动指定文件集号/跳过（手改优先，不再叠加集数偏移）
          </div>
        </template>
      </div>
    </v-card-text>
  </v-card>
</template>

<style scoped>
.resource-preview-card {
  border-radius: var(--glass-radius, 12px);
}
.resource-preview-card__files {
  border-top: 1px dashed rgba(var(--v-theme-on-surface), 0.12);
  padding-top: 8px;
}
.resource-file-editor {
  margin-top: 8px;
  max-height: 320px;
  overflow-y: auto;
}
.resource-file-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 2px 0;
}
.resource-file-row > span:first-child {
  flex: 1 1 auto;
  min-width: 0;
  font-size: 12px;
}
.resource-file-size {
  flex: 0 0 auto;
  width: 72px;
  text-align: right;
  font-size: 12px;
}
.resource-file-ep {
  flex: 0 0 84px;
  max-width: 84px;
}
.resource-file-skip {
  flex: 0 0 auto;
}
</style>

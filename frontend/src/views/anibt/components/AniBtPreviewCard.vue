<script setup lang="ts">
/** 第 2 步预览卡片：展示识别事实；文件清单按需加载（不自动下载种子）。 */
import { computed } from 'vue'
import type { AniBtDownloadResult, AniBtManifest, AniBtSeed } from '@/api/anibt'
import { computeAlignOffset, formatBytes, formatDate } from '../format'

defineOptions({ name: 'AniBtPreviewCard' })

interface FileOverrideState {
  episode: number | null
  skip: boolean
  /** 是否用户手动改过集号：true 时不再叠加集数偏移。 */
  manual: boolean
}

const props = withDefaults(defineProps<{
  seed: AniBtSeed
  manifest?: AniBtManifest
  loading?: boolean
  error?: string
  result?: AniBtDownloadResult
  offset?: number
  fileOverrides?: Record<string, FileOverrideState>
}>(), {
  loading: false,
  error: '',
  offset: 0,
})

const emit = defineEmits<{
  (e: 'retry'): void
  (e: 'update-overrides', value: Record<string, FileOverrideState>): void
}>()

function kindLabel(kind: string): string {
  if (kind === 'subtitle') return '字幕'
  if (kind === 'font') return '字体'
  if (kind === 'video') return '视频'
  return '其他'
}

const hasManualOverride = computed(() =>
  Object.values(props.fileOverrides || {}).some((o) => o.manual || o.skip),
)
const alignOffset = computed(() => computeAlignOffset(props.seed, props.manifest?.files, hasManualOverride.value))

/** 文件最终集号：手改过则用绝对值；否则 = 文件名猜出的集号 + 自动顺序对齐 + 集数偏移（实时）。 */
function effectiveEpisode(file: { rel_path: string; episode_guess?: number | null }): number | null {
  const override = props.fileOverrides?.[file.rel_path]
  if (override?.manual) return override.episode
  const guess = file.episode_guess
  if (guess === null || guess === undefined) return null
  return guess + alignOffset.value + (props.offset || 0)
}

function episodeOf(file: { rel_path: string; episode_guess?: number | null }): string {
  const value = effectiveEpisode(file)
  return value === null ? '' : String(value)
}

function isSkip(file: { rel_path: string }): boolean {
  return !!props.fileOverrides?.[file.rel_path]?.skip
}

function setEpisode(file: { rel_path: string; episode_guess?: number | null }, value: string) {
  const next = { ...(props.fileOverrides || {}) }
  const current = next[file.rel_path] || { episode: null, skip: false, manual: false }
  const num = value === '' ? null : Number(value)
  next[file.rel_path] = {
    ...current,
    episode: num !== null && Number.isFinite(num) ? Math.trunc(num) : null,
    manual: true,
  }
  emit('update-overrides', next)
}

function setSkip(file: { rel_path: string; episode_guess?: number | null }, value: boolean | null) {
  const next = { ...(props.fileOverrides || {}) }
  const current = next[file.rel_path] || { episode: null, skip: false, manual: false }
  next[file.rel_path] = { ...current, skip: !!value }
  emit('update-overrides', next)
}

/** 集数偏移后的实际集号（合集/无数字集号不计算）；offset 为 0 时不显示。 */
const resultEpisode = computed<number | null>(() => {
  if (props.seed.is_batch) return null
  const raw = props.seed.episode
  if (raw === null || raw === undefined || String(raw).trim() === '') return null
  const num = Number(raw)
  if (!Number.isFinite(num)) return null
  const off = props.offset || 0
  return off === 0 ? null : num + off
})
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
          <template v-if="resultEpisode !== null"> → E{{ resultEpisode }}</template>
          <span
            v-if="seed.episode_raw && String(seed.episode_raw) !== String(seed.episode)"
            class="anibt-ep-raw"
            :title="`站点原始集号 ${seed.episode_raw}（已按本季从 1 自动归一）`"
          >原号 {{ seed.episode_raw }}</span>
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

          <!-- 文件清单：视频可按文件改集号/跳过，其余只读列出 -->
          <div v-if="manifest.files.length" class="anibt-file-editor">
            <div class="text-caption font-weight-medium mb-1">
              种子文件清单（视频集号 = 文件名解析自动对齐到合集区间 + 集数偏移；手改后以手改为准，勾「跳过」整理时忽略）
            </div>
            <div v-for="file in manifest.files" :key="file.rel_path" class="anibt-file-row">
              <span class="text-truncate" :title="file.rel_path">{{ file.rel_path }}</span>
              <span class="anibt-file-size">{{ formatBytes(file.size) }}</span>
              <template v-if="file.kind === 'video'">
                <v-text-field
                  :model-value="episodeOf(file)"
                  type="number"
                  density="compact"
                  variant="outlined"
                  hide-details
                  placeholder="集"
                  class="anibt-file-ep"
                  @update:model-value="(v) => setEpisode(file, v)"
                />
                <v-checkbox
                  :model-value="isSkip(file)"
                  density="compact"
                  hide-details
                  label="跳过"
                  class="anibt-file-skip"
                  @update:model-value="(v) => setSkip(file, v)"
                />
              </template>
              <v-chip v-else size="x-small" variant="tonal" class="anibt-file-kind">{{ kindLabel(file.kind) }}</v-chip>
            </div>
          </div>
        </template>
        <div v-else class="d-flex align-center ga-2">
          <span class="text-caption">未加载种子文件清单</span>
          <v-btn size="x-small" variant="text" prepend-icon="mdi-file-tree-outline" @click="$emit('retry')">加载种子文件清单</v-btn>
        </div>
      </div>
    </v-card-text>
  </v-card>
</template>

<style scoped>
.anibt-preview-card {
  border-radius: var(--glass-radius, 12px);
}
.anibt-ep-raw {
  margin-left: 6px;
  font-size: 10px;
  opacity: 0.72;
}
.anibt-preview-card__files {
  border-top: 1px dashed rgba(var(--v-theme-on-surface), 0.12);
  padding-top: 8px;
}
.anibt-file-editor {
  margin-top: 8px;
  max-height: 320px;
  overflow-y: auto;
}
.anibt-file-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 2px 0;
}
.anibt-file-row > span {
  flex: 1 1 auto;
  min-width: 0;
  font-size: 12px;
}
.anibt-file-size {
  flex: 0 0 auto;
  font-size: 12px;
  width: 72px;
  text-align: right;
}
.anibt-file-ep {
  flex: 0 0 84px;
  max-width: 84px;
}
.anibt-file-skip {
  flex: 0 0 auto;
}
.anibt-file-kind {
  flex: 0 0 auto;
}
</style>

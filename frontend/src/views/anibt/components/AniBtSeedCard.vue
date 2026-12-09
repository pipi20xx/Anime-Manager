<script setup lang="ts">
/** 种子卡片（一行一个）：左侧多选，中部标题+事实徽章，右侧体积/时间与展开文件。 */
import type { AniBtManifest, AniBtSeed } from '@/api/anibt'
import { fileIcon, formatBytes, formatDate } from '../format'

defineOptions({ name: 'AniBtSeedCard' })

withDefaults(defineProps<{
  seed: AniBtSeed
  selected?: boolean
  expanded?: boolean
  expanding?: boolean
  expandError?: string
  manifest?: AniBtManifest
}>(), {
  selected: false,
  expanded: false,
  expanding: false,
  expandError: '',
})

defineEmits<{
  (e: 'toggle'): void
  (e: 'expand'): void
}>()

function noop() {
  /* 阻止卡片点击冒泡（选择/展开按钮独立处理自身事件） */
}
</script>

<template>
  <v-card
    class="glass-card anibt-seed-card"
    :class="{ 'anibt-seed-card--selected': selected }"
    flat
    @click="$emit('toggle')"
  >
    <v-card-text class="anibt-seed-body">
      <div class="anibt-seed-row">
        <v-checkbox
          :model-value="selected"
          density="compact"
          hide-details
          class="anibt-seed-check"
          @click.stop="noop"
          @update:model-value="$emit('toggle')"
        />

        <div class="anibt-seed-main">
          <div class="anibt-seed-card__title" :title="seed.title">{{ seed.title }}</div>
          <div class="anibt-seed-badges">
            <v-chip size="x-small" color="primary" variant="tonal">
              {{ seed.is_batch ? `合集 ${seed.episode || ''}` : `E${seed.episode ?? '?'}` }}
              <span
                v-if="seed.episode_raw && String(seed.episode_raw) !== String(seed.episode)"
                class="anibt-ep-raw"
                :title="`站点原始集号 ${seed.episode_raw}（已按本季从 1 自动归一）`"
              >原号 {{ seed.episode_raw }}</span>
            </v-chip>
            <v-chip v-if="seed.resolution" size="x-small" variant="tonal" color="info">{{ seed.resolution }}</v-chip>
            <v-chip v-if="seed.subtitle" size="x-small" variant="tonal">{{ seed.subtitle }}</v-chip>
            <v-chip v-if="seed.source" size="x-small" variant="tonal">{{ seed.source }}</v-chip>
            <v-chip v-if="seed.video_encode" size="x-small" variant="tonal">{{ seed.video_encode }}</v-chip>
            <v-chip v-if="seed.platform" size="x-small" variant="tonal">{{ seed.platform }}</v-chip>
            <v-chip v-if="seed.group_name" size="x-small" variant="text" prepend-icon="mdi-account">{{ seed.group_name }}</v-chip>
          </div>
        </div>

        <div class="anibt-seed-side">
          <div class="anibt-seed-meta">
            <span v-if="seed.size">{{ formatBytes(seed.size) }}</span>
            <span v-if="seed.pub_date">{{ formatDate(seed.pub_date) }}</span>
          </div>
          <v-btn
            size="x-small"
            variant="text"
            :loading="expanding"
            :prepend-icon="expanded ? 'mdi-chevron-up' : 'mdi-file-tree-outline'"
            @click.stop="$emit('expand')"
          >
            {{ expanded ? '收起文件' : '查看文件' }}
          </v-btn>
        </div>
      </div>

      <div v-if="expanded" class="anibt-seed-card__files" @click.stop="noop">
        <div v-if="expanding" class="text-caption d-flex align-center ga-2">
          <v-progress-circular indeterminate size="16" color="primary" />
          正在获取种子文件…
        </div>
        <div v-else-if="expandError" class="text-caption text-error">{{ expandError }}</div>
        <template v-else-if="manifest">
          <div class="text-caption mb-1">
            {{ manifest.root_name }} · {{ manifest.video_count }} 视频 / {{ manifest.subtitle_count }} 字幕 · {{ formatBytes(manifest.total_size) }}
          </div>
          <ul class="anibt-file-list">
            <li v-for="f in manifest.files.slice(0, 30)" :key="f.rel_path" class="anibt-file-list__row">
              <span class="text-truncate" :title="f.rel_path">
                <v-icon size="12" :icon="fileIcon(f.kind)" class="mr-1" />{{ f.rel_path }}
              </span>
              <span class="flex-shrink-0">{{ formatBytes(f.size) }}</span>
            </li>
          </ul>
          <div v-if="manifest.files.length > 30" class="text-caption">仅显示前 30 个文件…</div>
        </template>
      </div>
    </v-card-text>
  </v-card>
</template>

<style scoped>
.anibt-seed-card {
  border-radius: var(--glass-radius, 12px);
  cursor: pointer;
  transition: box-shadow 0.15s ease, border-color 0.15s ease;
  border: 1px solid transparent;
}
.anibt-seed-card:hover {
  box-shadow: var(--am-surface-hover-shadow);
}
.anibt-seed-card--selected {
  border-color: rgb(var(--v-theme-primary));
}
.anibt-seed-body {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.anibt-seed-row {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.anibt-seed-check {
  flex: 0 0 auto;
  margin-top: -4px;
}
.anibt-seed-main {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.anibt-seed-card__title {
  font-size: 14px;
  font-weight: 500;
  line-height: 1.4;
  word-break: break-word;
}
.anibt-seed-badges {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.anibt-ep-raw {
  margin-left: 6px;
  font-size: 10px;
  opacity: 0.72;
}
.anibt-seed-side {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
}
.anibt-seed-meta {
  display: flex;
  gap: 10px;
  font-size: 12px;
  white-space: nowrap;
}
.anibt-seed-card__files {
  border-top: 1px dashed rgba(var(--v-theme-on-surface), 0.12);
  padding-top: 8px;
}
.anibt-file-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-height: 220px;
  overflow-y: auto;
}
.anibt-file-list__row {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
}
@media (max-width: 599px) {
  .anibt-seed-row {
    flex-wrap: wrap;
  }
  .anibt-seed-side {
    align-items: flex-start;
    width: 100%;
    padding-left: 40px;
  }
  .anibt-seed-meta {
    flex-wrap: wrap;
  }
}
</style>

<script setup lang="ts">
/** 通用资源处理 — 全局下载设置卡（客户端/路径/分类/标签/种子清单开关）。 */
import { computed, ref } from 'vue'
import { SectionHeader } from '@/components/common'
import FolderBrowserModal from '@/views/organizer/FolderBrowserModal.vue'

defineOptions({ name: 'DownloadSettingsPanel' })

interface ClientOption {
  id: string
  name: string
  type?: string
  default_save_path?: string
}

const props = withDefaults(defineProps<{ clients: ClientOption[]; submitting?: boolean }>(), {
  submitting: false,
})

const clientId = defineModel<string>('clientId', { default: '' })
const savePath = defineModel<string>('savePath', { default: '' })
const category = defineModel<string>('category', { default: '' })
const tags = defineModel<string>('tags', { default: '' })
const manifest = defineModel<boolean>('manifest', { default: true })
const episodeOffset = defineModel<number>('episodeOffset', { default: 0 })

const showFolderBrowser = ref(false)

const clientItems = computed(() =>
  props.clients.map((c) => ({ title: `${c.name}（${c.type || 'qbittorrent'}）`, value: c.id })),
)

const selectedClientType = computed(() => {
  const c = props.clients.find((x) => x.id === clientId.value)
  return String(c?.type || 'qbittorrent').toLowerCase()
})
const browseVia = computed<'local' | 'cd2'>(() => (selectedClientType.value === 'cd2' ? 'cd2' : 'local'))

function onClientChange(id: string) {
  clientId.value = id
  const client = props.clients.find((c) => c.id === id)
  // 切换下载客户端后，保存路径跟随该客户端默认路径（无默认则清空）
  savePath.value = client?.default_save_path || ''
}

function onFolderSelected(path: string) {
  savePath.value = path
}

function onOffsetInput(value: string) {
  const num = Number(value)
  episodeOffset.value = Number.isFinite(num) ? Math.trunc(num) : 0
}
</script>

<template>
  <v-card class="glass-card resource-settings" flat>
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
        :model-value="String(episodeOffset)"
        type="number"
        label="集数偏移（整批统一，默认 0）"
        variant="outlined"
        density="compact"
        hide-details
        @update:model-value="onOffsetInput"
      />
      <div class="text-caption text-medium-emphasis">
        集号为各资源自身的原集号；此偏移会统一叠加到整批（合集/多文件按文件清单处理）。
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
.resource-settings {
  border-radius: var(--glass-radius, 12px);
}
</style>

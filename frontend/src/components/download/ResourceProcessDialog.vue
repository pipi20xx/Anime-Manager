<script setup lang="ts">
/**
 * ResourceProcessDialog — 通用资源处理弹框（大弹框，不新增路由）。
 *
 * 打开即处理：资源已在外部选定（搜索页勾选批量 / 单条进入），
 * 进入后自动逐条识别，用户只需确认身份/集号与下载设置后提交。
 *
 * 与 AniBT 完全独立：状态与逻辑在 useResourceProcess，UI 拆分到 resource/ 子组件。
 */
import { useResourceProcess } from '@/composables'
import { DialogTitle } from '@/components/common'
import ResourcePreviewCard from './resource/ResourcePreviewCard.vue'
import ResourceIdentityPanel from './resource/ResourceIdentityPanel.vue'
import DownloadSettingsPanel from './resource/DownloadSettingsPanel.vue'

defineOptions({ name: 'ResourceProcessDialog' })

const {
  show,
  preparing,
  submitting,
  items,
  clients,
  identity,
  settings,
  recognizedCount,
  open,
  close,
  loadManifest,
  toggleExpand,
  submit,
} = useResourceProcess()

async function confirmDownload() {
  const ok = await submit()
  // 全部提交成功则关闭弹框；有失败时保留，便于查看失败原因
  if (ok) close()
}

defineExpose({ open })
</script>

<template>
  <v-dialog v-model="show" max-width="1200" scrollable>
    <v-card class="glass-card resource-process-dialog">
      <DialogTitle icon="mdi-tune-variant" icon-color="primary" title="通用资源处理" @close="close">
        <template #append>
          <v-chip size="small" variant="tonal" color="primary" class="ml-2">
            共 {{ items.length }} 个资源 · 已识别 {{ recognizedCount }}
          </v-chip>
        </template>
      </DialogTitle>
      <v-divider />

      <v-progress-linear v-if="preparing" indeterminate color="primary" />

      <v-card-text class="pa-4">
        <ResourceIdentityPanel :identity="identity" class="mb-3" />
        <v-row>
          <v-col cols="12" md="8">
            <div class="text-subtitle-1 font-weight-bold mb-2">
              <v-icon start size="small">mdi-eye-outline</v-icon>
              资源预览（{{ items.length }}）
            </div>
            <div class="d-flex flex-column ga-3">
              <ResourcePreviewCard
                v-for="(item, index) in items"
                :key="item.key + ':' + index"
                :item="item"
                :index="index"
                :offset="settings.episodeOffset"
                @expand="toggleExpand(item)"
                @retry="loadManifest(item)"
              />
            </div>
          </v-col>
          <v-col cols="12" md="4">
            <div class="resource-settings-wrap">
              <DownloadSettingsPanel
                :clients="clients"
                :submitting="submitting"
                v-model:client-id="settings.clientId"
                v-model:save-path="settings.savePath"
                v-model:category="settings.category"
                v-model:tags="settings.tags"
                v-model:manifest="settings.manifest"
                v-model:episode-offset="settings.episodeOffset"
              />
            </div>
          </v-col>
        </v-row>
      </v-card-text>

      <v-divider />
      <v-card-actions class="pa-4">
        <span class="text-body-2">共 {{ items.length }} 个资源</span>
        <v-spacer />
        <v-btn variant="tonal" prepend-icon="mdi-close" :disabled="submitting" @click="close">取消</v-btn>
        <v-btn
          variant="tonal"
          color="primary"
          prepend-icon="mdi-download"
          :loading="submitting"
          :disabled="!settings.clientId || !items.length || preparing"
          @click="confirmDownload"
        >
          确认下载（{{ items.length }}）
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<style scoped>
.resource-process-dialog {
  border-radius: var(--glass-radius, 12px);
}
.resource-settings-wrap {
  position: sticky;
  top: 8px;
}
</style>

<script setup lang="ts">
/**
 * StrmTaskLogsModal — 链接同步任务日志（就地弹窗）
 *
 * 在「链接同步」卡片上点击「日志」后打开，直接查阅该 STRM 任务的联动记录：
 * - 优先按事件命中的 STRM 任务 id 精确筛选（新记录）
 * - 若没有带任务 id 的历史记录，回退按源目录对应的云路径前缀筛选
 * - 每条事件可展开查看全链路执行日志（webhook 接收任务 + 队列处理任务）与原始 payload
 */
import { ref, computed, watch } from 'vue'
import { webhookEventsApi } from '@/api'
import type { WebhookEvent } from '@/api/webhookEvents'
import { EmptyState, DialogTitle } from '@/components/common'

defineOptions({ name: 'StrmTaskLogsModal' })

const props = defineProps<{
  modelValue: boolean
  /** STRM 任务配置 id（用于按 strm_task_id 精确筛选联动记录） */
  taskId?: string
  /** 任务名称（展示用） */
  taskName?: string
  /** 源目录换算出的云路径前缀（历史记录按路径回退筛选用） */
  sourcePath?: string
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', val: boolean): void
}>()

const PAGE_SIZE = 20

const STATUS_META: Record<string, { label: string; color: string; icon: string }> = {
  success: { label: '成功', color: 'success', icon: 'mdi-check-circle-outline' },
  failed: { label: '失败', color: 'error', icon: 'mdi-alert-circle-outline' },
  unmatched: { label: '未命中', color: 'grey', icon: 'mdi-crosshairs-off' },
  processing: { label: '处理中', color: 'info', icon: 'mdi-progress-clock' },
  pending: { label: '待处理', color: 'warning', icon: 'mdi-clock-outline' },
}
function statusMeta(status: string) {
  return STATUS_META[status] || { label: status || '-', color: 'grey', icon: 'mdi-help-circle-outline' }
}

function actionLabel(action: string) {
  if (action === 'rename') return '移动/重命名'
  return '新增'
}
/** 与「联动记录」页一致：动作以图标呈现（新增文件 / 移动重命名 / 目录） */
function actionIcon(action: string, isDir: boolean) {
  if (isDir) return 'mdi-folder-move-outline'
  return action === 'rename' ? 'mdi-file-undo-outline' : 'mdi-file-plus-outline'
}

const list = ref<WebhookEvent[]>([])
const loading = ref(false)
const offset = ref(0)
const hasMore = ref(true)
const total = ref(0)
/** 结果是否来自「按路径」的历史回退 */
const fallbackPath = ref(false)

const dialogTitle = computed(() => (props.taskName ? `「${props.taskName}」联动日志` : '链接同步联动日志'))

watch(() => props.modelValue, (val) => {
  if (val) {
    list.value = []
    offset.value = 0
    hasMore.value = true
    total.value = 0
    fallbackPath.value = false
    showDetail.value = false
    detail.value = null
    fetchList(true)
  }
})

async function fetchList(isRefresh = true) {
  if (loading.value) return
  loading.value = true
  try {
    if (isRefresh) {
      list.value = []
      offset.value = 0
      hasMore.value = true
      fallbackPath.value = false
    }
    const taskId = props.taskId
    const pathKey = props.sourcePath

    if (taskId) {
      const data = await webhookEventsApi.list({ limit: PAGE_SIZE, offset: offset.value, strm_task_id: taskId })
      let items: WebhookEvent[] = data?.items || []
      if (isRefresh && items.length === 0 && pathKey) {
        // 兼容升级前的历史记录（没有 strm_task_ids）：回退按源目录云路径前缀筛选
        const data2 = await webhookEventsApi.list({ limit: 200, search: pathKey })
        items = data2?.items || []
        fallbackPath.value = true
        total.value = data2?.total ?? items.length
        hasMore.value = false
        list.value = items
      } else {
        total.value = data?.total ?? items.length
        list.value = isRefresh ? items : [...list.value, ...items]
        hasMore.value = items.length >= PAGE_SIZE
        offset.value += items.length
      }
    } else if (pathKey) {
      const data = await webhookEventsApi.list({ limit: PAGE_SIZE, offset: offset.value, search: pathKey })
      const items: WebhookEvent[] = data?.items || []
      fallbackPath.value = true
      total.value = data?.total ?? items.length
      list.value = isRefresh ? items : [...list.value, ...items]
      hasMore.value = items.length >= PAGE_SIZE
      offset.value += items.length
    }
  } catch (e) {
    // 静默：弹窗内加载失败不打断页面
  } finally {
    loading.value = false
  }
}

// --- 详情 ---
const showDetail = ref(false)
const detail = ref<WebhookEvent | null>(null)
const detailLogs = ref<Array<{
  task_id: string
  module: string
  name: string
  status: string
  started_at: string | null
  logs: Array<{ time: string; level: string; message: string }>
}>>([])
const detailLoading = ref(false)

const payloadText = computed(() => {
  try {
    return JSON.stringify(detail.value?.payload ?? {}, null, 2)
  } catch {
    return String(detail.value?.payload ?? '')
  }
})

async function openDetail(ev: WebhookEvent) {
  detail.value = ev
  showDetail.value = true
  detailLogs.value = []
  detailLoading.value = true
  try {
    const data = await webhookEventsApi.getLogs(ev.id)
    detailLogs.value = data?.tasks || []
  } catch {
    detailLogs.value = []
  } finally {
    detailLoading.value = false
  }
}

function fileBase(path: string): string {
  const parts = (path || '').split('/')
  return parts[parts.length - 1] || path
}

function formatTime(iso: string | null): string {
  if (!iso) return '-'
  return new Date(iso).toLocaleString('zh-CN', {
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
  })
}
</script>

<template>
  <v-dialog
    :model-value="modelValue"
    @update:model-value="emit('update:modelValue', $event)"
    max-width="860"
    scrollable
  >
    <v-card class="glass-card">
      <DialogTitle icon="mdi-webhook" icon-color="info" :title="dialogTitle" @close="emit('update:modelValue', false)">
        <template #append>
          <v-chip v-if="taskName" size="small" variant="tonal" color="info" class="ml-2">{{ taskName }}</v-chip>
        </template>
      </DialogTitle>
      <v-divider />

      <v-card-text class="pa-4">
        <div class="d-flex align-center mb-3 flex-wrap ga-2">
          <span class="text-caption text-medium-emphasis">该任务的联动记录（CD2 Webhook / 内部监控触发）</span>
          <v-spacer />
          <v-btn size="small" variant="text" color="info" prepend-icon="mdi-refresh" :loading="loading" @click="fetchList(true)">刷新</v-btn>
        </div>

        <v-alert v-if="fallbackPath" type="info" variant="tonal" density="compact" class="mb-3">
          未找到带任务 ID 的记录，以下为按源路径「{{ sourcePath }}」匹配到的历史联动记录。
          其中状态为「未命中」的，表示该文件虽在此任务目录下，但事件到达时没有命中任何任务（未被本任务处理）。
        </v-alert>

        <v-skeleton-loader v-if="loading && list.length === 0" type="list-item@4" />

        <div v-else-if="list.length > 0">
          <div v-for="ev in list" :key="ev.id" class="org-task-item">
            <div class="d-flex align-center ga-2">
              <div class="flex-grow-1" style="min-width: 0">
                <div class="d-flex align-center ga-2 mb-1">
                  <v-tooltip
                    location="top"
                    :text="ev.status === 'unmatched'
                      ? '未命中任何 STRM 任务：该文件在任务目录下，但事件到达时未被任何任务处理'
                      : statusMeta(ev.status).label"
                  >
                    <template #activator="{ props }">
                      <v-chip v-bind="props" size="x-small" :color="statusMeta(ev.status).color" variant="tonal" class="flex-shrink-0">
                        <v-icon start size="12">{{ statusMeta(ev.status).icon }}</v-icon>
                        {{ statusMeta(ev.status).label }}
                      </v-chip>
                    </template>
                  </v-tooltip>
                  <v-tooltip location="top" :text="actionLabel(ev.action)">
                    <template #activator="{ props }">
                      <v-icon v-bind="props" size="18" class="flex-shrink-0">{{ actionIcon(ev.action, ev.is_dir) }}</v-icon>
                    </template>
                  </v-tooltip>
                  <span class="text-subtitle-2 font-weight-medium text-truncate flex-grow-1" style="min-width: 0" :title="ev.file_path">
                    {{ fileBase(ev.file_path) }}<span v-if="ev.is_dir" class="text-caption text-medium-emphasis">（目录）</span>
                  </span>
                </div>
                <div class="d-flex ga-3 text-caption text-medium-emphasis flex-wrap">
                  <span><v-icon size="12" class="mr-1">mdi-clock-outline</v-icon>{{ formatTime(ev.first_seen_at) }}</span>
                  <span v-for="src in ev.sources" :key="src"><v-icon size="12" class="mr-1">mdi-source-branch</v-icon>{{ src }}</span>
                  <span v-if="ev.dup_count > 0"><v-icon size="12" class="mr-1">mdi-merge</v-icon>合并 {{ ev.dup_count }} 次</span>
                  <span v-if="ev.attempts > 1"><v-icon size="12" class="mr-1">mdi-replay</v-icon>执行 {{ ev.attempts }} 次</span>
                </div>
                <div
                  v-if="(ev.status === 'failed' || ev.status === 'unmatched') && ev.error_message"
                  class="text-caption mt-1"
                  :class="ev.status === 'failed' ? 'text-error' : 'text-medium-emphasis'"
                >
                  <v-icon size="12" class="mr-1">{{ ev.status === 'unmatched' ? 'mdi-crosshairs-off' : 'mdi-alert-circle-outline' }}</v-icon>{{ ev.error_message }}
                </div>
              </div>
              <v-btn size="small" variant="tonal" color="info" class="flex-shrink-0" prepend-icon="mdi-text-box-outline" @click.stop="openDetail(ev)">详情</v-btn>
            </div>
          </div>

          <div v-if="hasMore" class="text-center pa-3">
            <v-btn variant="tonal" :loading="loading" @click="fetchList(false)">加载更多</v-btn>
          </div>
        </div>

        <EmptyState
          v-else
          icon="mdi-webhook"
          title="暂无联动记录"
          :description="taskName
            ? `「${taskName}」暂未产生联动记录（该任务需通过 CD2 Webhook / 内部监控触发；手动执行请到任务中心查看）`
            : 'CD2 Webhook 或内部监控触发后，事件会记录在这里'"
        />
      </v-card-text>

      <v-divider />
      <v-card-actions class="pa-4">
        <v-spacer />
        <v-btn variant="tonal" prepend-icon="mdi-close" @click="emit('update:modelValue', false)">关闭</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>

  <!-- 联动事件详情（全链路执行日志 + payload） -->
  <v-dialog v-model="showDetail" max-width="820" scrollable>
    <v-card class="glass-card">
      <DialogTitle icon="mdi-webhook" icon-color="primary" title="联动事件详情" @close="showDetail = false">
        <template #append>
          <v-chip v-if="detail" size="small" :color="statusMeta(detail.status).color" variant="tonal" class="ml-2">
            {{ statusMeta(detail.status).label }}
          </v-chip>
        </template>
      </DialogTitle>
      <v-divider />
      <v-card-text class="pa-4">
        <template v-if="detail">
          <div class="text-caption text-medium-emphasis mb-1">路径</div>
          <div class="text-body-2 mb-3 word-break-all">{{ detail.file_path }}</div>

          <div class="d-flex ga-2 flex-wrap mb-3">
            <v-chip size="small" variant="tonal" color="info">{{ actionLabel(detail.action) }}</v-chip>
            <v-chip v-for="src in detail.sources" :key="src" size="small" variant="tonal">{{ src }}</v-chip>
            <v-chip v-if="detail.dup_count > 0" size="small" variant="tonal" color="warning">合并重复 {{ detail.dup_count }} 次</v-chip>
            <v-chip size="small" variant="tonal">执行 {{ detail.attempts }} 次</v-chip>
          </div>

          <div v-if="detail.error_message" class="mb-3">
            <div class="text-caption text-medium-emphasis mb-1">
              {{ detail.status === 'unmatched' ? '未命中原因' : '失败原因' }}
            </div>
            <v-alert :type="detail.status === 'unmatched' ? 'warning' : 'error'" variant="tonal" density="compact">{{ detail.error_message }}</v-alert>
          </div>

          <div class="mb-3">
            <div class="d-flex align-center mb-1">
              <span class="text-caption text-medium-emphasis">执行日志（全链路 {{ detailLogs.length }} 段）</span>
              <v-spacer />
              <v-btn icon="mdi-refresh" size="x-small" variant="text" :disabled="!detail" @click="detail && openDetail(detail)" />
            </div>
            <v-progress-circular v-if="detailLoading" indeterminate size="20" />
            <template v-else-if="detailLogs.length">
              <div v-for="t in detailLogs" :key="t.task_id" class="strm-task-log mb-2">
                <div class="d-flex align-center ga-2 strm-task-header">
                  <v-icon size="14" class="flex-shrink-0">mdi-text-box-outline</v-icon>
                  <span class="text-caption font-weight-medium text-truncate">{{ t.name || t.module }}</span>
                  <v-chip size="x-small" variant="tonal" class="flex-shrink-0">{{ t.module }}</v-chip>
                </div>
                <div class="strm-log-lines">
                  <div v-for="(log, i) in t.logs" :key="i" class="log-rows__line">
                    <span class="log-rows__time">{{ log.time }}</span>
                    <span :class="['log-rows__level', 'log-lv-' + (log.level || '').toLowerCase()]">{{ log.level }}</span>
                    <span class="log-rows__msg">{{ log.message }}</span>
                  </div>
                </div>
              </div>
            </template>
            <div v-else class="text-caption text-medium-emphasis">暂无关联任务日志</div>
          </div>

          <div class="text-caption text-medium-emphasis mb-1">原始 payload</div>
          <pre class="mono-box strm-payload-full">{{ payloadText }}</pre>

          <div class="d-flex ga-3 mt-3 text-caption text-medium-emphasis flex-wrap">
            <span>首次到达: {{ formatTime(detail.first_seen_at) }}</span>
            <span>最近到达: {{ formatTime(detail.last_event_at) }}</span>
          </div>
        </template>
      </v-card-text>
      <v-divider />
      <v-card-actions class="pa-3">
        <v-spacer />
        <v-btn variant="tonal" prepend-icon="mdi-close" @click="showDetail = false">关闭</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<style scoped>
.strm-task-log {
  border: 1px solid rgba(var(--v-theme-on-surface), 0.12);
  border-radius: 6px;
  overflow: hidden;
}
.strm-task-header {
  padding: 6px 10px;
  background: rgba(var(--v-theme-on-surface), 0.05);
}
.strm-log-lines {
  font-family: monospace;
  font-size: 12px;
  padding: 8px 10px;
}
.strm-payload-full {
  max-height: none;
  overflow: visible;
}
</style>

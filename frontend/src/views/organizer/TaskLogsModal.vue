<script setup lang="ts">
/**
 * TaskLogsModal — 整理任务日志弹窗
 *
 * 在「整理任务」卡片上点击「日志」后打开：
 * - 按任务名称筛选任务中心（module=整理）中的执行记录
 * - 列表展示每次执行的 状态 / 时间 / 耗时 / 统计
 * - 单条记录可继续打开 ExecutionLogModal 查看完整日志
 */
import { ref, computed, watch } from 'vue'
import { taskHistoryApi } from '@/api'
import { getStatusTag } from '@/utils/taskStatus'
import ExecutionLogModal from './ExecutionLogModal.vue'
import { EmptyState, DialogTitle } from '@/components/common'

defineOptions({ name: 'TaskLogsModal' })

const props = defineProps<{
  modelValue: boolean
  /** 整理任务配置 id（用于按任务 id 精确筛选任务中心里的执行记录） */
  taskId?: string
  /** 整理任务名称（无任务 id 的旧记录回退按名称筛选） */
  taskName?: string
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', val: boolean): void
}>()

const PAGE_SIZE = 50

const list = ref<any[]>([])
const loading = ref(false)
const offset = ref(0)
const hasMore = ref(true)
/** 结果是否来自「按任务名称」的旧记录回退 */
const fallbackName = ref(false)

const dialogTitle = computed(() => (props.taskName ? `「${props.taskName}」执行日志` : '整理任务执行日志'))

// 单条日志详情弹窗
const showLogModal = ref(false)
const logTaskId = ref('')

watch(() => props.modelValue, (val) => {
  if (val) {
    list.value = []
    offset.value = 0
    hasMore.value = true
    showLogModal.value = false
    logTaskId.value = ''
    fetchList(true)
  }
})

async function fetchList(isRefresh = false) {
  if (loading.value) return
  if (isRefresh) {
    offset.value = 0
    hasMore.value = true
    fallbackName.value = false
  }
  if (!hasMore.value && !isRefresh) return

  loading.value = true
  try {
    const taskId = props.taskId
    const taskName = props.taskName

    if (taskId) {
      // 优先按任务 id 精确筛选（新记录）
      const data = await taskHistoryApi.getTaskList({
        limit: PAGE_SIZE,
        offset: offset.value,
        module: '整理',
        biz_task_id: taskId,
      })
      let items = Array.isArray(data) ? data : (data?.items || data?.data || [])
      if (isRefresh && items.length === 0 && taskName) {
        // 兼容升级前的旧记录（没有 biz_task_id）：回退按任务名称筛选
        const data2 = await taskHistoryApi.getTaskList({ limit: PAGE_SIZE, offset: 0, module: '整理', search: taskName })
        items = Array.isArray(data2) ? data2 : (data2?.items || data2?.data || [])
        fallbackName.value = true
        hasMore.value = false
        list.value = items
      } else {
        list.value = isRefresh ? items : [...list.value, ...items]
        hasMore.value = items.length >= PAGE_SIZE
        offset.value += items.length
      }
    } else {
      const data = await taskHistoryApi.getTaskList({
        limit: PAGE_SIZE,
        offset: offset.value,
        module: '整理',
        search: taskName || undefined,
      })
      const items = Array.isArray(data) ? data : (data?.items || data?.data || [])
      fallbackName.value = !!taskName
      list.value = isRefresh ? items : [...list.value, ...items]
      hasMore.value = items.length >= PAGE_SIZE
      offset.value += items.length
    }
  } catch (e) {
    // 静默：弹窗内列表加载失败不打断页面
  } finally {
    loading.value = false
  }
}

function openLog(taskId: string) {
  logTaskId.value = taskId
  showLogModal.value = true
}

// --- 格式化 ---
function formatTime(iso: string | null): string {
  if (!iso) return '-'
  return new Date(iso).toLocaleString('zh-CN', {
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  })
}

function formatDuration(start: string | null, end: string | null): string {
  if (!start || !end) return '-'
  const sec = Math.floor((new Date(end).getTime() - new Date(start).getTime()) / 1000)
  if (sec < 0) return '-'
  if (sec < 60) return `${sec}秒`
  if (sec < 3600) return `${Math.floor(sec / 60)}分${sec % 60}秒`
  return `${Math.floor(sec / 3600)}时${Math.floor((sec % 3600) / 60)}分`
}

function statsText(task: any): string {
  const s = task?.stats || {}
  const parts: string[] = []
  if (s.mode) parts.push(s.mode)
  if (s.success) parts.push(`成功${s.success}`)
  if (s.skipped) parts.push(`跳过${s.skipped}`)
  if (s.errors) parts.push(`失败${s.errors}`)
  return parts.join(' | ')
}
</script>

<template>
  <v-dialog
    :model-value="modelValue"
    @update:model-value="emit('update:modelValue', $event)"
    max-width="820"
    scrollable
  >
    <v-card class="glass-card">
      <DialogTitle icon="mdi-text-box-multiple-outline" icon-color="info" :title="dialogTitle" @close="emit('update:modelValue', false)">
        <template #append>
          <v-chip v-if="taskName" size="small" variant="tonal" color="info" class="ml-2">{{ taskName }}</v-chip>
        </template>
      </DialogTitle>
      <v-divider />

      <v-card-text class="pa-4">
        <div class="d-flex align-center mb-3">
          <span class="text-caption text-medium-emphasis">该任务的执行记录（来自任务中心 · 整理）</span>
          <v-spacer />
          <v-btn size="small" variant="text" color="info" prepend-icon="mdi-refresh" :loading="loading" @click="fetchList(true)">刷新</v-btn>
        </div>

        <v-alert v-if="fallbackName" type="info" variant="tonal" density="compact" class="mb-3">
          未找到带任务 ID 的记录，以下为按任务名称「{{ taskName }}」匹配到的历史执行记录。
        </v-alert>

        <v-skeleton-loader v-if="loading && list.length === 0" type="list-item@4" />

        <div v-else-if="list.length > 0">
          <div v-for="item in list" :key="item.task_id" class="org-task-item">
            <div class="d-flex align-center ga-2">
              <div class="flex-grow-1" style="min-width: 0">
                <div class="d-flex align-center ga-2 mb-1">
                  <v-chip size="x-small" :color="getStatusTag(item.status).color" variant="tonal" class="flex-shrink-0">
                    {{ getStatusTag(item.status).label }}
                  </v-chip>
                  <span class="text-subtitle-2 font-weight-medium text-truncate flex-grow-1" style="min-width: 0">{{ item.name || item.task_id }}</span>
                </div>
                <div class="d-flex ga-3 text-caption text-medium-emphasis flex-wrap">
                  <span>
                    <v-icon size="12" class="mr-1">mdi-clock-outline</v-icon>{{ formatTime(item.started_at) }}
                  </span>
                  <span v-if="item.status === 'completed'">
                    <v-icon size="12" class="mr-1">mdi-timer-outline</v-icon>{{ formatDuration(item.started_at, item.finished_at) }}
                  </span>
                  <span v-if="statsText(item)">
                    <v-icon size="12" class="mr-1">mdi-chart-box-outline</v-icon>{{ statsText(item) }}
                  </span>
                  <span v-if="item.log_count">
                    <v-icon size="12" class="mr-1">mdi-format-list-numbered</v-icon>{{ item.log_count }} 条日志
                  </span>
                </div>
              </div>
              <v-btn
                size="small" variant="tonal" color="info" class="flex-shrink-0"
                prepend-icon="mdi-file-document-outline"
                @click.stop="openLog(item.task_id)"
              >日志</v-btn>
            </div>
          </div>

          <div v-if="hasMore" class="text-center pa-3">
            <v-btn variant="tonal" :loading="loading" @click="fetchList(false)">加载更多</v-btn>
          </div>
        </div>

        <EmptyState
          v-else
          icon="mdi-text-box-remove-outline"
          title="暂无执行记录"
          :description="taskName
            ? `「${taskName}」还没有执行记录，执行后会自动记录到任务中心`
            : '执行整理任务后记录会出现在这里'"
        />
      </v-card-text>

      <v-divider />
      <v-card-actions class="pa-4">
        <v-spacer />
        <v-btn variant="tonal" prepend-icon="mdi-close" @click="emit('update:modelValue', false)">关闭</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>

  <!-- 单条执行日志详情 -->
  <ExecutionLogModal v-model="showLogModal" :task-id="logTaskId" />
</template>

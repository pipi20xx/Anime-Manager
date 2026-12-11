<script setup lang="ts">
/**
 * TasksTab — 整理任务
 *
 * 卡片网格展示整理任务列表
 * 操作: 添加 / 编辑 / 复制 / 删除 / 执行 / 日志 / 切换监控
 */
import { ref, reactive } from 'vue'
import { organizerApi } from '@/api'
import { useNotification, useConfirm, useDragSort } from '@/composables'
import { getGlobalFlag } from '@/utils/globalConfig'
import TaskEditModal from './TaskEditModal.vue'
import ExecutionLogModal from './ExecutionLogModal.vue'
import TaskLogsModal from './TaskLogsModal.vue'
import { AsyncState } from '@/components/common'

defineOptions({ name: 'TasksTab' })

const { success, error: showError, info, warning } = useNotification()
const { confirm } = useConfirm()

const props = defineProps<{
  rules: any[]
  tasks: any[]
  loading: boolean
}>()

const emit = defineEmits<{
  'update:tasks': [tasks: any[]]
  save: []
}>()

// 拖拽排序（不可变模式：通过 getter 获取列表，回调返回新数组）
const { dragIndex, dragOverIndex, onDragStart, onDragOver, onDragEnd } = useDragSort(
  () => props.tasks,
  {
    onSort: (newList) => {
      emit('update:tasks', newList!)
      emit('save')
    },
  },
)

// --- 任务编辑弹窗 ---
const showTaskModal = ref(false)
const isNewTask = ref(false)
const editingTaskIndex = ref(-1)

const taskForm = reactive({
  id: '',
  name: '',
  rule_id: '',
  source_dir: '',
  target_dir: '',
  source_via: 'local',
  target_via: 'local',
  action_type: 'move',
  overwrite_mode: false,
  anime_priority: true,
  enable_title_segmentation: false,
  incremental_enabled: false,
  incremental_mode: 'realtime',
  monitor_interval: 10,
  scheduler_enabled: false,
  scheduler_interval: 3600,
  process_interval: 0,
  skip_rate_limit: false,
  skip_rate_limit_types: [] as string[],
  ignore_file_regex: [] as string[],
  ignore_dir_regex: [] as string[],
  trigger_strm: false,
  ignore_history: false,
  retry_failed: true,
  check_emby_exists: false,
  calculate_hash: false,
  clean_empty_dir: false,
  series_fingerprint: true,
  force_ai: false,
  cd2_rapid_mode: 'off',
  cd2_rapid_interval: 60,
  cd2_rapid_max_retries: 6,
  subset_subtitles: false,
  pure_move: false,
  use_recognized_manifest: false,
})

function resetTaskForm() {
  taskForm.id = ''
  taskForm.name = ''
  taskForm.rule_id = ''
  taskForm.source_dir = ''
  taskForm.target_dir = ''
  taskForm.source_via = 'local'
  taskForm.target_via = 'local'
  taskForm.action_type = 'move'
  taskForm.overwrite_mode = false
  taskForm.anime_priority = true
  taskForm.enable_title_segmentation = false
  taskForm.incremental_enabled = false
  taskForm.incremental_mode = 'realtime'
  taskForm.monitor_interval = 10
  taskForm.scheduler_enabled = false
  taskForm.scheduler_interval = 3600
  taskForm.process_interval = 0
  taskForm.skip_rate_limit = false
  taskForm.skip_rate_limit_types = []
  taskForm.ignore_file_regex = []
  taskForm.ignore_dir_regex = []
  taskForm.trigger_strm = false
  taskForm.ignore_history = false
  taskForm.retry_failed = true
  taskForm.check_emby_exists = false
  taskForm.calculate_hash = false
  taskForm.clean_empty_dir = false
  taskForm.series_fingerprint = true
  taskForm.force_ai = false
  taskForm.cd2_rapid_mode = 'off'
  taskForm.cd2_rapid_interval = 60
  taskForm.cd2_rapid_max_retries = 6
  taskForm.subset_subtitles = false
  taskForm.pure_move = false
  taskForm.use_recognized_manifest = false
}

async function openAddTask() {
  resetTaskForm()
  // 新任务默认取全局「强制 AI 识别」的值，之后可在任务里单独覆盖
  taskForm.force_ai = await getGlobalFlag('force_ai', false)
  taskForm.id = 'task_' + Date.now()
  isNewTask.value = true
  editingTaskIndex.value = -1
  showTaskModal.value = true
}

async function openEditTask(index: number) {
  resetTaskForm()
  isNewTask.value = false
  editingTaskIndex.value = index
  const rawData = JSON.parse(JSON.stringify(props.tasks[index]))

  // 处理旧版 monitor_mode 字段迁移
  if (rawData.monitor_mode) {
    if (rawData.monitor_mode === 'realtime') {
      rawData.incremental_enabled = true
      rawData.incremental_mode = 'realtime'
    } else if (rawData.monitor_mode === 'polling') {
      rawData.incremental_enabled = true
      rawData.incremental_mode = 'polling'
    } else if (rawData.monitor_mode === 'scheduled') {
      rawData.scheduler_enabled = true
    }
    delete rawData.monitor_mode
  }

  // 确保默认值
  if (rawData.incremental_enabled === undefined) rawData.incremental_enabled = false
  if (rawData.incremental_mode === undefined) rawData.incremental_mode = 'realtime'
  if (rawData.scheduler_enabled === undefined) rawData.scheduler_enabled = false
  if (rawData.scheduler_interval === undefined) rawData.scheduler_interval = 3600
  if (rawData.monitor_interval === undefined) rawData.monitor_interval = 10
  if (rawData.skip_rate_limit === undefined) rawData.skip_rate_limit = false
  if (rawData.skip_rate_limit_types === undefined) rawData.skip_rate_limit_types = []
  if (rawData.ignore_file_regex === undefined) rawData.ignore_file_regex = []
  if (rawData.ignore_dir_regex === undefined) rawData.ignore_dir_regex = []
  if (rawData.anime_priority === undefined) rawData.anime_priority = true
  if (rawData.enable_title_segmentation === undefined) rawData.enable_title_segmentation = false
  if (rawData.retry_failed === undefined) rawData.retry_failed = true
  if (rawData.series_fingerprint === undefined) rawData.series_fingerprint = true
  if (rawData.cd2_rapid_mode === undefined) rawData.cd2_rapid_mode = 'off'
  if (rawData.cd2_rapid_interval === undefined) rawData.cd2_rapid_interval = 60
  if (rawData.cd2_rapid_max_retries === undefined) rawData.cd2_rapid_max_retries = 6
  if (rawData.subset_subtitles === undefined) rawData.subset_subtitles = false
  if (rawData.pure_move === undefined) rawData.pure_move = false
  if (rawData.use_recognized_manifest === undefined) rawData.use_recognized_manifest = false

  Object.assign(taskForm, rawData)
  // 老任务没存过 force_ai：用全局设置作默认，避免一律覆盖成「关」
  if (rawData.force_ai === undefined) {
    taskForm.force_ai = await getGlobalFlag('force_ai', false)
  }
  showTaskModal.value = true
}

async function handleSaveTask() {
  if (!taskForm.name) {
    warning('请输入任务名称')
    return
  }
  const payload = { ...taskForm }
  const newTasks = [...props.tasks]

  if (isNewTask.value) {
    newTasks.push(payload)
  } else {
    newTasks[editingTaskIndex.value] = payload
  }
  emit('update:tasks', newTasks)
  showTaskModal.value = false
  emit('save')
}

// --- 任务快捷操作 ---
async function deleteTask(index: number) {
  const taskName = props.tasks[index]?.name || ''
  const ok = await confirm({ title: '确认删除任务', content: `确定要删除任务 "${taskName}" 吗？`, confirmColor: 'error' })
  if (!ok) return
  const newTasks = [...props.tasks]
  newTasks.splice(index, 1)
  emit('update:tasks', newTasks)
  emit('save')
}

async function duplicateTask(index: number) {
  const newTask = { ...props.tasks[index] }
  newTask.id = 'task_' + Date.now()
  newTask.name = newTask.name + ' (副本)'
  const newTasks = [...props.tasks]
  newTasks.splice(index + 1, 0, newTask)
  emit('update:tasks', newTasks)
  emit('save')
  success('任务已复制')
}

const actionTypeMap: Record<string, string> = {
  move: '移动',
  copy: '复制',
  symlink: '符号链接',
  hardlink: '硬链接',
  cd2_move: 'CD2移动',
  cd2_copy: 'CD2复制',
  hash_only: '仅哈希',
}

function actionTypeLabel(type: string) {
  return actionTypeMap[type] || type || '移动'
}

async function toggleTaskMonitor(task: any, type: 'incremental' | 'scheduler') {
  if (type === 'incremental') {
    task.incremental_enabled = !task.incremental_enabled
    if (task.incremental_enabled && !task.incremental_mode) task.incremental_mode = 'realtime'
    info(`${task.name} 实时监控已${task.incremental_enabled ? '开启' : '关闭'}`)
  } else {
    task.scheduler_enabled = !task.scheduler_enabled
    if (task.scheduler_enabled && !task.scheduler_interval) task.scheduler_interval = 3600
    info(`${task.name} 定时扫描已${task.scheduler_enabled ? '开启' : '关闭'}`)
  }
  // 直接调 API 保存，不触发全量 reload
  try {
    await organizerApi.saveConfig({
      rename_rules: props.rules,
      organize_tasks: props.tasks,
    })
  } catch (e) {
    showError('保存失败')
  }
}

// --- 任务执行（后台静默） ---
async function runTaskBackground(task: any) {
  try {
    const data = await organizerApi.startBackground(task, { dry_run: false })
    if (data?.status === 'success') {
      success('任务已在后台启动')
    } else {
      showError('启动失败: ' + (data?.message || '未知错误'))
    }
  } catch (e: any) {
    showError('启动失败: ' + e.message)
  }
}

// --- 任务执行（流式预览 + 手动提交） ---
const showExecModal = ref(false)
const isRunning = ref(false)
const isDryRun = ref(true)
const execLogs = ref<any[]>([])
const scanningStatus = ref('')
const currentTask = ref<any>(null)

async function readStream(response: Response) {
  const reader = response.body!.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() || ''
    for (const line of lines) {
      if (!line.trim()) continue
      try {
        const msg = JSON.parse(line)
        if (msg.type === 'scan') {
          scanningStatus.value = msg.path
        } else if (['item', 'skip', 'error', 'start', 'info'].includes(msg.type)) {
          execLogs.value.push(msg)
        } else if (msg.type === 'finish') {
          scanningStatus.value = ''
          success(`预览完成: 处理了 ${msg.count} 个文件`)
        }
      } catch {}
    }
  }
}

async function runTaskPreview(task: any) {
  currentTask.value = task
  showExecModal.value = true
  isDryRun.value = true
  isRunning.value = true
  execLogs.value = []
  scanningStatus.value = ''

  try {
    const response = await organizerApi.streamAdhoc(task, { dry_run: true })
    await readStream(response)
  } catch {
    showError('任务中断')
  } finally {
    isRunning.value = false
  }
}

async function commitBatch() {
  const commitItems = execLogs.value.filter(l => l.type === 'item' && l.status === 'success')
  if (commitItems.length === 0) {
    warning('没有可执行的项目')
    return
  }

  isDryRun.value = false
  isRunning.value = true
  execLogs.value = []

  try {
    const response = await organizerApi.streamExecute({
      items: commitItems,
      conflict_mode: currentTask.value?.overwrite_mode ? 'overwrite' : 'skip',
    })
    if (response.ok) {
      await readStream(response)
      success('整理任务执行完毕')
    } else {
      showError('执行请求失败')
    }
  } catch {
    showError('执行过程出错')
  } finally {
    isRunning.value = false
  }
}

async function requestRunTask(task: any) {
  const ok = await confirm({
    title: '启动整理任务',
    content: `您希望如何运行任务 "${task.name}"？`,
    confirmText: '后台静默执行',
    cancelText: '预览并手动执行',
  })
  if (ok === true) {
    runTaskBackground(task)
  } else if (ok === false) {
    runTaskPreview(task)
  }
  // null = 用户点击 X 关闭，不执行任何操作
}

// --- 任务日志（按任务 id 查看任务中心里的相关执行记录） ---
const showTaskLogsModal = ref(false)
const logsTaskId = ref('')
const logsTaskName = ref('')

function openTaskLogs(task: any) {
  logsTaskId.value = task?.id || ''
  logsTaskName.value = task?.name || ''
  showTaskLogsModal.value = true
}
</script>

<template>
  <div>
    <div class="d-flex justify-end mb-4">
      <v-btn variant="tonal" color="primary" prepend-icon="mdi-plus" @click="openAddTask">添加任务</v-btn>
    </div>

    <AsyncState
      :loading="loading && !tasks.length"
      :empty="!loading && !tasks.length"
      empty-icon="mdi-folder-sync-outline"
      empty-title="暂无整理任务"
      empty-description='点击"添加任务"创建第一个整理任务'
    >
      <template #loading>
        <v-row>
          <v-col v-for="i in 3" :key="i" cols="12" sm="6" md="4">
            <v-skeleton-loader type="card" />
          </v-col>
        </v-row>
      </template>
      <v-row>
      <v-col
        v-for="(task, index) in tasks"
        :key="task.id"
        cols="12" sm="6" md="4"
        draggable="true"
        :class="{ 'drag-sorting': dragIndex === index, 'drag-over': dragOverIndex === index }"
        @dragstart="onDragStart(index, $event)"
        @dragover="onDragOver(index, $event)"
        @dragend="onDragEnd"
      >
        <v-card class="glass-card manage-card cursor-pointer" :class="{ 'hover-lift': dragIndex === -1 }" @click="dragIndex === -1 && openEditTask(index)">
          <!-- 标题行：图标与左侧导航「整理管理」保持一致（与链接同步卡片同款排版） -->
          <div class="manage-card__header">
            <div class="d-flex align-center ga-2 manage-card__title">
              <v-icon start color="primary" size="20">mdi-folder-sync-outline</v-icon>
              <span class="text-truncate">{{ task.name }}</span>
            </div>
            <v-chip v-if="task.pure_move" size="small" variant="tonal" color="info" class="manage-card__badge">纯搬运</v-chip>
            <v-chip size="small" variant="tonal" color="info" class="manage-card__badge">{{ actionTypeLabel(task.action_type) }}</v-chip>
          </div>

          <!-- 信息区：路径容器（源 → 目标 竖向布局） -->
          <div class="manage-card__body">
            <div class="task-path-container">
              <div class="task-path-item">
                <span class="via-badge" :class="task.source_via === 'cd2' ? 'via-badge--cd2' : 'via-badge--local'">
                  {{ task.source_via === 'cd2' ? 'CD2' : '本地' }}
                </span>
                <span class="task-path-text" :title="task.source_dir">{{ task.source_dir || '-' }}</span>
              </div>
              <div class="task-path-divider">
                <v-icon size="14">mdi-arrow-down</v-icon>
              </div>
              <div class="task-path-item">
                <span class="via-badge" :class="task.target_via === 'cd2' ? 'via-badge--cd2' : 'via-badge--local'">
                  {{ task.target_via === 'cd2' ? 'CD2' : '本地' }}
                </span>
                <span class="task-path-text" :title="task.target_dir">{{ task.target_dir || '-' }}</span>
              </div>
            </div>

            <div class="manage-card__tags manage-card__tags--center">
              <v-chip
                size="small"
                :color="task.incremental_enabled ? 'info' : 'default'"
                variant="tonal"
                class="cursor-pointer"
                @click.stop="toggleTaskMonitor(task, 'incremental')"
              >
                <v-icon start size="14">{{ task.incremental_enabled ? 'mdi-eye-outline' : 'mdi-eye-off-outline' }}</v-icon>
                实时监控
              </v-chip>
              <v-chip
                size="small"
                :color="task.scheduler_enabled ? 'info' : 'default'"
                variant="tonal"
                class="cursor-pointer"
                @click.stop="toggleTaskMonitor(task, 'scheduler')"
              >
                <v-icon start size="14">{{ task.scheduler_enabled ? 'mdi-timer-outline' : 'mdi-timer-off-outline' }}</v-icon>
                定时扫描
              </v-chip>
            </div>
          </div>

          <v-divider />
          <v-card-actions class="manage-card__actions">
            <v-spacer />
            <v-btn size="small" variant="tonal" color="primary" prepend-icon="mdi-play-outline" @click.stop="requestRunTask(task)">执行</v-btn>
            <v-btn size="small" variant="tonal" color="info" prepend-icon="mdi-text-box-outline" @click.stop="openTaskLogs(task)">日志</v-btn>
            <v-btn size="small" variant="tonal" color="info" prepend-icon="mdi-content-copy" @click.stop="duplicateTask(index)">复制</v-btn>
            <v-btn size="small" variant="tonal" color="error" prepend-icon="mdi-delete-outline" @click.stop="deleteTask(index)">删除</v-btn>
          </v-card-actions>
        </v-card>
      </v-col>
    </v-row>
    </AsyncState>

    <!-- 任务编辑弹窗 -->
    <TaskEditModal
      v-model="showTaskModal"
      :is-new="isNewTask"
      :task-form="taskForm"
      :rules="rules"
      @save="handleSaveTask"
    />

    <!-- 执行日志/预览弹窗 -->
    <ExecutionLogModal
      v-model="showExecModal"
      :is-dry-run="isDryRun"
      :is-running="isRunning"
      :logs="execLogs"
      :scanning-status="scanningStatus"
      :target-dir="currentTask?.target_dir || ''"
      @commit="commitBatch"
    />

    <!-- 任务日志列表弹窗（查看该任务在任务中心的相关执行记录） -->
    <TaskLogsModal
      v-model="showTaskLogsModal"
      :task-id="logsTaskId"
      :task-name="logsTaskName"
    />
  </div>
</template>

<!-- scoped 样式已迁移至 styles/cards.css（.task-path-* / .via-badge*，与 StrmView 共用） -->

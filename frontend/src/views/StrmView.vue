<script setup lang="ts">
/**
 * StrmView — STRM 生成器
 *
 * 功能:
 * - 卡片网格展示 STRM 任务（与整理任务卡片样式统一）
 * - 卡片拖拽排序（与整理任务一致）
 * - 新建/编辑/删除/复制任务
 * - 运行任务
 * - 查看联动日志（就地弹窗，按 STRM 任务 id 精确筛选联动记录）
 * - 切换实时监控/定时扫描
 * - 完整编辑表单 Modal（Tab 分页，功能对齐全旧前端）
 */
import { ref, reactive, watch, onMounted } from 'vue'
import { strmApi, configApi, clientsApi } from '@/api'
import { useNotification, useConfirm, useDragSort } from '@/composables'
import FolderBrowserModal from '@/views/organizer/FolderBrowserModal.vue'
import StrmTaskLogsModal from '@/views/organizer/StrmTaskLogsModal.vue'
import { EmptyState } from '@/components/common'
import { DialogTitle } from '@/components/common'

defineOptions({ name: 'StrmView' })

const { success, error: showError, info } = useNotification()
const { confirm } = useConfirm()

// ---------- 目录浏览选择（STRM 任务源/目标目录） ----------
const showFolderBrowser = ref(false)
const browsingField = ref<'source_path' | 'target_path'>('source_path')
const browsingVia = ref<'local' | 'cd2'>('local')

const openFolderBrowser = (field: 'source_path' | 'target_path') => {
  browsingField.value = field
  // CD2 gRPC 模式的源目录是 CD2 云盘内部路径（如 /115open/xxx），走云盘浏览；目标目录始终本地
  browsingVia.value = field === 'source_path' && taskForm.sync_mode === 'cd2_api' ? 'cd2' : 'local'
  showFolderBrowser.value = true
}

const onFolderSelected = (path: string) => {
  taskForm[browsingField.value] = path
}

// ---------- 链接前缀预设（从 CD2 下载客户端配置自动拼入，填入后仍可手动修改） ----------
const ensureTrailingSlash = (p: string) => (p.endsWith('/') ? p : p + '/')

function cd2Netloc(url: string): string | null {
  try {
    return new URL(url.includes('://') ? url : 'http://' + url).host
  } catch {
    return null
  }
}

async function applyPrefixPreset(kind: 'cd2_http' | 'cd2_local') {
  let cd2: any = null
  try {
    const clients = await clientsApi.getClients()
    cd2 = (clients || []).find((c: any) => c.type === 'cd2') || null
  } catch {
    cd2 = null
  }
  if (!cd2) {
    info('未找到已配置的 CD2 下载客户端，请先在 设置 → 下载客户端管理 中添加')
    return
  }

  if (kind === 'cd2_local') {
    const mountPath = (cd2.mount_path || '').trim()
    if (!mountPath) {
      info('CD2 客户端尚未填写「CD2 本地挂载点」，请先在 下载客户端管理 中填写')
      return
    }
    taskForm.content_prefix = ensureTrailingSlash(mountPath)
    return
  }

  // CD2 HTTP 直链：http://{host}/static/http/{host}/False//{云端子路径}/
  const netloc = cd2Netloc((cd2.url || '').trim())
  if (!netloc) {
    showError('CD2 客户端地址无效，无法生成前缀')
    return
  }
  let prefix = `http://${netloc}/static/http/${netloc}/False//`
  const source = (taskForm.source_path || '').trim()
  const mountPath = (cd2.mount_path || '').trim().replace(/\/+$/, '')
  if (source) {
    let cloudSub = ''
    if (mountPath && source.startsWith(mountPath)) {
      // 源目录在挂载点内：截取挂载点之后的云端子路径
      cloudSub = source.slice(mountPath.length).replace(/^\/+|\/+$/g, '')
    } else if (taskForm.sync_mode === 'cd2_api' && source.startsWith('/')) {
      // CD2 云路径源（如 /123云盘/xxx）：本身即云端子路径
      cloudSub = source.replace(/^\/+|\/+$/g, '')
    }
    if (cloudSub) prefix += cloudSub + '/'
  }
  taskForm.content_prefix = prefix
}

// ---------- 测试生成 STRM（单文件实际落盘） ----------
const showTestGen = ref(false)
const testGenFile = ref('')
const testGenLoading = ref(false)
const testGenResult = ref<any>(null)

function openTestGen() {
  testGenFile.value = ''
  testGenResult.value = null
  showTestGen.value = true
}

async function handleTestGenerate() {
  const filePath = testGenFile.value.trim()
  if (!filePath) {
    showError('请输入要测试的文件路径')
    return
  }
  if (!taskForm.source_path || !taskForm.target_path) {
    showError('请先填写源目录和目标目录')
    return
  }
  testGenLoading.value = true
  testGenResult.value = null
  try {
    const res = await strmApi.generateOne({
      file_path: filePath,
      config: {
        ...taskForm,
        source_dir: taskForm.source_path,
        target_dir: taskForm.target_path,
        target_extensions: taskForm.target_extensions.split(',').map((s: string) => s.trim()).filter(Boolean),
        meta_extensions: taskForm.meta_extensions.split(',').map((s: string) => s.trim()).filter(Boolean),
      },
    })
    testGenResult.value = res
    if (res?.status === 'success') {
      success(`已实际生成: ${res.written_path || res.rel_path || filePath}`)
    } else {
      showError(res?.message || '生成失败')
    }
  } catch (e: any) {
    showError(e?.message || '测试生成失败')
  } finally {
    testGenLoading.value = false
  }
}

const tasks = ref<any[]>([])
const loading = ref(false)

// 拖拽排序（可变模式：直接重排 tasks，完成后持久化到配置）
const { dragIndex, dragOverIndex, onDragStart, onDragOver, onDragEnd } = useDragSort(tasks, {
  onSort: saveTaskOrder,
})

async function saveTaskOrder() {
  try {
    const config = await configApi.getConfig()
    // 按界面上的新顺序重排配置里的 strm_tasks（按 id 对应，避免覆盖拖拽期间的其他改动）
    const byId = new Map<string, any>((config.strm_tasks || []).map((t: any) => [t.id, t]))
    const ordered = tasks.value.map((t: any) => byId.get(t.id) || t)
    await configApi.saveConfig({ ...config, strm_tasks: ordered })
    success('排序已保存')
  } catch (e) {
    showError('保存排序失败')
  }
}

// 编辑 Modal
const showModal = ref(false)
const isNewTask = ref(true)
const editingIndex = ref(-1)
const saving = ref(false)
const activeTab = ref('basic')

// 预览
const previewLoading = ref(false)
const previewData = ref<any>(null)

// 默认扩展名
const DEFAULT_VIDEO_EXTENSIONS = '.mp4,.mkv,.ts,.iso,.rmvb,.avi,.mov,.mpeg,.mpg,.wmv,.3gp,.asf,.m4v,.flv,.m2ts,.tp,.f4v'
const DEFAULT_META_EXTENSIONS = '.nfo,.jpg,.jpeg,.png,.svg,.ass,.srt,.sup,.mp3,.flac,.wav,.aac,.webp,.ssa,.sub'

const taskForm = reactive({
  id: '',
  name: '',
  source_path: '',
  target_path: '',
  content_prefix: '',
  content_suffix: '',
  url_encode: false,
  copy_meta: true,
  clean_target: false,
  clean_empty_dirs: true,
  overwrite_strm: true,
  overwrite_meta: false,
  sync_mode: 'local',
  tree_file_path: '',
  process_interval: 0,
  // 监控
  incremental_enabled: false,
  incremental_mode: 'realtime',
  scheduler_enabled: false,
  scheduler_interval: 3600,
  monitor_interval: 10,
  webhook_enabled: true,
  // 扩展名
  target_extensions: DEFAULT_VIDEO_EXTENSIONS,
  meta_extensions: DEFAULT_META_EXTENSIONS,
})

const SYNC_MODE_OPTIONS = [
  { title: '本地文件扫描', value: 'local' },
  { title: 'CD2 云盘 (gRPC)', value: 'cd2_api' },
]

const MONITOR_MODE_OPTIONS = [
  { title: '实时 (inotify)', value: 'realtime' },
  { title: '轮询扫描', value: 'polling' },
]

const SYNC_MODE_MAP: Record<string, string> = {
  local: '本地文件扫描',
  cd2_api: 'CD2 云盘',
}

async function fetchTasks() {
  loading.value = true
  try {
    const data = await strmApi.getTasks()
    tasks.value = data || []
  } catch (e) {
    showError('获取任务列表失败')
  } finally {
    loading.value = false
  }
}

function resetForm() {
  Object.assign(taskForm, {
    id: '',
    name: '',
    source_path: '',
    target_path: '',
    content_prefix: '',
    content_suffix: '',
    url_encode: false,
    copy_meta: true,
    clean_target: false,
    clean_empty_dirs: true,
    overwrite_strm: true,
    overwrite_meta: false,
    sync_mode: 'local',
    tree_file_path: '',
    process_interval: 0,
    incremental_enabled: false,
    incremental_mode: 'realtime',
    scheduler_enabled: false,
    scheduler_interval: 3600,
    monitor_interval: 10,
    webhook_enabled: true,
    target_extensions: DEFAULT_VIDEO_EXTENSIONS,
    meta_extensions: DEFAULT_META_EXTENSIONS,
  })
  previewData.value = null
  activeTab.value = 'basic'
}

function openNew() {
  resetForm()
  isNewTask.value = true
  editingIndex.value = -1
  taskForm.id = 'strm_' + Date.now()
  taskForm.name = '新 STRM 任务'
  showModal.value = true
}

function openEdit(index: number) {
  resetForm()
  isNewTask.value = false
  editingIndex.value = index
  const rawData = JSON.parse(JSON.stringify(tasks.value[index]))

  // 旧版 monitor_mode 字段迁移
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
  if (rawData.process_interval === undefined) rawData.process_interval = 0
  if (rawData.webhook_enabled === undefined) rawData.webhook_enabled = true
  if (rawData.tree_file_path === undefined) rawData.tree_file_path = ''

  // 字段名映射
  rawData.source_path = rawData.source_path || rawData.source_dir || ''
  rawData.target_path = rawData.target_path || rawData.target_dir || ''

  // 扩展名处理：数组 → 逗号字符串
  rawData.target_extensions = Array.isArray(rawData.target_extensions)
    ? rawData.target_extensions.join(',')
    : (rawData.target_extensions || DEFAULT_VIDEO_EXTENSIONS)
  rawData.meta_extensions = Array.isArray(rawData.meta_extensions)
    ? rawData.meta_extensions.join(',')
    : (rawData.meta_extensions || DEFAULT_META_EXTENSIONS)

  Object.assign(taskForm, rawData)
  showModal.value = true
  updatePreview()
}

async function handleSave() {
  if (!taskForm.name) {
    showError('请输入任务名称')
    return
  }
  saving.value = true
  try {
    const config = await configApi.getConfig()
    const strmTasks = [...(config.strm_tasks || [])]

    const payload = {
      ...taskForm,
      source_dir: taskForm.source_path,
      target_dir: taskForm.target_path,
      target_extensions: taskForm.target_extensions.split(',').map((s: string) => s.trim()).filter(Boolean),
      meta_extensions: taskForm.meta_extensions.split(',').map((s: string) => s.trim()).filter(Boolean),
    }

    if (isNewTask.value) {
      strmTasks.push(payload)
    } else {
      // 按 id 匹配更新
      const idx = strmTasks.findIndex((t: any) => t.id === taskForm.id)
      if (idx !== -1) {
        strmTasks[idx] = payload
      } else {
        strmTasks[editingIndex.value] = payload
      }
    }

    await configApi.saveConfig({ ...config, strm_tasks: strmTasks })
    success(isNewTask.value ? '任务创建成功' : '任务更新成功')
    showModal.value = false
    fetchTasks()
  } catch (e: any) {
    showError(e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function handleDelete(index: number) {
  const task = tasks.value[index]
  const ok = await confirm({
    title: '确认删除任务',
    content: `确定要删除任务「${task.name}」吗？此操作不可撤销。`,
    confirmColor: 'error',
  })
  if (!ok) return

  try {
    const config = await configApi.getConfig()
    const strmTasks = (config.strm_tasks || []).filter((_: any, i: number) => i !== index)
    await configApi.saveConfig({ ...config, strm_tasks: strmTasks })
    success('任务已删除')
    fetchTasks()
  } catch (e) {
    showError('删除失败')
  }
}

async function handleDuplicate(index: number) {
  try {
    const config = await configApi.getConfig()
    const strmTasks = [...(config.strm_tasks || [])]
    const copy = { ...strmTasks[index], id: 'strm_' + Date.now(), name: strmTasks[index].name + ' (副本)' }
    strmTasks.splice(index + 1, 0, copy)
    await configApi.saveConfig({ ...config, strm_tasks: strmTasks })
    success('任务已复制')
    fetchTasks()
  } catch (e) {
    showError('复制失败')
  }
}

async function handleRun(taskId: string) {
  const task = tasks.value.find((t: any) => t.id === taskId)
  const taskName = task?.name || taskId
  const ok = await confirm({
    title: '确认执行',
    content: `确定要立即执行 STRM 任务 "${taskName}" 吗？`,
  })
  if (!ok) return
  try {
    const data = await strmApi.runTask(taskId)
    if (data?.status === 'success') {
      success('任务已启动，请观察任务历史查看进度')
    } else {
      showError('启动失败: ' + (data?.message || '未知错误'))
    }
  } catch (e: any) {
    showError(e?.message || '运行失败')
  }
}

// --- 任务日志（联动记录） ---
/**
 * 计算用于在「联动记录」里定位本任务事件的路由筛选关键词。
 * 联动记录存的是 CD2 云路径（file_path），需把任务源目录换算成对应的云路径前缀：
 * - cd2_api 模式：源目录本身就是云路径，直接使用；
 * - 本地挂载模式：源目录在挂载点内，剥离挂载点前缀得到云端子路径。
 */
async function resolveLinkageSearchKey(task: any): Promise<string> {
  const src = String(task?.source_path || task?.source_dir || '').trim()
  if (!src) return ''
  if (task?.sync_mode === 'cd2_api') return src
  try {
    const clients = await clientsApi.getClients()
    const cd2s = (clients || []).filter((c: any) => c.type === 'cd2')
    const client = task?.cd2_client_id
      ? cd2s.find((c: any) => c.id === task.cd2_client_id)
      : (cd2s.length === 1 ? cd2s[0] : null)
    const mappingRoot = String(task?.cd2_mapping_path || client?.mount_path || '').trim().replace(/\/+$/, '')
    if (mappingRoot && src.startsWith(mappingRoot)) {
      const sub = src.slice(mappingRoot.length).replace(/\/+$/, '')
      if (sub) return sub
    }
  } catch {
    /* 取不到客户端配置时回退源目录 */
  }
  return src
}

// 联动日志弹窗状态
const showTaskLogsModal = ref(false)
const logsTaskId = ref('')
const logsTaskName = ref('')
const logsSourcePath = ref('')

async function openTaskLogs(task: any) {
  logsTaskId.value = task?.id || ''
  logsTaskName.value = task?.name || ''
  const key = await resolveLinkageSearchKey(task)
  // 过短/根路径不用于回退筛选，避免命中全部事件
  logsSourcePath.value = key && key !== '/' && key.length > 1 ? key : ''
  showTaskLogsModal.value = true
}

async function toggleTaskMonitor(task: any, type: 'incremental' | 'scheduler') {
  const index = tasks.value.findIndex((t: any) => t.id === task.id)
  if (index === -1) return

  // 创建新对象确保 Vue 响应式追踪
  const updated = { ...task }

  // 旧版 monitor_mode 迁移
  if (updated.monitor_mode) {
    if (updated.monitor_mode === 'realtime' || updated.monitor_mode === 'polling') {
      updated.incremental_enabled = true
      updated.incremental_mode = updated.monitor_mode
    } else if (updated.monitor_mode === 'scheduled') {
      updated.scheduler_enabled = true
    }
    delete updated.monitor_mode
  }

  if (type === 'incremental') {
    updated.incremental_enabled = !updated.incremental_enabled
    if (updated.incremental_enabled && !updated.incremental_mode) updated.incremental_mode = 'realtime'
    info(`${updated.name} 实时监控已${updated.incremental_enabled ? '开启' : '关闭'}`)
  } else {
    updated.scheduler_enabled = !updated.scheduler_enabled
    if (updated.scheduler_enabled && !updated.scheduler_interval) updated.scheduler_interval = 3600
    info(`${updated.name} 定时扫描已${updated.scheduler_enabled ? '开启' : '关闭'}`)
  }

  // 用数组替换方式触发 Vue 响应式更新
  const newTasks = [...tasks.value]
  newTasks[index] = updated
  tasks.value = newTasks

  // 直接调 API 保存，不触发全量 reload
  try {
    const config = await configApi.getConfig()
    const strmTasks = [...(config.strm_tasks || [])]
    const idx = strmTasks.findIndex((t: any) => t.id === task.id)
    if (idx !== -1) {
      strmTasks[idx] = { ...updated }
      await configApi.saveConfig({ ...config, strm_tasks: strmTasks })
    }
  } catch (e) {
    showError('保存状态失败')
  }
}

// --- 预览 ---
let previewTimer: ReturnType<typeof setTimeout> | null = null
function updatePreview() {
  if (previewTimer) clearTimeout(previewTimer)
  previewTimer = setTimeout(async () => {
    if (!showModal.value) return
    if (!taskForm.source_path) {
      previewData.value = null
      return
    }
    previewLoading.value = true
    try {
      const data = await strmApi.preview({
        source_path: taskForm.source_path,
        target_path: taskForm.target_path,
        content_prefix: taskForm.content_prefix,
        content_suffix: taskForm.content_suffix,
        url_encode: taskForm.url_encode,
        sync_mode: taskForm.sync_mode,
      })
      previewData.value = data
    } catch (e) {
      previewData.value = null
    } finally {
      previewLoading.value = false
    }
  }, 500)
}

// 核心设置中影响预览的字段变化时自动刷新
watch(
  () => [taskForm.source_path, taskForm.target_path, taskForm.content_prefix, taskForm.content_suffix, taskForm.url_encode],
  () => updatePreview(),
)

onMounted(() => {
  fetchTasks()
})
</script>

<template>
  <v-container fluid class="pa-4 pa-md-6">
    <div class="d-flex justify-end mb-4">
      <v-btn variant="tonal" color="primary" prepend-icon="mdi-plus" @click="openNew">
        新建任务
      </v-btn>
    </div>

    <!-- 加载骨架屏（仅首屏/无数据时显示；刷新时保留旧卡片，避免整块闪烁） -->
    <template v-if="loading && !tasks.length">
      <v-row>
        <v-col v-for="i in 4" :key="i" cols="12" sm="6" md="4">
          <v-skeleton-loader type="card" />
        </v-col>
      </v-row>
    </template>

    <!-- 任务卡片网格 -->
    <template v-else-if="tasks.length > 0">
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
          <v-card class="glass-card manage-card cursor-pointer" :class="{ 'hover-lift': dragIndex === -1 }" @click="dragIndex === -1 && openEdit(index)">
            <!-- 标题行 -->
            <div class="manage-card__header">
              <div class="d-flex align-center ga-2 manage-card__title">
                <v-icon start color="primary" size="20">mdi-link-variant</v-icon>
                <span class="text-truncate">{{ task.name }}</span>
              </div>
              <v-chip size="small" variant="tonal" color="info" class="manage-card__badge">
                {{ SYNC_MODE_MAP[task.sync_mode] || '本地文件扫描' }}
              </v-chip>
            </div>

            <!-- 信息区：路径容器（源 → 目标 竖向布局） -->
            <div class="manage-card__body">
              <div class="task-path-container">
                <div class="task-path-item">
                  <span class="via-badge" :class="task.sync_mode === 'cd2_api' ? 'via-badge--cd2' : 'via-badge--local'">
                    {{ task.sync_mode === 'cd2_api' ? 'CD2' : '本地' }}
                  </span>
                  <span class="task-path-text" :title="task.source_path || task.source_dir">{{ task.source_path || task.source_dir || '-' }}</span>
                </div>
                <div class="task-path-divider">
                  <v-icon size="14">mdi-arrow-down</v-icon>
                </div>
                <div class="task-path-item">
                  <span class="via-badge via-badge--local">本地</span>
                  <span class="task-path-text" :title="task.target_path || task.target_dir">{{ task.target_path || task.target_dir || '-' }}</span>
                </div>
              </div>

              <!-- 状态标签 -->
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
            <v-card-actions class="manage-card__actions" @click.stop>
              <v-spacer />
              <v-btn size="small" variant="tonal" color="primary" prepend-icon="mdi-play-outline" @click="handleRun(task.id)">执行</v-btn>
              <v-btn size="small" variant="tonal" color="info" prepend-icon="mdi-text-box-outline" @click="openTaskLogs(task)">日志</v-btn>
              <v-btn size="small" variant="tonal" color="info" prepend-icon="mdi-content-copy" @click="handleDuplicate(index)">复制</v-btn>
              <v-btn size="small" variant="tonal" color="error" prepend-icon="mdi-delete-outline" @click="handleDelete(index)">删除</v-btn>
            </v-card-actions>
          </v-card>
        </v-col>
      </v-row>
    </template>

    <!-- 空状态 -->
    <EmptyState
      v-else
      icon="mdi-link-variant"
      title="暂无 STRM 任务"
      description="点击「新建任务」创建你的第一个 STRM 生成任务"
    >
      <template #actions>
        <v-btn color="primary" variant="tonal" prepend-icon="mdi-plus" @click="openNew">新建任务</v-btn>
      </template>
    </EmptyState>

    <!-- 编辑 Modal — Tab 分页，功能对齐全旧前端 -->
    <v-dialog v-model="showModal" max-width="800" scrollable>
      <v-card class="glass-card">
<DialogTitle icon="mdi-link-variant" :title="isNewTask ? '新建 STRM 任务' : '编辑 STRM 任务'" @close="showModal = false" />
        <v-divider />
        <v-card-text class="pa-0">
          <v-tabs v-model="activeTab" density="compact" color="primary">
            <v-tab value="basic">核心设置</v-tab>
            <v-tab value="automation">自动化</v-tab>
            <v-tab value="filters">过滤规则</v-tab>
            <v-tab value="advanced">高级设置</v-tab>
          </v-tabs>
          <v-divider />

          <div class="pa-4">
            <!-- === 核心设置 === -->
            <div v-show="activeTab === 'basic'">
              <v-row>
                <v-col cols="12">
                  <v-text-field v-model="taskForm.name" label="任务名称" density="compact" placeholder="例如: 百度网盘电影库" />
                </v-col>
                <v-col cols="12" sm="6">
                  <v-select
                    v-model="taskForm.sync_mode"
                    label="同步模式"
                    :items="SYNC_MODE_OPTIONS"
                    density="compact"
                    :hint="taskForm.sync_mode === 'cd2_api' ? '源目录填 CD2 云路径（如 /115open/cscd2md）；实时增量靠 CD2 联动，全量扫描走 gRPC API，无需挂载' : undefined"
                    persistent-hint
                  />
                </v-col>
                <v-col cols="12" sm="6">
                  <v-text-field
                    v-model="taskForm.source_path"
                    label="源目录"
                    density="compact"
                    placeholder="待扫描的本地媒体文件夹"
                    append-inner-icon="mdi-folder-open-outline"
                    @click:append-inner="openFolderBrowser('source_path')"
                  />
                </v-col>
                <v-col cols="12" sm="6">
                  <v-text-field
                    v-model="taskForm.target_path"
                    label="目标目录"
                    density="compact"
                    placeholder="STRM 文件存放位置"
                    append-inner-icon="mdi-folder-open-outline"
                    @click:append-inner="openFolderBrowser('target_path')"
                  />
                </v-col>
                <v-col cols="12" sm="6">
                  <v-text-field v-model="taskForm.content_prefix" label="链接前缀" density="compact" placeholder="http://ip:port/...">
                    <template #append-inner>
                      <v-menu>
                        <template #activator="{ props: menuProps }">
                          <v-btn
                            icon="mdi-arrow-down-drop-circle-outline"
                            v-bind="menuProps"
                            variant="text"
                            density="compact"
                            size="small"
                            aria-label="链接前缀预设"
                          />
                        </template>
                        <v-list density="compact" min-width="280">
                          <v-list-item @click="applyPrefixPreset('cd2_http')">
                            <v-list-item-title>CD2 HTTP 直链</v-list-item-title>
                            <v-list-item-subtitle>按 CD2 地址自动拼接 /static/http/... 前缀</v-list-item-subtitle>
                          </v-list-item>
                          <v-list-item @click="applyPrefixPreset('cd2_local')">
                            <v-list-item-title>CD2 本地挂载点</v-list-item-title>
                            <v-list-item-subtitle>填入 CD2 本地挂载点路径</v-list-item-subtitle>
                          </v-list-item>
                        </v-list>
                      </v-menu>
                    </template>
                  </v-text-field>
                </v-col>
                <v-col cols="12" sm="6">
                  <v-text-field v-model="taskForm.content_suffix" label="链接后缀" density="compact" placeholder="（可选）" />
                </v-col>
                <v-col cols="12" sm="6">
                  <v-text-field v-model.number="taskForm.process_interval" label="限流间隔" type="number" density="compact" placeholder="0" hint="秒/文件 (建议: 0.5 - 1.0)" persistent-hint />
                </v-col>
              </v-row>

              <v-divider class="my-4" />

              <!-- 实时预览：生成路径 + STRM 内容 -->
              <div class="d-flex align-center justify-space-between mb-2">
                <span class="text-subtitle-2 font-weight-medium">实时 URL 预览</span>
                <v-switch v-model="taskForm.url_encode" label="路径 URL 编码" density="compact" hide-details color="primary" class="mr-2" />
              </div>
              <div class="preview-box">
                <v-progress-circular v-if="previewLoading" indeterminate size="24" color="primary" />
                <template v-else-if="previewData">
                  <div class="text-caption text-medium-emphasis">生成的 STRM 文件路径</div>
                  <div class="kv-value--mono mb-2">{{ previewData.strm_path }}</div>
                  <div class="text-caption text-medium-emphasis">STRM 内容 (URL)</div>
                  <div class="kv-value--mono">{{ previewData.preview_content }}</div>
                  <div class="text-caption text-medium-emphasis mt-2">基于文件: {{ previewData.sample_file }}</div>
                </template>
                <div v-else class="text-caption text-medium-emphasis">配置源目录以查看预览</div>
              </div>
            </div>

            <!-- === 自动化 === -->
            <div v-show="activeTab === 'automation'">
              <v-row class="mb-4">
                <v-col cols="12">
                  <div class="d-flex align-center ga-3">
                    <v-switch v-model="taskForm.incremental_enabled" label="实时监控" density="compact" hide-details color="primary" />
                    <v-select
                      v-model="taskForm.incremental_mode"
                      label="监控模式"
                      :items="MONITOR_MODE_OPTIONS"
                      density="compact"
                      hide-details
                      style="max-width: 180px"
                    />
                    <v-text-field
                      v-if="taskForm.incremental_mode === 'polling'"
                      v-model.number="taskForm.monitor_interval"
                      label="轮询间隔(秒)"
                      type="number"
                      density="compact"
                      hide-details
                      style="max-width: 160px"
                    />
                    <span v-else class="text-caption text-medium-emphasis">实时监听文件系统事件 (Inotify)</span>
                  </div>
                </v-col>
                <v-col cols="12">
                  <div class="d-flex align-center ga-3">
                    <v-switch v-model="taskForm.scheduler_enabled" label="定时扫描" density="compact" hide-details color="warning" />
                    <v-text-field
                      v-model.number="taskForm.scheduler_interval"
                      label="扫描间隔(秒)"
                      type="number"
                      density="compact"
                      hide-details
                      style="max-width: 160px"
                    />
                  </div>
                </v-col>
              </v-row>
            </div>

            <!-- === 过滤规则 === -->
            <div v-show="activeTab === 'filters'">
              <v-textarea
                v-model="taskForm.target_extensions"
                label="视频扩展名"
                auto-grow
                rows="3"
                density="compact"
                hint="逗号分隔，如 .mp4,.mkv,.ts"
                persistent-hint
              />
              <v-textarea
                v-model="taskForm.meta_extensions"
                label="元数据扩展名"
                auto-grow
                rows="3"
                density="compact"
                hint="逗号分隔，如 .nfo,.jpg,.ass"
                persistent-hint
                class="mt-4"
              />
            </div>

            <!-- === 高级设置 === -->
            <div v-show="activeTab === 'advanced'">
              <div class="d-flex flex-column ga-4">
                <div class="switch-row">
                  <v-switch v-model="taskForm.copy_meta" density="compact" hide-details color="primary" />
                  <div>
                    <div class="switch-label">同步元数据文件</div>
                    <div class="switch-desc">将 nfo、海报等元数据文件一起同步到目标目录</div>
                  </div>
                </div>
                <div class="switch-row">
                  <v-switch v-model="taskForm.clean_target" density="compact" hide-details color="primary" />
                  <div>
                    <div class="switch-label">清理无效文件</div>
                    <div class="switch-desc">扫描完成后删除目标目录中源里已不存在的 STRM 和元数据文件（不动其他文件）</div>
                  </div>
                </div>
                <div class="switch-row">
                  <v-switch v-model="taskForm.overwrite_strm" density="compact" hide-details color="primary" />
                  <div>
                    <div class="switch-label">覆盖已有 STRM</div>
                    <div class="switch-desc">目标目录存在同名 STRM 时覆盖</div>
                  </div>
                </div>
                <div class="switch-row">
                  <v-switch v-model="taskForm.overwrite_meta" density="compact" hide-details color="primary" />
                  <div>
                    <div class="switch-label">覆盖已有元数据</div>
                    <div class="switch-desc">目标目录存在同名元数据时覆盖</div>
                  </div>
                </div>
                <div class="switch-row">
                  <v-switch v-model="taskForm.clean_empty_dirs" density="compact" hide-details color="primary" />
                  <div>
                    <div class="switch-label">生成后清理空目录</div>
                    <div class="switch-desc">同步完成后删除目标目录中的空文件夹</div>
                  </div>
                </div>
                <div class="switch-row">
                  <v-switch v-model="taskForm.webhook_enabled" density="compact" hide-details color="primary" />
                  <div>
                    <div class="switch-label">实时联动策略</div>
                    <div class="switch-desc">响应 CD2 Webhook 推送并自动同步（建议开启以获得实时入库体验）</div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </v-card-text>
        <v-divider />
        <v-card-actions class="pa-4">
          <v-spacer />
          <v-btn variant="tonal" prepend-icon="mdi-flash-outline" @click="openTestGen">测试生成</v-btn>
          <v-btn variant="tonal" prepend-icon="mdi-close" @click="showModal = false">取消</v-btn>
          <v-btn variant="tonal" color="primary" prepend-icon="mdi-content-save-outline" :loading="saving" @click="handleSave">保存任务</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>

    <!-- 测试生成 STRM（单文件实际落盘） -->
    <v-dialog v-model="showTestGen" max-width="640" scrollable>
      <v-card>
        <v-card-title class="text-h6">测试生成 STRM</v-card-title>
        <v-card-text>
          <div class="text-body-2 text-medium-emphasis mb-3">
            使用当前编辑中的任务配置（源目录、链接前缀、扩展名等）实际处理一个文件，真实写出 STRM / 元数据文件。
          </div>
          <v-text-field
            v-model="testGenFile"
            label="文件路径"
            density="compact"
            placeholder="例如: /568/Hateshinaki.Scarlet.2025.1080p.BluRay.Remux.AVC.TrueHD.5.1.2Audio-AnimeF@ADE.mkv"
            hint="可直接填文件名或相对路径（自动拼接源目录），也可填源目录下的完整路径"
            persistent-hint
            @keyup.enter="handleTestGenerate"
          />
          <template v-if="testGenResult">
            <v-divider class="my-4" />
            <v-alert
              :type="testGenResult.status === 'success' ? 'success' : 'error'"
              density="compact"
              variant="tonal"
            >
              {{ testGenResult.message || (testGenResult.status === 'success' ? '生成成功' : '生成失败') }}
            </v-alert>
            <div v-if="testGenResult.written_path" class="mt-3">
              <div class="text-caption text-medium-emphasis">实际落盘文件</div>
              <div class="kv-value--mono">{{ testGenResult.written_path }}</div>
            </div>
            <div v-if="testGenResult.content" class="mt-3">
              <div class="text-caption text-medium-emphasis">STRM 内容</div>
              <div class="kv-value--mono">{{ testGenResult.content }}</div>
            </div>
          </template>
        </v-card-text>
        <v-card-actions class="pa-4">
          <v-spacer />
          <v-btn variant="tonal" @click="showTestGen = false">关闭</v-btn>
          <v-btn variant="tonal" color="primary" prepend-icon="mdi-flash-outline" :loading="testGenLoading" @click="handleTestGenerate">确认生成</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>

    <!-- 目录浏览选择 -->
    <FolderBrowserModal
      v-model="showFolderBrowser"
      :via="browsingVia"
      :title="browsingField === 'source_path' ? (browsingVia === 'cd2' ? '选择源目录 (CD2 云盘)' : '选择源目录') : '选择目标目录'"
      @select="onFolderSelected"
    />

    <!-- 任务联动日志（就地弹窗） -->
    <StrmTaskLogsModal
      v-model="showTaskLogsModal"
      :task-id="logsTaskId"
      :task-name="logsTaskName"
      :source-path="logsSourcePath"
    />
  </v-container>
</template>

<!-- scoped 样式已迁移至 styles/cards.css（.task-path-* / .via-badge*，与 TasksTab 共用） -->

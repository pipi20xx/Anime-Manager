<script setup lang="ts">
/**
 * TaskEditModal — 任务编辑弹窗
 *
 * 分 Tab 表单: 核心配置 / 自动化 / 过滤规则 / 高级选项
 */
import { ref, computed, watch } from 'vue'
import FolderBrowserModal from './FolderBrowserModal.vue'
import { getActionTypeHint } from '@/utils/organizeActions'
import { DialogTitle } from '@/components/common'

defineOptions({ name: 'TaskEditModal' })

const props = defineProps<{
  modelValue: boolean
  isNew: boolean
  taskForm: any
  rules: any[]
}>()

const emit = defineEmits<{
  'update:modelValue': [val: boolean]
  save: []
}>()

const taskEditTab = ref('basic')

const actionTypeOptions = computed(() => {
  let options = [
    { title: '物理移动', value: 'move' },
    { title: '完整复制', value: 'copy' },
    { title: '建立硬链', value: 'link' },
    { title: 'CD2 移动', value: 'cd2_move' },
    { title: 'CD2 复制', value: 'cd2_copy' },
    { title: '仅记录哈希', value: 'hash_only' },
  ]
  // 任一端选择了 CD2 云盘：仅支持云操作模式（hash_only 只读源文件，云源走流式计算，允许）
  if (props.taskForm.source_via === 'cd2' || props.taskForm.target_via === 'cd2') {
    options = options.filter((o) => ['cd2_move', 'cd2_copy', 'hash_only'].includes(o.value))
  }
  // 纯搬运不做哈希，排除「仅记录哈希」
  if (props.taskForm.pure_move) {
    options = options.filter((o) => o.value !== 'hash_only')
  }
  return options
})

// 当前组合下的操作说明（无匹配文案时不显示）
const actionTypeHint = computed(() => {
  if (props.taskForm.pure_move) {
    return '纯搬运：文件按源目录相对路径原样搬到目标目录（文件名不变），不识别、不算哈希、不查 Emby、不做字幕子集化、不联动 STRM。'
  }
  return getActionTypeHint(props.taskForm.action_type, props.taskForm.source_via, props.taskForm.target_via)
})

// 切换源/目标类型或纯搬运开关后，若当前操作类型不再可选则自动纠正
watch(
  () => [props.taskForm.source_via, props.taskForm.target_via, props.taskForm.pure_move],
  () => {
    const valid = actionTypeOptions.value.some((o) => o.value === props.taskForm.action_type)
    if (!valid) {
      const disk = props.taskForm.source_via === 'cd2' || props.taskForm.target_via === 'cd2'
      props.taskForm.action_type = disk ? 'cd2_move' : 'move'
    }
  }
)

// ---------- 目录浏览选择 ----------
const showFolderBrowser = ref(false)
const browsingField = ref<'source_dir' | 'target_dir'>('source_dir')
const browsingVia = computed(() =>
  browsingField.value === 'source_dir' ? props.taskForm.source_via : props.taskForm.target_via
)

const openFolderBrowser = (field: 'source_dir' | 'target_dir') => {
  browsingField.value = field
  showFolderBrowser.value = true
}

const onFolderSelected = (path: string) => {
  props.taskForm[browsingField.value] = path
}
</script>

<template>
  <v-dialog :model-value="modelValue" @update:model-value="emit('update:modelValue', $event)" max-width="720" scrollable>
    <v-card class="glass-card">
<DialogTitle icon="mdi-folder-sync-outline" :title="isNew ? '创建新整理任务' : '编辑任务配置'" @close="emit('update:modelValue', false)" />
      <v-divider />

      <v-card-text class="pa-4">
        <v-tabs v-model="taskEditTab" density="compact" color="primary" class="mb-4">
          <v-tab value="basic">核心配置</v-tab>
          <v-tab value="automation">自动化</v-tab>
          <v-tab value="filters">过滤规则</v-tab>
          <v-tab value="advanced">高级选项</v-tab>
        </v-tabs>

        <v-window v-model="taskEditTab">
          <!-- 核心配置 -->
          <v-window-item value="basic">
            <v-text-field
              v-model="taskForm.name"
              label="任务名称"
              placeholder="起个名字"
              variant="outlined"
              density="compact"
              class="mb-3"
            />

            <v-select
              v-model="taskForm.rule_id"
              label="重命名规则"
              :items="rules.map((r: any) => ({ title: r.name, value: r.id }))"
              clearable
              placeholder="选择规则"
              variant="outlined"
              density="compact"
              class="mb-3"
            />

            <div class="mb-2">
              <div class="text-caption text-medium-emphasis mb-1">源目录类型</div>
              <v-btn-toggle v-model="taskForm.source_via" mandatory density="compact" class="mb-2">
                <v-btn value="local" prepend-icon="mdi-harddisk">本地路径</v-btn>
                <v-btn value="cd2" prepend-icon="mdi-cloud-outline">CD2 云盘</v-btn>
              </v-btn-toggle>
            </div>
            <v-text-field
              v-model="taskForm.source_dir"
              :label="taskForm.source_via === 'cd2' ? '源目录 (CD2 路径，如 /115open/downloads)' : '源目录'"
              :placeholder="taskForm.source_via === 'cd2' ? '/115open/downloads' : '待整理的文件夹'"
              variant="outlined"
              density="compact"
              class="mb-1"
              append-inner-icon="mdi-folder-open-outline"
              @click:append-inner="openFolderBrowser('source_dir')"
            />
            <v-alert
              v-if="taskForm.source_via === 'cd2'"
              type="info" variant="tonal" density="compact" class="mb-3"
            >
              将通过 CD2 gRPC 直接扫描云盘目录（无需挂载）。云盘源暂不支持关联字幕识别与哈希计算。
            </v-alert>

            <div class="mb-2 mt-2">
              <div class="text-caption text-medium-emphasis mb-1">目标目录类型</div>
              <v-btn-toggle v-model="taskForm.target_via" mandatory density="compact" class="mb-2">
                <v-btn value="local" prepend-icon="mdi-harddisk">本地路径</v-btn>
                <v-btn value="cd2" prepend-icon="mdi-cloud-outline">CD2 云盘</v-btn>
              </v-btn-toggle>
            </div>
            <v-text-field
              v-model="taskForm.target_dir"
              :label="taskForm.target_via === 'cd2' ? '目标目录 (CD2 路径，如 /115open/media)' : '目标目录'"
              :placeholder="taskForm.target_via === 'cd2' ? '/115open/media' : '整理后的根目录'"
              variant="outlined"
              density="compact"
              class="mb-1"
              append-inner-icon="mdi-folder-open-outline"
              @click:append-inner="openFolderBrowser('target_dir')"
            />
            <v-alert
              v-if="taskForm.target_via === 'cd2'"
              type="info" variant="tonal" density="compact" class="mb-3"
            >
              整理结果将直接写入 CD2 云盘：云→云走服务器端移动/复制；本地→云走 Remote Upload 协议上传。
            </v-alert>
            <v-alert
              v-if="taskForm.source_via === 'cd2' && taskForm.target_via === 'local'"
              type="info" variant="tonal" density="compact" class="mb-3"
            >
              将通过 CD2 下载接口把云端文件直接下载到本地目录（免挂载），完成后可按操作类型删除云端源文件。
            </v-alert>

            <v-select
              v-model="taskForm.action_type"
              label="操作类型"
              :items="actionTypeOptions"
              variant="outlined"
              density="compact"
            />
            <v-alert
              v-if="actionTypeHint"
              type="info" variant="tonal" density="compact" class="mt-1 mb-3"
              icon="mdi-information-outline"
            >
              {{ actionTypeHint }}
            </v-alert>
          </v-window-item>

          <!-- 自动化 -->
          <v-window-item value="automation">
            <div class="org-config-row mb-4">
              <v-switch v-model="taskForm.incremental_enabled" color="primary" density="compact" hide-details />
              <div class="flex-grow-1">
                <div class="font-weight-medium">实时监控</div>
                <div class="text-caption text-medium-emphasis">监听文件系统事件</div>
                <div v-if="taskForm.source_via === 'cd2'" class="text-caption text-warning">
                  云盘源暂不支持实时监控（本地文件系统事件不可用），任务将按计划扫描执行
                </div>
              </div>
            </div>

            <template v-if="taskForm.incremental_enabled">
              <v-select
                v-model="taskForm.incremental_mode"
                label="监控模式"
                :items="[{ title: '实时 (Inotify)', value: 'realtime' }, { title: '轮询', value: 'polling' }]"
                variant="outlined"
                density="compact"
                class="mb-3"
              />
              <v-text-field
                v-if="taskForm.incremental_mode === 'polling'"
                v-model="taskForm.monitor_interval"
                label="轮询间隔 (秒)"
                type="number"
                variant="outlined"
                density="compact"
                class="mb-3"
              />
            </template>

            <div class="org-config-row mb-4">
              <v-switch v-model="taskForm.scheduler_enabled" color="primary" density="compact" hide-details />
              <div class="flex-grow-1">
                <div class="font-weight-medium">定时扫描</div>
                <div class="text-caption text-medium-emphasis">按固定间隔自动扫描</div>
              </div>
            </div>

            <v-text-field
              v-if="taskForm.scheduler_enabled"
              v-model="taskForm.scheduler_interval"
              label="扫描间隔 (秒)"
              type="number"
              variant="outlined"
              density="compact"
              class="mb-3"
            />

            <div class="org-config-row mb-4">
              <v-switch v-model="taskForm.skip_rate_limit" color="primary" density="compact" hide-details />
              <div class="flex-grow-1">
                <div class="font-weight-medium">跳过限流</div>
                <div class="text-caption text-medium-emphasis">跳过某些类型的限流</div>
              </div>
            </div>

            <v-text-field
              v-model="taskForm.process_interval"
              label="限流间隔 (秒)"
              type="number"
              variant="outlined"
              density="compact"
              class="mb-3"
            />

            <template v-if="taskForm.skip_rate_limit">
              <div class="text-subtitle-2 font-weight-medium mb-2">跳过类型</div>
              <v-checkbox v-model="taskForm.skip_rate_limit_types" value="history" label="历史记录跳过" density="compact" hide-details />
              <v-checkbox v-model="taskForm.skip_rate_limit_types" value="recognition_failed" label="识别失败跳过" density="compact" hide-details />
              <v-checkbox v-model="taskForm.skip_rate_limit_types" value="emby_exists" label="Emby已存在跳过" density="compact" hide-details />
              <v-checkbox v-model="taskForm.skip_rate_limit_types" value="regex_match" label="正则匹配跳过" density="compact" hide-details />
            </template>
          </v-window-item>

          <!-- 过滤规则 -->
          <v-window-item value="filters">
            <div class="text-subtitle-2 font-weight-medium mb-3">忽略文件正则</div>
            <v-combobox
              v-model="taskForm.ignore_file_regex"
              label="添加忽略文件正则"
              multiple
              chips
              clearable
              variant="outlined"
              density="compact"
              class="mb-4"
              placeholder="输入正则后回车添加"
            />

            <div class="text-subtitle-2 font-weight-medium mb-3">忽略目录正则</div>
            <v-combobox
              v-model="taskForm.ignore_dir_regex"
              label="添加忽略目录正则"
              multiple
              chips
              clearable
              variant="outlined"
              density="compact"
              placeholder="输入正则后回车添加"
            />
          </v-window-item>

          <!-- 高级选项 -->
          <v-window-item value="advanced">
            <div class="d-flex flex-column ga-4">
              <div class="switch-row">
                <v-switch v-model="taskForm.pure_move" density="compact" hide-details color="primary" />
                <div>
                  <div class="switch-label">仅搬运（跳过识别）</div>
                  <div class="switch-desc">不识别、不算哈希、不查 Emby、不做字幕子集化、不联动 STRM；按源目录相对路径原样搬到目标目录（文件名不变）</div>
                </div>
              </div>

              <div class="switch-row">
                <v-switch v-model="taskForm.use_recognized_manifest" :disabled="taskForm.pure_move" density="compact" hide-details color="primary" />
                <div>
                  <div class="switch-label">种子清单复用</div>
                  <div class="switch-desc">整理时优先查种子清单库，命中则直接复用 RSS 阶段识别的番剧/季/集（未命中回退常规识别）</div>
                </div>
              </div>

              <div class="switch-row">
                <v-switch v-model="taskForm.anime_priority" :disabled="taskForm.pure_move" density="compact" hide-details color="primary" />
                <div>
                  <div class="switch-label">动漫识别优化</div>
                  <div class="switch-desc">提升动画匹配精度，过滤同名真人剧</div>
                </div>
              </div>

              <div class="switch-row">
                <v-switch v-model="taskForm.enable_title_segmentation" :disabled="taskForm.pure_move" density="compact" hide-details color="primary" />
                <div>
                  <div class="switch-label">标题分词搜索</div>
                  <div class="switch-desc">匹配失败时将标题切分为单词重试；建议保持关闭</div>
                </div>
              </div>

              <div class="switch-row">
                <v-switch v-model="taskForm.overwrite_mode" :disabled="taskForm.action_type === 'hash_only'" density="compact" hide-details color="primary" />
                <div>
                  <div class="switch-label">覆盖模式</div>
                  <div class="switch-desc">目标路径已存在文件时允许覆盖</div>
                </div>
              </div>

              <div class="switch-row">
                <v-switch v-model="taskForm.trigger_strm" :disabled="taskForm.pure_move || taskForm.action_type === 'hash_only'" density="compact" hide-details color="primary" />
                <div>
                  <div class="switch-label">联动 STRM</div>
                  <div class="switch-desc">整理完成后自动生成/更新 STRM 文件</div>
                </div>
              </div>

              <div class="switch-row">
                <v-switch v-model="taskForm.clean_empty_dir" :disabled="taskForm.action_type === 'hash_only'" density="compact" hide-details color="primary" />
                <div>
                  <div class="switch-label">清理空目录</div>
                  <div class="switch-desc">整理后删除源目录中的空文件夹</div>
                </div>
              </div>

              <div class="switch-row">
                <v-switch v-model="taskForm.ignore_history" density="compact" hide-details color="primary" />
                <div>
                  <div class="switch-label">忽略历史</div>
                  <div class="switch-desc">跳过已成功整理或已跳过的历史记录，不重新处理</div>
                </div>
              </div>

              <div class="switch-row">
                <v-switch v-model="taskForm.retry_failed" density="compact" hide-details color="primary" />
                <div>
                  <div class="switch-label">重试失败项</div>
                  <div class="switch-desc">重新尝试之前识别失败的文件（TMDB 数据可能已更新）</div>
                </div>
              </div>

              <div class="switch-row">
                <v-switch v-model="taskForm.check_emby_exists" :disabled="taskForm.pure_move || taskForm.action_type === 'hash_only'" density="compact" hide-details color="primary" />
                <div>
                  <div class="switch-label">Emby 检查</div>
                  <div class="switch-desc">检测 Emby 库是否存在，存在则跳过处理</div>
                </div>
              </div>

              <div>
                <div class="switch-row">
                  <v-switch v-model="taskForm.calculate_hash" :disabled="taskForm.pure_move || taskForm.action_type === 'hash_only'" density="compact" hide-details color="primary" />
                  <div>
                    <div class="switch-label">哈希计算</div>
                    <div class="switch-desc">整理时计算 SHA1 和 ED2K 哈希值并记录</div>
                  </div>
                </div>
                <div v-if="taskForm.calculate_hash && !taskForm.pure_move && taskForm.action_type !== 'hash_only' && taskForm.source_via !== 'cd2'" class="org-hash-warning">
                  ⚠️ 需要读取整个文件，云盘环境不建议开启
                </div>
              </div>

              <div class="switch-row">
                <v-switch v-model="taskForm.series_fingerprint" :disabled="taskForm.pure_move" density="compact" hide-details color="primary" />
                <div>
                  <div class="switch-label">智能记忆</div>
                  <div class="switch-desc">自动记住系列特征，后续文件实现秒级识别</div>
                </div>
              </div>

              <div class="switch-row">
                <v-switch v-model="taskForm.force_ai" :disabled="taskForm.pure_move" density="compact" hide-details color="primary" />
                <div>
                  <div class="switch-label">强制 AI 识别</div>
                  <div class="switch-desc">
                    本任务跳过智能记忆与常规搜索，直接由 AI 推断标题/季/集（等效特权规则 ai=1）。
                    新建任务时默认取全局设置；需先在「AI 实验室」配好模型。
                  </div>
                </div>
              </div>

              <div>
                <div class="switch-row">
                  <v-switch
                    v-model="taskForm.subset_subtitles"
                    :disabled="taskForm.pure_move || taskForm.action_type === 'hash_only'"
                    density="compact" hide-details color="primary"
                  />
                  <div>
                    <div class="switch-label">随行字幕子集化</div>
                    <div class="switch-desc">整理时把随行的 .ass/.ssa 做字体子集化并内嵌，成品名带 .assfonts 标记</div>
                  </div>
                </div>
                <div class="switch-hint">
                  缺字体或失败时按原字幕搬运；云盘源的字幕会先下载、子集化后再随视频搬走
                </div>
              </div>

              <!-- CD2 秒传上传（仅 本地 → CD2 时显示） -->
              <div v-if="taskForm.source_via === 'local' && taskForm.target_via === 'cd2'" class="cd2-rapid-section">
                <div class="text-subtitle-2 font-weight-medium mb-2">CD2 秒传上传</div>
                <v-select
                  v-model="taskForm.cd2_rapid_mode"
                  :items="[
                    { title: '直接上传（默认）', value: 'off' },
                    { title: '秒传优先·重试后再真实上传', value: 'rapid_then_upload' },
                    { title: '仅秒传·重试后放弃', value: 'rapid_only' }
                  ]"
                  label="上传模式"
                  variant="outlined"
                  density="compact"
                  hide-details
                />
                <div class="text-caption text-medium-emphasis mt-1 mb-3">
                  开启后先尝试秒传（哈希命中即秒传，不传输数据）；未命中则按间隔自动重试
                </div>
                <div v-if="taskForm.cd2_rapid_mode !== 'off'" class="d-flex ga-3">
                  <v-text-field
                    v-model.number="taskForm.cd2_rapid_interval"
                    label="重试间隔（分钟）"
                    type="number"
                    min="1"
                    variant="outlined"
                    density="compact"
                    hide-details
                  />
                  <v-text-field
                    v-model.number="taskForm.cd2_rapid_max_retries"
                    label="最大重试次数"
                    type="number"
                    min="1"
                    variant="outlined"
                    density="compact"
                    hide-details
                  />
                </div>
                <div v-if="taskForm.cd2_rapid_mode === 'rapid_only'" class="text-caption text-warning mt-1">
                  ⚠️ 仅秒传模式下重试次数用尽将放弃上传，文件保留在原位置
                </div>
              </div>
            </div>
          </v-window-item>
        </v-window>
      </v-card-text>

      <v-divider />
      <v-card-actions class="pa-4">
        <v-spacer />
        <v-btn variant="tonal" prepend-icon="mdi-close" @click="emit('update:modelValue', false)">取消</v-btn>
        <v-btn variant="tonal" color="primary" prepend-icon="mdi-content-save-outline" @click="emit('save')">保存任务配置</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>

  <!-- 目录浏览选择 -->
  <FolderBrowserModal
    v-model="showFolderBrowser"
    :via="browsingVia"
    :title="browsingField === 'source_dir' ? '选择源目录' : '选择目标目录'"
    @select="onFolderSelected"
  />
</template>

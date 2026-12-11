<script setup lang="ts">
/**
 * AiLabView — AI 实验室
 *
 * 功能:
 * - AI 助手配置 (模型/温度/token/回退等)
 * - AI 对话 (AiChatPanel：SSE 真流式、工具卡片、斜杠技能、历史持久化)
 * - 工具列表 (按分类分组、搜索、测试运行)
 * - 技能管理 (搜索、启用/禁用、重载、详情查看、跳转对话)
 * - Telegram Bot 配置
 */
import { ref, reactive, computed, onMounted, nextTick } from 'vue'
import { api, apiFetch } from '@/api'
import { configApi } from '@/api'
import { useNotification } from '@/composables'
import { useDynamicHeaderTab } from '@/composables/useDynamicHeaderTab'
import { PasswordInput, DialogTitle, SectionHeader } from '@/components/common'
import AiChatPanel from '@/components/ai/AiChatPanel.vue'
import { renderAiMarkdown } from '@/utils/aiMarkdown'

defineOptions({ name: 'AiLabView' })

const { success, error: showError } = useNotification()

const activeTab = ref('chat')
const configLoading = ref(false)
const saveLoading = ref(false)

// --- AI 介入测试 ---
const fallbackFilename = ref('')
const fallbackCurrentTitle = ref('')
const fallbackCurrentEpisode = ref<number | null>(null)
const fallbackLoading = ref(false)
const fallbackResult = ref<any>(null)
// 仅测试页：是否让模型正常思考（能看见思维链，但更慢更贵）；不影响线上识别
const fallbackShowThinking = ref(false)

const fallbackExamples = [
  '[LoliHouse] Spy x Family - 13 [1080p].mkv',
  '[mirufans] 小鲨鱼去郊游剧场版 都市的朋友 [1080p].mkv',
  '[SubGroup] 葬送的芙莉蓮 - 12 [1080p].mkv',
  '[ANi] 無職轉生～到了異世界就拿出真本事～II - 05 [1080p][Bilibili].mkv',
  '[VCB-Studio] 鬼滅の刃 / Kimetsu no Yaiba [01][1080p][x265 10bit FLAC].mkv',
]

// --- Markdown 渲染（AI 输出不可信，走 html:false 的安全渲染） ---
function renderMarkdown(text: string): string {
  return renderAiMarkdown(text || '')
}

// 助手配置
const assistantConfig = reactive({
  base_url: '',
  api_key: '',
  model: '',
  provider: 'ollama',
  temperature: 0.7,
  max_tokens: 64,
  max_iterations: 10,
  max_history_messages: 20,
  max_history_tokens: 24000,
  thinking_level: 'auto',
  ai_fallback_enabled: false,
  ai_mode: 'oneshot',
  ai_result_skip_memory: true,
  use_tools: true,
  enable_dynamic_tools: true,
})

// --- 模型能力：列表拉取 / 思考能力探测 ---
const availableModels = ref<{ id: string; context_length?: number | null; max_output_tokens?: number | null }[]>([])
const availableModelIds = computed(() => availableModels.value.map(m => m.id))
const modelsLoading = ref(false)
const probeLoading = ref(false)
const capability = ref<any>(null)

// AI 介入的实现方式：只影响底下用哪种实现，不影响「要不要介入」的开关
const AI_MODE_OPTIONS = [
  { title: '一次性识别（oneshot，默认）', value: 'oneshot' },
  { title: '智能体（agent，工具循环）', value: 'agent' },
]

const THINKING_LEVEL_OPTIONS = [
  { title: '跟随服务端默认（auto）', value: 'auto' },
  { title: '关闭思考（off）', value: 'off' },
  { title: '最低（minimal）', value: 'minimal' },
  { title: '低（low）', value: 'low' },
  { title: '中（medium）', value: 'medium' },
  { title: '高（high）', value: 'high' },
  { title: '最高（max）', value: 'max' },
  { title: '极高（xhigh）', value: 'xhigh' },
]

const capabilityHint = computed(() => {
  const cap = capability.value
  if (!cap) {
    return '还没探测过。点「探测能力」会确认该模型用哪种参数能关掉思考并缓存复用；没探测结果前不会向请求里注入任何思考参数（避免网关报 400）。'
  }
  const parts: string[] = []
  if (cap.thinking_style && cap.thinking_style !== 'none') parts.push(`思考参数：${cap.thinking_style}`)
  if (cap.true_off === true) parts.push('可完全关闭')
  else if (cap.true_off === false) parts.push('无法完全关闭（只能降低）')
  if (cap.default_thinking === true) parts.push('服务端默认会思考')
  else if (cap.default_thinking === false) parts.push('服务端默认不思考')
  if (cap.context_length) parts.push(`上下文 ${cap.context_length}`)
  if (cap.max_output_tokens) parts.push(`最大输出 ${cap.max_output_tokens}`)
  return parts.length ? parts.join(' · ') : (cap.message || '探测完成')
})

async function fetchModels() {
  modelsLoading.value = true
  try {
    const data = await api.get<any>('/api/assistant/models')
    availableModels.value = data?.models || []
    success(`已拉取 ${availableModels.value.length} 个模型`)
  } catch (e: any) {
    showError(e?.message || '拉取模型列表失败')
  } finally {
    modelsLoading.value = false
  }
}

async function probeCapability() {
  probeLoading.value = true
  try {
    // 用界面上当前填的值探测（还没保存也能测）
    const data = await api.post<any>('/api/assistant/probe', {
      base_url: assistantConfig.base_url,
      api_key: assistantConfig.api_key,
      model: assistantConfig.model,
      provider: assistantConfig.provider,
    })
    capability.value = data
    success(data?.message || '能力探测完成')
  } catch (e: any) {
    showError(e?.message || '能力探测失败')
  } finally {
    probeLoading.value = false
  }
}

async function fetchCapability() {
  try {
    const data = await apiFetch<any>('/api/assistant/capabilities')
    capability.value = data?.cached || null
  } catch {
    // 非关键
  }
}

async function saveDynamicTools() {
  try {
    await api.post('/api/assistant/config', { enable_dynamic_tools: assistantConfig.enable_dynamic_tools })
    success(assistantConfig.enable_dynamic_tools ? '已开启动态工具选择（按意图挑选工具）' : '已切换为全量工具模式（所有工具提供给模型）')
  } catch (e: any) {
    showError(e?.message || '保存失败')
  }
}

// Telegram Bot 配置
const telegramConfig = reactive({
  enabled: false,
  allowedChats: '',
})

// --- 工具 ---
const tools = ref<any[]>([])
const toolsLoading = ref(false)
const toolSearchQuery = ref('')

// --- 技能 ---
const skills = ref<any[]>([])
const skillsLoading = ref(false)
const skillSearchQuery = ref('')
const expandedSkillId = ref<string | null>(null)
const skillDetail = ref<any>(null)
const skillDetailLoading = ref(false)

// --- 对话 ---
const chatPanelRef = ref<InstanceType<typeof AiChatPanel> | null>(null)

async function useSkillInChat(skill: { id: string; name?: string }) {
  activeTab.value = 'chat'
  // v-window 切换带过渡，等面板挂载好再注入技能（最多重试 ~0.5s）
  for (let i = 0; i < 10; i++) {
    await nextTick()
    if (chatPanelRef.value) break
    await new Promise(r => setTimeout(r, 50))
  }
  chatPanelRef.value?.useSkillInChat(skill)
}

// --- 工具测试 ---
const toolTestDialog = reactive<{
  open: boolean
  tool: any
  values: Record<string, string>
  loading: boolean
  result: any
  error: string
}>({
  open: false,
  tool: null,
  values: {},
  loading: false,
  result: null,
  error: '',
})

function openToolTest(tool: any) {
  toolTestDialog.tool = tool
  toolTestDialog.values = {}
  toolTestDialog.result = null
  toolTestDialog.error = ''
  toolTestDialog.open = true
}

async function runToolTest() {
  const tool = toolTestDialog.tool
  if (!tool) return
  const args: Record<string, unknown> = {}
  for (const p of tool.parameters || []) {
    const raw = (toolTestDialog.values[p.name] ?? '').trim()
    if (!raw) {
      if (p.required) {
        toolTestDialog.error = `参数 ${p.name} 为必填项`
        return
      }
      continue
    }
    if (p.type === 'number' || p.type === 'integer' || p.type === 'float') {
      const n = Number(raw)
      if (Number.isNaN(n)) {
        toolTestDialog.error = `参数 ${p.name} 需要数字`
        return
      }
      args[p.name] = n
    } else if (p.type === 'boolean') {
      args[p.name] = ['true', '1', 'yes', '是'].includes(raw.toLowerCase())
    } else if (p.type === 'array' || p.type === 'object') {
      try {
        args[p.name] = JSON.parse(raw)
      } catch {
        toolTestDialog.error = `参数 ${p.name} 需要 JSON 格式`
        return
      }
    } else {
      args[p.name] = raw
    }
  }
  toolTestDialog.loading = true
  toolTestDialog.error = ''
  try {
    toolTestDialog.result = await api.post(`/api/assistant/tools/${tool.name}/execute`, { arguments: args })
  } catch (e: any) {
    toolTestDialog.error = e?.message || '执行失败'
  } finally {
    toolTestDialog.loading = false
  }
}

function formatToolResult(result: any): string {
  try {
    return JSON.stringify(result, null, 2)
  } catch {
    return String(result)
  }
}

const PROVIDER_OPTIONS = [
  { title: 'Ollama (本地)', value: 'ollama' },
  { title: 'OpenAI / 兼容接口', value: 'openai' },
]

// --- 配置 ---
async function fetchConfig() {
  configLoading.value = true
  try {
    const data = await apiFetch('/api/assistant/config')
    if (data) {
      Object.assign(assistantConfig, data)
    }
  } catch {
    // 配置加载失败不阻塞
  } finally {
    configLoading.value = false
  }
}

async function saveConfig() {
  saveLoading.value = true
  try {
    await api.post('/api/assistant/config', assistantConfig)
    success('AI 配置已保存')
  } catch (e: any) {
    showError(e?.message || '保存失败')
  } finally {
    saveLoading.value = false
  }
}

async function saveUseTools() {
  try {
    await api.post('/api/assistant/config', { use_tools: assistantConfig.use_tools })
    success(assistantConfig.use_tools ? '已允许 AI 调用工具执行操作（全局生效，含 Telegram 默认值）' : '已切换为仅聊天模式：AI 无法执行操作，但响应更快')
  } catch {
    // 非关键
  }
}

// --- Telegram Bot ---
async function fetchTelegramConfig() {
  try {
    const data = await configApi.getConfig()
    if (data) {
      telegramConfig.enabled = data.telegram_bot_enabled || false
      const chats = data.telegram_allowed_chats || []
      telegramConfig.allowedChats = Array.isArray(chats) ? chats.join(',') : ''
    }
  } catch {
    // 非关键
  }
}

async function saveTelegramConfig() {
  try {
    const allowedChats = telegramConfig.allowedChats
      .split(',')
      .map(s => s.trim())
      .filter(Boolean)

    await configApi.saveConfig({
      telegram_bot_enabled: telegramConfig.enabled,
      telegram_allowed_chats: allowedChats,
    })
    success('Telegram Bot 配置已保存，重启服务后生效')
  } catch (e: any) {
    showError(e?.message || '保存失败')
  }
}

// --- 工具列表 ---
async function fetchTools() {
  toolsLoading.value = true
  try {
    const data = await apiFetch('/api/assistant/tools')
    tools.value = Array.isArray(data) ? data : []
  } catch {
    tools.value = []
  } finally {
    toolsLoading.value = false
  }
}

const groupedTools = computed(() => {
  const groups: Record<string, any[]> = {}
  const query = toolSearchQuery.value.toLowerCase().trim()
  for (const tool of tools.value) {
    const cat = tool.category || 'general'
    if (query) {
      const matchName = tool.name.toLowerCase().includes(query)
      const matchDesc = (tool.description || '').toLowerCase().includes(query)
      const matchCat = cat.toLowerCase().includes(query)
      if (!matchName && !matchDesc && !matchCat) continue
    }
    if (!groups[cat]) groups[cat] = []
    groups[cat].push(tool)
  }
  return groups
})

// --- 技能 ---
async function fetchSkills() {
  skillsLoading.value = true
  try {
    const data = await apiFetch('/api/assistant/skills')
    skills.value = Array.isArray(data) ? data : []
  } catch {
    skills.value = []
  } finally {
    skillsLoading.value = false
  }
}

async function fetchSkillDetail(skillId: string) {
  skillDetailLoading.value = true
  try {
    const data = await apiFetch('/api/assistant/skills/' + skillId)
    skillDetail.value = data
  } catch {
    skillDetail.value = null
  } finally {
    skillDetailLoading.value = false
  }
}

async function toggleSkillExpand(skillId: string) {
  if (expandedSkillId.value === skillId) {
    expandedSkillId.value = null
    skillDetail.value = null
  } else {
    expandedSkillId.value = skillId
    skillDetail.value = null
    await fetchSkillDetail(skillId)
  }
}

async function toggleSkillEnabled(skill: any) {
  const newEnabled = !skill.enabled
  skill.enabled = newEnabled // 乐观更新
  try {
    await api.put('/api/assistant/skills/' + skill.id + '/enabled', { enabled: newEnabled })
    success('技能已' + (newEnabled ? '启用' : '禁用'))
  } catch (e: any) {
    skill.enabled = !newEnabled // 回滚
    showError(e?.message || '操作失败')
  }
}

async function reloadSkills() {
  skillsLoading.value = true
  try {
    const data: any = await apiFetch('/api/assistant/skills/reload', { method: 'POST' })
    success(data?.message || '重载完成')
    await fetchSkills()
  } catch (e: any) {
    showError(e?.message || '重载失败')
  } finally {
    skillsLoading.value = false
  }
}

const filteredSkills = computed(() => {
  const query = skillSearchQuery.value.toLowerCase().trim()
  if (!query) return skills.value
  return skills.value.filter(s => {
    return (s.name || '').toLowerCase().includes(query) ||
           (s.description || '').toLowerCase().includes(query) ||
           (s.id || '').toLowerCase().includes(query) ||
           (s.triggers || []).some((t: string) => t.toLowerCase().includes(query))
  })
})

// --- AI 介入测试 ---
async function runFallbackTest() {
  if (!fallbackFilename.value.trim() || fallbackLoading.value) return
  fallbackLoading.value = true
  fallbackResult.value = null
  try {
    const body: any = { filename: fallbackFilename.value.trim() }
    if (fallbackCurrentTitle.value.trim()) body.current_title = fallbackCurrentTitle.value.trim()
    if (fallbackCurrentEpisode.value) body.current_episode = fallbackCurrentEpisode.value
    body.show_thinking = fallbackShowThinking.value
    const data = await apiFetch<any>('/api/ai/fallback-test', { method: 'POST', body })
    fallbackResult.value = data
    if (data.status === 'success') {
      success('AI 推断成功')
    }
  } catch (e: any) {
    fallbackResult.value = { status: 'error', message: e?.message || '请求失败' }
  } finally {
    fallbackLoading.value = false
  }
}

// ---------- AI 完整推断过程（后端返回的 trace 事件流） ----------
interface TraceEvent {
  type: string
  t_ms: number
  [key: string]: any
}

const TRACE_META: Record<string, { icon: string; color: string; title: string }> = {
  start: { icon: 'mdi-play-circle-outline', color: 'primary', title: '启动' },
  iteration: { icon: 'mdi-autorenew', color: 'info', title: '请求' },
  llm_response: { icon: 'mdi-message-text-outline', color: 'info', title: '模型响应' },
  tool_call: { icon: 'mdi-wrench-outline', color: 'warning', title: '调用工具' },
  tool_result: { icon: 'mdi-database-outline', color: 'success', title: '工具返回' },
  verify: { icon: 'mdi-shield-check-outline', color: 'success', title: '季号校验' },
  repair: { icon: 'mdi-alert-outline', color: 'warning', title: '要求重发 JSON' },
  retry: { icon: 'mdi-restart', color: 'warning', title: '重试' },
  budget: { icon: 'mdi-timer-off-outline', color: 'warning', title: '预算耗尽' },
  fallback: { icon: 'mdi-swap-horizontal', color: 'warning', title: '降级' },
  final: { icon: 'mdi-flag-checkered', color: 'success', title: '得出结论' },
  error: { icon: 'mdi-alert-circle-outline', color: 'error', title: '错误' },
}

function traceMeta(ev: TraceEvent) {
  return TRACE_META[ev.type] || { icon: 'mdi-circle-small', color: 'grey', title: ev.type }
}

function traceTitle(ev: TraceEvent): string {
  if (ev.type === 'iteration') return `第 ${ev.index}/${ev.max} 轮`
  if (ev.type === 'tool_call') return `调用 ${ev.name}`
  if (ev.type === 'tool_result') return `${ev.name} 返回`
  if (ev.type === 'llm_response') {
    if (ev.phase === 'final') return '收尾响应'
    if (ev.phase === 'repair') return '补发响应'
    return '模型响应'
  }
  if (ev.type === 'start') return ev.mode === 'agent' ? '启动 · agent 模式' : '启动 · oneshot 模式'
  if (ev.type === 'verify') return ev.ok ? '季号校验通过' : '季号校验未通过'
  if (ev.type === 'final') return `得出结论（${ev.source}）`
  return traceMeta(ev).title
}

function traceBody(ev: TraceEvent): string {
  switch (ev.type) {
    case 'start': {
      const lines: string[] = []
      if (ev.mode === 'agent') {
        lines.push(`模型: ${ev.model}`)
        lines.push(`接口: ${ev.endpoint}`)
        lines.push(`预算: ${ev.max_iterations} 轮 / ${ev.timeout_seconds}s`)
        lines.push(`思考参数: ${ev.thinking ? JSON.stringify(ev.thinking) : '未注入（关思考）'}`)
        lines.push(`工具: ${(ev.tools || []).join(' / ')}`)
      } else {
        lines.push(`模型: ${ev.model}`)
        lines.push(`接口: ${ev.endpoint}`)
        lines.push('模式: 一次性识别（不调用工具）')
      }
      lines.push('', '───── system prompt ─────', ev.system_prompt || '')
      lines.push('', '───── user message ─────', ev.user_message || '')
      return lines.join('\n')
    }
    case 'llm_response': {
      const lines: string[] = []
      if (ev.finish_reason) lines.push(`finish_reason: ${ev.finish_reason}`)
      if (ev.usage) lines.push(`usage: ${JSON.stringify(ev.usage)}`)
      if (ev.tool_calls) lines.push(`本轮工具调用数: ${ev.tool_calls}`)
      if (ev.reasoning) lines.push('', '───── 思考过程 ─────', ev.reasoning)
      lines.push('', '───── 正文 ─────', ev.content || '（无正文，只返回了工具调用）')
      return lines.join('\n')
    }
    case 'tool_call':
      return JSON.stringify(ev.arguments ?? {}, null, 2)
    case 'tool_result':
      return ev.result || '（空）'
    case 'verify':
      return ev.ok
        ? `第 ${ev.season} 季 / 第 ${ev.episode ?? '-'} 集 与 TMDB 第 ${ev.season} 季数据一致`
        : `未采信模型的季号：${ev.note}`
    case 'final':
      return JSON.stringify(ev.result ?? {}, null, 2)
    case 'budget':
      return `收尾原因: ${ev.reason}`
    case 'repair':
      return ev.raw || '（模型收尾输出不是 JSON）'
    case 'fallback':
    case 'error':
    case 'retry':
      return ev.message || ''
    default:
      return ''
  }
}

const traceEvents = computed<TraceEvent[]>(() => {
  const trace = fallbackResult.value?.trace
  return Array.isArray(trace) ? (trace as TraceEvent[]) : []
})

const traceTotalMs = computed<number>(() => {
  const trace = traceEvents.value
  if (!trace.length) return 0
  return Number(trace[trace.length - 1]?.t_ms ?? 0)
})

async function copyTrace() {
  const trace = fallbackResult.value?.trace
  if (!Array.isArray(trace) || !trace.length) return
  const text = JSON.stringify(trace, null, 2)
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text)
    } else {
      // 局域网 HTTP 下没有 clipboard API，退回 textarea + execCommand
      const ta = document.createElement('textarea')
      ta.value = text
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      document.body.removeChild(ta)
    }
    success('完整过程已复制为 JSON')
  } catch {
    showError('复制失败，请手动展开查看')
  }
}

function getConfidenceColor(conf: number): string {
  if (conf >= 0.8) return 'success'
  if (conf >= 0.5) return 'warning'
  return 'error'
}

function getMediaTypeIcon(type?: string): string {
  if (type === 'movie') return 'mdi-movie'
  if (type === 'tv') return 'mdi-television'
  return 'mdi-help-circle-outline'
}

function getMediaTypeLabel(type?: string): string {
  if (type === 'movie') return '电影 / 剧场版'
  if (type === 'tv') return '剧集 / 番剧'
  return '未知'
}

onMounted(() => {
  fetchConfig()
  fetchTelegramConfig()
  fetchSkills()
  fetchTools()
  fetchCapability()
})

// 注册动态顶栏 Tab
const { registerHeaderTab } = useDynamicHeaderTab()
registerHeaderTab({
  items: [
    { title: 'AI 对话', icon: 'mdi-chat-outline', tab: 'chat' },
    { title: '工具列表', icon: 'mdi-toolbox-outline', tab: 'tools' },
    { title: '技能管理', icon: 'mdi-lightning-bolt-outline', tab: 'skills' },
    { title: '助手配置', icon: 'mdi-cog-outline', tab: 'config' },
    { title: 'AI 介入测试', icon: 'mdi-robot-excited-outline', tab: 'fallback-test' },
    { title: 'Telegram Bot', icon: 'mdi-send-circle-outline', tab: 'telegram' },
  ],
  modelValue: activeTab,
})
</script>

<template>
  <v-container fluid class="pa-4 pa-md-6">
    <v-window v-model="activeTab">
      <!-- AI 对话 -->
      <v-window-item value="chat">
        <AiChatPanel ref="chatPanelRef" />
      </v-window-item>

      <!-- 工具列表 -->
      <v-window-item value="tools">
        <v-card class="glass-card">
          <SectionHeader card-title icon="mdi-toolbox-outline">
            可用工具 ({{ tools.length }})
          </SectionHeader>
          <div class="pa-4 pb-2 d-flex justify-end">
            <v-text-field
              v-model="toolSearchQuery"
              placeholder="搜索工具名称或描述..."
              density="compact"
              variant="outlined"
              hide-details
              prepend-inner-icon="mdi-magnify"
              class="tool-search-field"
            />
          </div>
          <v-divider />

          <v-card-text class="pa-4">
            <v-progress-linear v-if="toolsLoading" indeterminate color="primary" class="mb-3" />

            <template v-else-if="Object.keys(groupedTools).length > 0">
              <div v-for="(toolList, category) in groupedTools" :key="category" class="mb-4">
                <div class="text-subtitle-2 font-weight-bold mb-2">
                  {{ category }} ({{ toolList.length }})
                </div>
                <v-card v-for="tool in toolList" :key="tool.name" class="glass-card tool-card mb-2" variant="flat">
                  <div class="d-flex align-center justify-space-between mb-1">
                    <span class="font-mono font-weight-bold text-body-2">{{ tool.name }}</span>
                    <div class="d-flex align-center ga-2">
                      <v-chip size="x-small" variant="tonal" :color="tool.parameters?.length ? 'primary' : 'default'">
                        {{ tool.parameters?.length || 0 }} 参数
                      </v-chip>
                      <v-btn
                        size="x-small"
                        variant="tonal"
                        color="primary"
                        prepend-icon="mdi-play-outline"
                        @click="openToolTest(tool)"
                      >测试</v-btn>
                    </div>
                  </div>
                  <div class="text-body-2 text-medium-emphasis">{{ tool.description }}</div>
                  <div v-if="tool.parameters?.length" class="mt-2">
                    <div v-for="p in tool.parameters" :key="p.name" class="d-flex align-center ga-2 text-caption mb-1">
                      <v-chip size="x-small" :color="p.required ? 'primary' : 'default'" variant="flat">
                        {{ p.name }}<span v-if="p.required">*</span>
                      </v-chip>
                      <span class="font-mono text-primary tool-param-type">{{ p.type }}</span>
                      <span class="text-medium-emphasis">{{ p.description }}</span>
                    </div>
                  </div>
                </v-card>
              </div>
            </template>

            <div v-else class="empty-state">
              <v-icon size="48" color="primary" class="mb-3">mdi-toolbox-outline</v-icon>
              <div class="text-body-1">{{ toolSearchQuery ? '未找到匹配的工具' : '暂无工具' }}</div>
            </div>
          </v-card-text>
        </v-card>
      </v-window-item>

      <!-- 技能管理 -->
      <v-window-item value="skills">
        <v-card class="glass-card">
          <SectionHeader card-title icon="mdi-lightning-bolt-outline">
            可用技能 ({{ skills.length }})
          </SectionHeader>
          <div class="pa-4 pb-2 d-flex align-center justify-end ga-2">
            <v-text-field
              v-model="skillSearchQuery"
              placeholder="搜索技能..."
              density="compact"
              variant="outlined"
              hide-details
              prepend-inner-icon="mdi-magnify"
              class="skill-search-field"
            />
            <v-btn
              size="small"
              variant="tonal"
              color="primary"
              prepend-icon="mdi-refresh"
              :loading="skillsLoading"
              @click="reloadSkills"
            >重载</v-btn>
          </div>
          <v-divider />

          <v-card-text class="pa-4">
            <v-progress-linear v-if="skillsLoading" indeterminate color="primary" class="mb-3" />

            <template v-else-if="filteredSkills.length > 0">
              <v-card v-for="skill in filteredSkills" :key="skill.id" class="glass-card skill-card mb-3">
                <!-- 标题行 -->
                <div class="manage-card__header">
                  <div class="d-flex align-center ga-3 manage-card__title">
                    <v-icon color="primary">mdi-lightning-bolt-outline</v-icon>
                    <div class="d-flex flex-column">
                      <span class="text-subtitle-2 font-weight-bold" :class="{ 'text-medium-emphasis': !skill.enabled }">
                        {{ skill.name || skill.id }}
                      </span>
                      <span v-if="skill.description" class="text-caption text-medium-emphasis manage-card__desc">{{ skill.description }}</span>
                    </div>
                  </div>
                  <div class="d-flex align-center ga-2 manage-card__badge">
                    <v-chip v-if="skill.version" size="x-small" variant="tonal">v{{ skill.version }}</v-chip>
                    <v-chip v-if="skill.tools_needed?.length" size="x-small" variant="tonal" color="primary">
                      {{ skill.tools_needed.length }} 工具
                    </v-chip>
                    <v-switch
                      :model-value="skill.enabled"
                      density="compact"
                      hide-details
                      color="primary"
                      @update:model-value="toggleSkillEnabled(skill)"
                    />
                  </div>
                </div>

                <!-- 标签区 -->
                <div v-if="skill.triggers?.length || skill.tools_needed?.length" class="manage-card__body">
                  <div v-if="skill.triggers?.length" class="manage-card__tags">
                    <span class="text-caption text-medium-emphasis">触发词：</span>
                    <v-chip v-for="t in skill.triggers" :key="t" size="x-small" variant="tonal" color="info">{{ t }}</v-chip>
                  </div>
                  <div v-if="skill.tools_needed?.length" class="manage-card__tags">
                    <span class="text-caption text-medium-emphasis">关联工具：</span>
                    <v-chip v-for="t in skill.tools_needed" :key="t" size="x-small" variant="tonal" color="success">{{ t }}</v-chip>
                  </div>
                </div>

                <!-- 操作区 -->
                <v-card-actions class="manage-card__actions">
                  <v-btn
                    size="small"
                    variant="text"
                    color="primary"
                    :prepend-icon="expandedSkillId === skill.id ? 'mdi-chevron-up' : 'mdi-chevron-down'"
                    @click="toggleSkillExpand(skill.id)"
                  >
                    {{ expandedSkillId === skill.id ? '收起详情' : '查看详情' }}
                  </v-btn>
                  <v-spacer />
                  <v-btn
                    size="small"
                    variant="tonal"
                    color="info"
                    prepend-icon="mdi-chat-plus-outline"
                    @click="useSkillInChat(skill)"
                  >在对话中使用</v-btn>
                </v-card-actions>

                <!-- 展开详情 -->
                <v-expand-transition>
                  <div v-show="expandedSkillId === skill.id">
                    <v-divider />
                    <v-card-text class="pa-4">
                      <div v-if="skillDetailLoading" class="text-center pa-4">
                        <v-progress-circular indeterminate size="24" color="primary" />
                      </div>
                      <div v-else-if="skillDetail && skillDetail.id === skill.id">
                        <div class="text-caption text-medium-emphasis mb-2">
                          路径：<code>{{ skillDetail.path }}</code>
                        </div>
                        <v-divider class="mb-3" />
                        <div class="markdown-body skill-markdown" v-html="renderMarkdown(skillDetail.content || '')"></div>
                      </div>
                      <div v-else class="text-caption text-medium-emphasis">加载失败</div>
                    </v-card-text>
                  </div>
                </v-expand-transition>
              </v-card>
            </template>

            <div v-else class="empty-state">
              <v-icon size="48" color="primary" class="mb-3">mdi-lightning-bolt-outline</v-icon>
              <div class="text-body-1">{{ skillSearchQuery ? '未找到匹配的技能' : '暂无技能' }}</div>
            </div>
          </v-card-text>
        </v-card>
      </v-window-item>

      <!-- 助手配置 -->
      <v-window-item value="config">
        <v-progress-linear v-if="configLoading" indeterminate color="primary" class="mb-3" />
        <div class="d-flex justify-end mb-4">
          <v-btn variant="tonal" color="primary" :loading="saveLoading" prepend-icon="mdi-content-save-outline" @click="saveConfig">
            保存全部修改
          </v-btn>
        </div>

        <!-- AI 模型配置 -->
        <v-card class="glass-card mb-4">
          <SectionHeader card-title icon="mdi-brain" title="AI 模型配置" />
          <v-divider />
          <v-card-text class="pa-4">
            <div class="text-body-2 font-weight-medium mb-2">模型提供商</div>
            <v-radio-group v-model="assistantConfig.provider" inline density="compact" class="mb-4" hide-details>
              <v-radio value="ollama" label="Ollama (本地)" />
              <v-radio value="openai" label="OpenAI / 兼容接口" />
            </v-radio-group>

            <v-text-field v-model="assistantConfig.base_url" label="API 地址" density="compact" class="mb-1" placeholder="如 http://localhost:11434" hide-details />
            <div class="text-caption text-medium-emphasis mb-3">Ollama 默认 http://localhost:11434，OpenAI 兼容接口填完整 v1 地址</div>

            <PasswordInput v-if="assistantConfig.provider === 'openai'" v-model="assistantConfig.api_key" label="API Key" density="compact" class="mb-3" hide-details />

            <div class="d-flex align-start ga-2">
              <v-combobox
                v-model="assistantConfig.model"
                :items="availableModelIds"
                label="模型名称"
                density="compact"
                hide-details
                class="flex-grow-1"
                placeholder="如 qwen2.5:7b 或 gpt-4o"
              />
              <v-btn
                size="small"
                variant="tonal"
                color="primary"
                prepend-icon="mdi-cloud-download-outline"
                :loading="modelsLoading"
                class="mt-1"
                @click="fetchModels"
              >拉取列表</v-btn>
            </div>
            <div class="text-caption text-medium-emphasis mt-1">
              可从 API 读取可用模型直接选（当前 {{ availableModels.length }} 个），避免手打模型名拼错
            </div>
          </v-card-text>
        </v-card>

        <!-- 推理参数 -->
        <v-card class="glass-card mb-4">
          <SectionHeader card-title icon="mdi-tune-vertical" title="推理参数（AI 对话）" />
          <v-divider />
          <v-card-text class="pa-4">
            <v-alert type="info" variant="tonal" density="compact" class="mb-4 text-caption">
              这里的参数只作用于 <strong>AI 对话</strong>（AI 助手聊天、Telegram Bot）。
              「AI 介入识别」不读这些值——它的温度固定 0.1、单轮输出上限固定 4096，由代码内置。
              唯一的关联是下面的「探测能力」：它探出的「关闭思考」参数会被 AI 介入复用来省 token，换模型后仍建议点一次。
            </v-alert>
            <div class="d-flex align-center ga-3 mb-4">
              <span class="text-body-2 text-medium-emphasis" style="min-width: 80px">温度</span>
              <v-slider v-model="assistantConfig.temperature" :min="0" :max="2" :step="0.1" hide-details thumb-label />
              <v-chip size="small" variant="tonal">{{ assistantConfig.temperature }}</v-chip>
            </div>

            <!-- 思考深度：按 provider 能力就近映射；具体用哪种参数风格由「探测能力」确定并缓存 -->
            <div class="d-flex align-center ga-2 mb-1">
              <v-select
                v-model="assistantConfig.thinking_level"
                :items="THINKING_LEVEL_OPTIONS"
                label="思考深度"
                density="compact"
                hide-details
                class="flex-grow-1"
              />
              <v-btn
                size="small"
                variant="tonal"
                color="primary"
                prepend-icon="mdi-radar"
                :loading="probeLoading"
                @click="probeCapability"
              >探测能力</v-btn>
            </div>
            <div class="text-caption text-medium-emphasis mb-3">{{ capabilityHint }}</div>

            <v-text-field v-model.number="assistantConfig.max_tokens" label="最大输出 Token 数 (K)" type="number" density="compact" class="mb-1" hide-details />
            <div class="text-caption text-medium-emphasis mb-3">
              发给模型的单轮输出上限，单位「千」（64 → 64000）。它只限制模型这一轮能写多长，不是会话记忆上限。
            </div>

            <div class="d-flex ga-3 mb-1">
              <v-text-field v-model.number="assistantConfig.max_history_messages" label="历史条数上限" type="number" density="compact" hide-details />
              <v-text-field v-model.number="assistantConfig.max_history_tokens" label="历史 Token 预算" type="number" density="compact" hide-details />
            </div>
            <div class="text-caption text-medium-emphasis mb-3">
              会话记忆的双上限：超出先把最旧消息压成摘要，再超就硬截断（Token 预算填 0 表示只按条数限制）
            </div>

            <v-text-field v-model.number="assistantConfig.max_iterations" label="最大迭代次数" type="number" density="compact" class="mb-4" hide-details />

            <v-divider class="mb-4" />

            <div class="d-flex align-center ga-3 mb-4">
              <v-switch v-model="assistantConfig.use_tools" density="compact" hide-details color="primary" @update:model-value="saveUseTools" />
              <div>
                <div class="text-body-2 font-weight-medium">允许 AI 操作（工具调用）</div>
                <div class="text-caption text-medium-emphasis">
                  开启：AI 可调用搜索、订阅、整理等工具执行实际操作；关闭：仅能聊天问答。全局默认值，Telegram Bot 未单独设置时也使用它
                </div>
              </div>
            </div>

            <div class="d-flex align-center ga-3 mb-4">
              <v-switch v-model="assistantConfig.enable_dynamic_tools" density="compact" hide-details color="primary" @update:model-value="saveDynamicTools" />
              <div>
                <div class="text-body-2 font-weight-medium">动态工具选择</div>
                <div class="text-caption text-medium-emphasis">
                  开启：按消息内容自动挑选相关工具（省 token，极少数场景可能漏选）；关闭：把全部工具提供给模型（更稳，但更耗 token）
                </div>
              </div>
            </div>

          </v-card-text>
        </v-card>

        <!-- AI 介入识别（识别链路专用，与上方 AI 对话配置无关） -->
        <v-card class="glass-card mb-4">
          <SectionHeader card-title icon="mdi-robot-outline" title="AI 介入识别" />
          <v-divider />
          <v-card-text class="pa-4">
            <v-alert type="info" variant="tonal" density="compact" class="mb-4 text-caption">
              这一组开关作用于<strong>识别链路</strong>，与上面的 AI 对话配置互不影响。修改后点页面右上角「保存全部修改」生效。
            </v-alert>

            <div class="d-flex align-center ga-3 mb-4">
              <v-switch v-model="assistantConfig.ai_fallback_enabled" density="compact" hide-details color="primary" />
              <div>
                <div class="text-body-2 font-weight-medium">AI 智能介入（全局兜底）</div>
                <div class="text-caption text-medium-emphasis">
                  开启：常规识别全部失败后，让 AI 重新推断标题并再搜一次。特权规则命中 ai=1 时无需开启此项，会优先触发。
                </div>
              </div>
            </div>

            <div class="d-flex align-center ga-3 mb-4">
              <div style="min-width: 210px;">
                <v-select
                  v-model="assistantConfig.ai_mode"
                  :items="AI_MODE_OPTIONS"
                  item-title="title"
                  item-value="value"
                  density="compact"
                  hide-details
                  variant="outlined"
                />
              </div>
              <div>
                <div class="text-body-2 font-weight-medium">介入识别方式</div>
                <div class="text-caption text-medium-emphasis">
                  一次性识别：直接让模型猜标题，1 次调用，快但只能靠记忆；agent 模式：多轮调用工具（查离线库 / 搜 TMDB / 核实季集）再下结论，更准但每个文件多花几秒
                </div>
              </div>
            </div>

            <div class="d-flex align-center ga-3">
              <v-switch v-model="assistantConfig.ai_result_skip_memory" density="compact" hide-details color="primary" />
              <div>
                <div class="text-body-2 font-weight-medium">AI 识别结果不写入智能记忆</div>
                <div class="text-caption text-medium-emphasis">
                  开启：AI 介入（含特权规则 ai=1 触发）识别成功的文件不记入智能记忆，避免后续集数被记忆短路、错失 AI 集数裁决；代价是同一部剧每集都会调用一次 AI
                </div>
              </div>
            </div>
          </v-card-text>
        </v-card>
      </v-window-item>

      <!-- AI 介入测试 -->
      <v-window-item value="fallback-test">
        <v-card class="glass-card mb-4">
          <SectionHeader card-title icon="mdi-robot-excited-outline" title="AI 智能介入测试" />
          <v-divider />
          <v-card-text class="pa-4">
            <div class="text-body-2 text-medium-emphasis mb-4">
              输入文件名，让 AI 推断真实标题。此功能与线上 AI 介入走同一个入口，因此受上面的「介入识别方式」影响：一次性识别只测模型推断能力；agent 模式会实际调用工具查 TMDB / 离线库并核实季集。
            </div>

            <!-- 输入区 -->
            <v-text-field
              v-model="fallbackFilename"
              placeholder="输入文件名，如 [LoliHouse] Spy x Family - 13 [1080p].mkv"
              density="comfortable"
              variant="outlined"
              hide-details
              class="mb-3"
              :loading="fallbackLoading"
              :disabled="fallbackLoading"
              prepend-inner-icon="mdi-file-search-outline"
              @keydown.enter="runFallbackTest"
            />

            <!-- 高级参数 -->
            <v-expansion-panels class="mb-3">
              <v-expansion-panel title="高级参数（可选）">
                <v-expansion-panel-text>
                  <v-text-field
                    v-model="fallbackCurrentTitle"
                    placeholder="当前解析出的标题（可选，辅助 AI 判断）"
                    density="compact"
                    variant="outlined"
                    hide-details
                    class="mb-3"
                  />
                  <v-text-field
                    v-model.number="fallbackCurrentEpisode"
                    placeholder="当前解析出的集数（可选）"
                    type="number"
                    density="compact"
                    variant="outlined"
                    hide-details
                  />
                </v-expansion-panel-text>
              </v-expansion-panel>
            </v-expansion-panels>

            <!-- 示例 -->
            <div class="d-flex align-center flex-wrap ga-2 mb-4">
              <span class="text-caption text-medium-emphasis">示例：</span>
              <v-chip
                v-for="(ex, i) in fallbackExamples"
                :key="i"
                size="x-small"
                variant="tonal"
                color="primary"
                @click="fallbackFilename = ex"
                style="cursor: pointer"
              >
                {{ ex.length > 30 ? ex.slice(0, 30) + '...' : ex }}
              </v-chip>
            </div>

            <!-- 过程可见性 -->
            <div class="d-flex align-center flex-wrap ga-4 mb-3">
              <div class="d-flex align-center ga-2">
                <v-switch v-model="fallbackShowThinking" density="compact" hide-details color="primary" />
                <div>
                  <div class="text-body-2">包含思考过程（仅本次测试）</div>
                  <div class="text-caption text-medium-emphasis">
                    线上识别固定「关思考」以省 token；勾上后本次测试不注入关闭参数，能看到模型的思考链（更慢）
                  </div>
                </div>
              </div>
            </div>

            <!-- 测试按钮 -->
            <div class="d-flex ga-2 mb-4">
              <v-btn
                variant="tonal" color="primary"
                prepend-icon="mdi-robot"
                :loading="fallbackLoading"
                :disabled="!fallbackFilename.trim()"
                @click="runFallbackTest"
              >
                发送给 AI
              </v-btn>
              <v-btn
                variant="tonal"
                prepend-icon="mdi-eraser"
                :disabled="fallbackLoading"
                @click="fallbackFilename = ''; fallbackCurrentTitle = ''; fallbackCurrentEpisode = null; fallbackResult = null"
              >
                清空
              </v-btn>
            </div>
          </v-card-text>
        </v-card>

        <!-- 结果展示 -->
        <v-progress-linear v-if="fallbackLoading" indeterminate color="primary" class="mb-4" />

        <v-card v-if="fallbackResult" class="glass-card">
          <v-card-title class="pa-4 pb-2 d-flex align-center justify-space-between">
            <div class="d-flex align-center ga-2">
              <v-icon
                :color="fallbackResult.status === 'success' ? 'success' : 'error'"
                size="24"
              >
                {{ fallbackResult.status === 'success' ? 'mdi-check-circle' : 'mdi-alert-circle' }}
              </v-icon>
              <span class="text-subtitle-1 font-weight-bold">
                {{ fallbackResult.status === 'success' ? 'AI 推断结果' : '测试失败' }}
              </span>
            </div>
            <v-chip v-if="fallbackResult.elapsed != null" size="small" variant="tonal" color="info">
              <v-icon start size="14">mdi-timer-outline</v-icon>
              {{ fallbackResult.elapsed }}s
            </v-chip>
          </v-card-title>
          <v-divider />

          <!-- 成功结果 -->
          <v-card-text v-if="fallbackResult.status === 'success'" class="pa-4">
            <!-- 核心信息卡片 -->
            <v-row class="mb-4">
              <v-col cols="12" sm="6" md="4">
                <div class="info-block">
                  <div class="info-block__label">🎯 真实标题</div>
                  <div class="info-block__value">{{ fallbackResult.result?.real_title || '-' }}</div>
                </div>
              </v-col>
              <v-col cols="12" sm="6" md="4">
                <div class="info-block">
                  <div class="info-block__label">📝 原名</div>
                  <div class="info-block__value">{{ fallbackResult.result?.original_name || '-' }}</div>
                </div>
              </v-col>
              <v-col cols="12" sm="6" md="4">
                <div class="info-block">
                  <div class="info-block__label">🇨🇳 中文名</div>
                  <div class="info-block__value">{{ fallbackResult.result?.chinese_name || '-' }}</div>
                </div>
              </v-col>
            </v-row>

            <!-- 媒体类型 & 置信度 & 季集信息 -->
            <v-row class="mb-4">
              <v-col cols="6" sm="3">
                <div class="d-flex align-center ga-2">
                  <v-icon size="20" color="primary">
                    {{ getMediaTypeIcon(fallbackResult.result?.media_type) }}
                  </v-icon>
                  <div>
                    <div class="text-caption text-medium-emphasis">媒体类型</div>
                    <div class="text-body-2 font-weight-medium">
                      {{ getMediaTypeLabel(fallbackResult.result?.media_type) }}
                    </div>
                  </div>
                </div>
              </v-col>
              <v-col cols="6" sm="3">
                <div class="d-flex align-center ga-2">
                  <v-icon size="20" color="primary">mdi-numeric</v-icon>
                  <div>
                    <div class="text-caption text-medium-emphasis">季号</div>
                    <div class="text-body-2 font-weight-medium">
                      {{ fallbackResult.result?.season != null ? 'S' + fallbackResult.result.season : '-' }}
                    </div>
                  </div>
                </div>
              </v-col>
              <v-col cols="6" sm="3">
                <div class="d-flex align-center ga-2">
                  <v-icon size="20" color="primary">mdi-play-box-outline</v-icon>
                  <div>
                    <div class="text-caption text-medium-emphasis">集数</div>
                    <div class="text-body-2 font-weight-medium">
                      {{ fallbackResult.result?.episode != null ? 'E' + fallbackResult.result.episode : '-' }}
                    </div>
                  </div>
                </div>
              </v-col>
              <v-col cols="6" sm="3">
                <div class="d-flex align-center ga-2">
                  <v-icon size="20" :color="getConfidenceColor(fallbackResult.result?.confidence || 0)">
                    mdi-gauge
                  </v-icon>
                  <div>
                    <div class="text-caption text-medium-emphasis">置信度</div>
                    <v-chip
                      size="x-small"
                      :color="getConfidenceColor(fallbackResult.result?.confidence || 0)"
                      variant="tonal"
                    >
                      {{ ((fallbackResult.result?.confidence || 0) * 100).toFixed(0) }}%
                    </v-chip>
                  </div>
                </div>
              </v-col>
            </v-row>

            <!-- 备选标题 -->
            <div v-if="fallbackResult.result?.alternative_titles?.length" class="mb-4">
              <div class="text-caption text-medium-emphasis mb-2">📋 备选标题</div>
              <div class="d-flex flex-wrap ga-2">
                <v-chip
                  v-for="(alt, i) in fallbackResult.result.alternative_titles"
                  :key="i"
                  size="small"
                  variant="tonal"
                  color="info"
                >
                  {{ alt }}
                </v-chip>
              </div>
            </div>

            <!-- 搜索变体预览 -->
            <div class="mb-4">
              <div class="text-caption text-medium-emphasis mb-2">🔍 将用于搜索的标题顺序</div>
              <div class="d-flex flex-column ga-1">
                <div
                  v-for="(title, i) in [
                    fallbackResult.result?.original_name,
                    fallbackResult.result?.chinese_name,
                    fallbackResult.result?.real_title,
                    ...(fallbackResult.result?.alternative_titles || [])
                  ].filter(Boolean).filter((v, idx, arr) => arr.indexOf(v) === idx)"
                  :key="i"
                  class="d-flex align-center ga-2 pa-2 rounded"
                  style="background: rgba(var(--v-theme-surface-variant), 0.15)"
                >
                  <v-chip size="x-small" variant="flat" color="primary">{{ i + 1 }}</v-chip>
                  <span class="text-body-2 font-mono">{{ title }}</span>
                </div>
              </div>
            </div>

            <!-- 原始 JSON -->
            <details>
              <summary class="text-caption text-primary cursor-pointer mb-2">查看原始 JSON 响应</summary>
              <pre class="pa-3 rounded text-caption" style="background: rgba(0,0,0,0.06); overflow-x: auto; max-height: 300px;">{{ JSON.stringify(fallbackResult.result, null, 2) }}</pre>
            </details>
          </v-card-text>

          <!-- 错误信息 -->
          <v-card-text v-else class="pa-4">
            <v-alert type="error" variant="tonal" class="mb-3">
              {{ fallbackResult.message || '未知错误' }}
            </v-alert>

            <!-- 调试信息 -->
            <div v-if="fallbackResult.debug" class="mt-3">
              <div class="text-caption text-medium-emphasis mb-2">🔧 调试信息</div>
              <div class="d-flex flex-column ga-2">
                <div class="d-flex align-center ga-2">
                  <span class="text-body-2 text-medium-emphasis" style="min-width: 120px">AI 可用性</span>
                  <v-chip size="x-small" :color="fallbackResult.debug.is_available ? 'success' : 'error'" variant="tonal">
                    {{ fallbackResult.debug.is_available ? '✅ 可用' : '❌ 不可用' }}
                  </v-chip>
                </div>
                <div class="d-flex align-center ga-2">
                  <span class="text-body-2 text-medium-emphasis" style="min-width: 120px">介入开关</span>
                  <v-chip size="x-small" :color="fallbackResult.debug.is_fallback_enabled ? 'success' : 'default'" variant="tonal">
                    {{ fallbackResult.debug.is_fallback_enabled ? '已开启' : '未开启' }}
                  </v-chip>
                </div>
                <div class="d-flex align-center ga-2">
                  <span class="text-body-2 text-medium-emphasis" style="min-width: 120px">模型</span>
                  <code class="text-caption">{{ fallbackResult.debug.model || '-' }}</code>
                </div>
                <div class="d-flex align-center ga-2">
                  <span class="text-body-2 text-medium-emphasis" style="min-width: 120px">API 地址</span>
                  <code class="text-caption">{{ fallbackResult.debug.base_url || '-' }}</code>
                </div>
              </div>
            </div>
          </v-card-text>
        </v-card>

        <!-- AI 完整推断过程 -->
        <v-card v-if="traceEvents.length" class="glass-card mt-4">
          <v-card-title class="pa-4 pb-2 d-flex align-center flex-wrap ga-2">
            <v-icon size="22" color="primary">mdi-sitemap-outline</v-icon>
            <span class="text-subtitle-1 font-weight-bold">AI 完整推断过程</span>
            <v-chip size="x-small" variant="tonal" color="info">{{ traceEvents.length }} 步</v-chip>
            <v-chip size="x-small" variant="tonal">{{ traceTotalMs }}ms</v-chip>
            <v-chip
              v-if="fallbackResult?.debug?.ai_mode"
              size="x-small"
              variant="tonal"
              color="primary"
            >
              {{ fallbackResult.debug.ai_mode }}
            </v-chip>
            <v-spacer />
            <v-btn size="small" variant="text" prepend-icon="mdi-content-copy" @click="copyTrace">
              复制 JSON
            </v-btn>
          </v-card-title>
          <v-divider />
          <v-card-text class="pa-4">
            <div class="text-caption text-medium-emphasis mb-4">
              每一步都在这里：发给模型的提示词、模型每轮的响应（含用量与思考）、工具调用与返回、季号校验、最终结论。
            </div>

            <div
              v-for="(ev, i) in traceEvents"
              :key="i"
              class="d-flex ga-3 mb-3"
            >
              <!-- 时间轴 -->
              <div class="d-flex flex-column align-center" style="width: 24px; flex: 0 0 24px;">
                <v-icon :color="traceMeta(ev).color" size="18">{{ traceMeta(ev).icon }}</v-icon>
                <div
                  v-if="i < traceEvents.length - 1"
                  style="flex: 1; width: 2px; min-height: 12px; background: rgba(var(--v-theme-on-surface), 0.12); margin-top: 4px;"
                />
              </div>

              <!-- 内容 -->
              <div class="flex-grow-1" style="min-width: 0;">
                <div class="d-flex align-center flex-wrap ga-2">
                  <span class="text-body-2 font-weight-bold">{{ traceTitle(ev) }}</span>
                  <v-chip size="x-small" variant="text" color="info">+{{ ev.t_ms }}ms</v-chip>
                  <v-chip
                    v-if="ev.elapsed_ms != null"
                    size="x-small"
                    variant="tonal"
                    color="info"
                  >
                    {{ ev.elapsed_ms }}ms
                  </v-chip>
                  <v-chip v-if="ev.finish_reason" size="x-small" variant="tonal">
                    {{ ev.finish_reason }}
                  </v-chip>
                  <v-chip v-if="ev.usage?.total_tokens" size="x-small" variant="tonal" color="primary">
                    {{ ev.usage.total_tokens }} tokens
                  </v-chip>
                </div>

                <details v-if="traceBody(ev)" class="mt-1">
                  <summary class="text-caption text-primary cursor-pointer">展开内容</summary>
                  <pre
                    class="pa-3 rounded text-caption mt-2"
                    style="background: rgba(0,0,0,0.06); overflow-x: auto; max-height: 420px; white-space: pre-wrap; word-break: break-word;"
                  >{{ traceBody(ev) }}</pre>
                </details>
              </div>
            </div>
          </v-card-text>
        </v-card>

        <!-- 空状态 -->
        <v-card v-if="!fallbackResult && !fallbackLoading" class="glass-card">
          <v-card-text class="pa-8 text-center">
            <v-icon size="48" color="primary" class="mb-3">mdi-robot-outline</v-icon>
            <div class="text-body-1 text-medium-emphasis">输入文件名后点击「发送给 AI」开始测试</div>
          </v-card-text>
        </v-card>
      </v-window-item>

      <!-- Telegram Bot -->
      <v-window-item value="telegram">
        <v-card class="glass-card">
          <SectionHeader card-title icon="mdi-send-circle-outline" title="Telegram Bot" />
          <v-divider />
          <v-card-text class="pa-4">
            <div class="d-flex align-center ga-3 mb-4">
              <v-switch v-model="telegramConfig.enabled" density="compact" hide-details color="primary" />
              <div>
                <div class="text-body-2 font-weight-medium">启用 Bot 对话</div>
                <div class="text-caption text-medium-emphasis">通过 Telegram 与智能助手对话，远程控制番剧管理</div>
              </div>
            </div>

            <v-textarea
              v-model="telegramConfig.allowedChats"
              label="允许的 Chat ID"
              placeholder="输入 Chat ID，多个用逗号分隔，留空则不限制"
              density="compact"
              rows="3"
              hide-details
              class="mb-3"
              :disabled="!telegramConfig.enabled"
            />
            <div class="text-caption text-medium-emphasis">
              提示：配置保存后需重启服务才能生效。需要先在「系统设置 → 基础配置」中配置 Bot Token。
            </div>
          </v-card-text>
          <v-divider />
          <v-card-actions class="pa-4">
            <v-spacer />
            <v-btn variant="tonal" color="primary" prepend-icon="mdi-content-save-outline" @click="saveTelegramConfig">保存配置</v-btn>
          </v-card-actions>
        </v-card>
      </v-window-item>
    </v-window>

    <!-- 工具测试对话框 -->
    <v-dialog v-model="toolTestDialog.open" max-width="560" scrollable>
      <v-card class="glass-card">
        <DialogTitle icon="mdi-play-circle-outline" icon-color="primary" @close="toolTestDialog.open = false">
          <span class="font-mono text-body-1 font-weight-bold">{{ toolTestDialog.tool?.name }}</span>
        </DialogTitle>
        <v-divider />
        <v-card-text class="pa-4">
          <div class="text-body-2 text-medium-emphasis mb-4">{{ toolTestDialog.tool?.description }}</div>

          <template v-if="toolTestDialog.tool?.parameters?.length">
            <div v-for="p in toolTestDialog.tool.parameters" :key="p.name" class="mb-3">
              <div class="text-caption mb-1">
                <span class="font-mono text-primary">{{ p.name }}</span>
                <span class="text-medium-emphasis">
                  （{{ p.type }}{{ p.required ? '，必填' : '' }}）{{ p.description ? ' ' + p.description : '' }}
                </span>
              </div>
              <v-text-field
                v-model="toolTestDialog.values[p.name]"
                density="compact"
                variant="outlined"
                hide-details
                :placeholder="p.type === 'array' || p.type === 'object' ? 'JSON 格式' : p.required ? '必填' : '可选'"
              />
            </div>
          </template>
          <div v-else class="text-caption text-medium-emphasis mb-2">该工具无需参数，直接执行即可。</div>

          <v-alert v-if="toolTestDialog.error" density="compact" type="error" variant="tonal" class="mt-2">
            {{ toolTestDialog.error }}
          </v-alert>

          <div v-if="toolTestDialog.result !== null" class="mt-3">
            <div class="text-caption text-medium-emphasis mb-1">执行结果</div>
            <pre class="mono-box">{{ formatToolResult(toolTestDialog.result) }}</pre>
          </div>
        </v-card-text>
        <v-divider />
        <v-card-actions class="pa-4">
          <v-spacer />
          <v-btn variant="text" @click="toolTestDialog.open = false">关闭</v-btn>
          <v-btn variant="tonal" color="primary" prepend-icon="mdi-play" :loading="toolTestDialog.loading" @click="runToolTest">
            执行
          </v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>
  </v-container>
</template>

<!-- scoped 样式已统一为全局 .mono-box（styles/utilities.css） -->

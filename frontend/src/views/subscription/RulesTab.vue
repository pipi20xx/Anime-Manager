<script setup lang="ts">
/**
 * RulesTab — 下载规则
 *
 * 对标旧前端 Rules Tab:
 * - 规则卡片（含关键词、排除词、匹配模式、下载客户端、下载目录）
 * - 复制规则
 * - 下载记录弹窗
 * - 规则预览
 */
import { ref, onMounted } from 'vue'
import { subscriptionApi, clientsApi } from '@/api'
import { useNotification, useConfirm } from '@/composables'
import DownloadHistoryModal from './DownloadHistoryModal.vue'
import FolderBrowserModal from '@/views/organizer/FolderBrowserModal.vue'
import { EmptyState, DialogTitle, FieldConditionsFields, DraggableCardGrid } from '@/components/common'

defineOptions({ name: 'RulesTab' })

// ---------- 下载目录浏览选择 ----------
const showFolderBrowser = ref(false)
const openFolderBrowser = () => { showFolderBrowser.value = true }
const onFolderSelected = (path: string) => { ruleForm.value.save_path = path }

const { success, error: showError } = useNotification()
const { confirm } = useConfirm()

const rules = ref<any[]>([])
const feeds = ref<any[]>([])
const clients = ref<any[]>([])
const loading = ref(false)

// 规则编辑弹窗
const showRuleModal = ref(false)
const isNewRule = ref(false)
const ruleForm = ref<any>({})
const ruleSelectedFeedIds = ref<string[]>([])

// 规则预览弹窗
const showPreviewModal = ref(false)
const previewRuleData = ref<any>(null)
const previewItems = ref<any[]>([])
const previewLoading = ref(false)

// 下载记录弹窗
const showHistoryModal = ref(false)

const clientNameMap = ref<Record<string, string>>({})
const feedNameMap = ref<Record<string, string>>({})

async function fetchRules() {
  loading.value = true
  try {
    const [ruleData, feedData, clientData] = await Promise.all([
      subscriptionApi.getRules(),
      subscriptionApi.getFeeds(),
      clientsApi.getClients(),
    ])
    rules.value = ruleData || []
    feeds.value = feedData || []
    clients.value = clientData || []
    const cMap: Record<string, string> = {}
    clients.value.forEach(c => { cMap[c.id] = c.name })
    clientNameMap.value = cMap
    const fMap: Record<string, string> = {}
    feeds.value.forEach((f: any) => { fMap[String(f.id)] = f.title || f.url || `Feed #${f.id}` })
    feedNameMap.value = fMap
  } catch { showError('加载数据失败') }
  finally { loading.value = false }
}

/** 仅刷新订阅源列表，用于弹窗打开时确保数据最新 */
async function refreshFeeds() {
  try {
    const feedData = await subscriptionApi.getFeeds()
    feeds.value = feedData || []
    const fMap: Record<string, string> = {}
    feeds.value.forEach((f: any) => { fMap[String(f.id)] = f.title || f.url || `Feed #${f.id}` })
    feedNameMap.value = fMap
  } catch { /* 静默失败，保留旧数据 */ }
}

function getTargetFeedNames(targetFeeds: string | undefined | null): string {
  if (!targetFeeds) return '全部源'
  const ids = String(targetFeeds).split(',').filter(Boolean)
  if (ids.length === 0) return '全部源'
  const names = ids.map(id => feedNameMap.value[id] || `#${id}`)
  return names.join(', ')
}

// --- CRUD ---
async function openAddRule() {
  await refreshFeeds()
  isNewRule.value = true
  ruleForm.value = {
    name: '', enabled: true, must_contain: '', must_not_contain: '',
    use_regex: false, target_feeds: '', target_client_id: '', save_path: '',
    category: '', tags: '', paused: false,
    filter_res: '', filter_team: '', filter_source: '', filter_codec: '',
    filter_audio: '', filter_sub: '', filter_effect: '', filter_platform: '',
  }
  ruleSelectedFeedIds.value = []
  showRuleModal.value = true
}

async function openEditRule(rule: any) {
  await refreshFeeds()
  isNewRule.value = false
  ruleForm.value = { ...rule }
  if (rule.target_feeds) {
    ruleSelectedFeedIds.value = String(rule.target_feeds).split(',').filter(Boolean)
  } else {
    ruleSelectedFeedIds.value = []
  }
  showRuleModal.value = true
}

async function handleSaveRule() {
  const payload = { ...ruleForm.value }
  payload.target_feeds = ruleSelectedFeedIds.value.join(',')
  try {
    await subscriptionApi.saveRule(payload)
    success('规则已保存')
    showRuleModal.value = false
    fetchRules()
  } catch { showError('保存失败') }
}

/** 拖拽排序：本地即时生效；持久化与统一提示由 DraggableCardGrid 的 persist 完成 */
function onRuleSort(newList: any[]) {
  rules.value = newList
}

/** 持久化排序（供 DraggableCardGrid 调用；失败由组件统一提示） */
function persistRuleOrder(list: any[]) {
  const ids = list.map((r: any) => r.id).filter((id: any) => id != null)
  return subscriptionApi.reorderRules(ids)
}

async function duplicateRule(rule: any) {
  const newRule = { ...rule }
  delete newRule.id
  newRule.name = (newRule.name || '未命名') + ' (副本)'
  try {
    await subscriptionApi.saveRule(newRule)
    success('规则复制成功')
    fetchRules()
  } catch { showError('复制失败') }
}

async function deleteRule(rule: any) {
  const ok = await confirm({ title: '确认删除', content: `确定要删除规则「${rule.name}」吗？`, confirmColor: 'error' })
  if (!ok) return
  try { await subscriptionApi.deleteRule(rule.id); success('规则已删除'); fetchRules() }
  catch { showError('删除失败') }
}

async function previewRule(rule: any) {
  previewRuleData.value = rule
  showPreviewModal.value = true
  previewLoading.value = true
  try {
    const data = await subscriptionApi.previewRule(rule)
    previewItems.value = data?.items || data || []
  } catch { previewItems.value = [] }
  finally { previewLoading.value = false }
}

onMounted(fetchRules)

defineExpose({ fetchRules })
</script>

<template>
  <div>
    <!-- 操作栏 -->
    <div class="d-flex justify-end mb-4 ga-2 flex-wrap">
      <v-btn variant="tonal" size="small" color="info" prepend-icon="mdi-history" @click="showHistoryModal = true">下载记录</v-btn>
      <v-btn variant="tonal" color="primary" size="small" prepend-icon="mdi-plus" @click="openAddRule">创建新规则</v-btn>
    </div>

    <v-skeleton-loader v-if="loading" type="card@3" />

    <DraggableCardGrid v-else-if="rules.length > 0" :items="rules" item-key="id" :persist="persistRuleOrder" @sort="onRuleSort">
      <template #default="{ item: rule, index, draggingIndex }">
        <v-card class="glass-card manage-card cursor-pointer" :class="{ 'hover-lift': draggingIndex === -1 }" @click="draggingIndex === -1 && openEditRule(rule)">
          <!-- 标题行 -->
          <div class="manage-card__header">
            <div class="d-flex align-center ga-2 manage-card__title">
              <span class="text-body-2 text-medium-emphasis">#{{ index + 1 }}</span>
              <span class="text-truncate">{{ rule.name || '未命名规则' }}</span>
            </div>
            <v-chip size="x-small" :color="rule.enabled !== false ? 'success' : 'error'" variant="tonal" class="manage-card__badge">
              {{ rule.enabled !== false ? '生效中' : '未启用' }}
            </v-chip>
          </div>

          <!-- 信息区 -->
          <div class="manage-card__body">
            <div class="manage-card__info">
              <span class="manage-card__info-label">包含</span>
              <span class="manage-card__info-value" :title="rule.must_contain">{{ rule.must_contain || '无' }}</span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">排除</span>
              <span class="manage-card__info-value" :title="rule.must_not_contain">{{ rule.must_not_contain || '无' }}</span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">模式</span>
              <span class="manage-card__info-value">{{ rule.use_regex ? '正则' : '普通' }}</span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">客户端</span>
              <span class="manage-card__info-value">{{ clientNameMap[rule.target_client_id] || '默认' }}</span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">目录</span>
              <span class="manage-card__info-value" :title="rule.save_path">{{ rule.save_path || '默认' }}</span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">订阅源</span>
              <span class="manage-card__info-value" :title="getTargetFeedNames(rule.target_feeds)">{{ getTargetFeedNames(rule.target_feeds) }}</span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">分类</span>
              <span class="manage-card__info-value" :title="rule.category">{{ rule.category || '无' }}</span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">标签</span>
              <span class="manage-card__info-value" :title="rule.tags">{{ rule.tags || '无' }}</span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">下载方式</span>
              <span class="manage-card__info-value">{{ rule.paused ? '添加后暂停' : '自动开始' }}</span>
            </div>
          </div>

          <v-divider />
          <v-card-actions class="manage-card__actions">
            <v-spacer />
            <v-btn size="small" variant="tonal" color="info" prepend-icon="mdi-eye-outline" @click.stop="previewRule(rule)">预览</v-btn>
            <v-btn size="small" variant="tonal" color="info" prepend-icon="mdi-content-copy" @click.stop="duplicateRule(rule)">复制</v-btn>
            <v-btn size="small" variant="tonal" color="error" prepend-icon="mdi-delete-outline" @click.stop="deleteRule(rule)">删除</v-btn>
          </v-card-actions>
        </v-card>
      </template>
    </DraggableCardGrid>

    <EmptyState v-else icon="mdi-filter-outline" title="暂无规则" description="点击&quot;创建规则&quot;开始" />

    <!-- 规则编辑弹窗 -->
    <v-dialog v-model="showRuleModal" max-width="640" scrollable>
      <v-card class="glass-card">
        <DialogTitle icon="mdi-filter-outline" :title="isNewRule ? '创建匹配规则' : '编辑匹配规则'" @close="showRuleModal = false" />
        <v-divider />
        <v-card-text class="pa-4">
          <v-text-field v-model="ruleForm.name" label="规则名称" variant="outlined" density="compact" class="mb-3" />
          <div class="d-flex align-center ga-3 mb-3">
            <span class="text-body-2 font-weight-medium">匹配模式:</span>
            <v-switch v-model="ruleForm.use_regex" color="primary" density="compact" hide-details :label="ruleForm.use_regex ? '正则表达式' : '普通关键词'" />
          </div>
          <v-textarea v-model="ruleForm.must_contain" label="包含关键词" placeholder="普通模式: 空格=且, |=或" variant="outlined" density="compact" rows="2" auto-grow class="mb-3" />
          <v-text-field v-model="ruleForm.must_not_contain" label="排除关键词" placeholder="用 | 分隔" variant="outlined" density="compact" class="mb-3" />

          <!-- 匹配条件（识别字段，标题由共用组件渲染） -->
          <FieldConditionsFields :form="ruleForm" class="mb-3" />
          <v-select v-model="ruleSelectedFeedIds" label="监控订阅源" placeholder="留空则监控所有" :items="feeds.map(f => ({ title: f.title || f.url, value: String(f.id) }))" multiple chips clearable variant="outlined" density="compact" class="mb-3" />
          <v-select v-model="ruleForm.target_client_id" label="下载客户端" placeholder="留空则使用默认客户端" :items="clients.map(c => ({ title: c.name, value: c.id }))" clearable variant="outlined" density="compact" class="mb-3" />
          <v-text-field
            v-model="ruleForm.save_path"
            label="下载目录"
            placeholder="留空则使用客户端默认路径"
            variant="outlined"
            density="compact"
            class="mb-3"
            append-inner-icon="mdi-folder-open-outline"
            @click:append-inner="openFolderBrowser"
          />
          <v-row density="compact">
            <v-col cols="6"><v-text-field v-model="ruleForm.category" label="分类" placeholder="例如: Anime" variant="outlined" density="compact" /></v-col>
            <v-col cols="6"><v-text-field v-model="ruleForm.tags" label="标签" placeholder="例如: 追番, 1080p" variant="outlined" density="compact" /></v-col>
          </v-row>
          <!-- 命中后的行为（说明放在开关下方） -->
          <div class="mt-3">
            <v-switch v-model="ruleForm.paused" color="primary" density="compact" hide-details :label="ruleForm.paused ? '添加后暂停' : '自动开始'" />
            <div class="text-caption text-medium-emphasis">
              {{ ruleForm.paused
                ? '命中后只把种子加进下载客户端并保持暂停，需要你到客户端手动开始（适合先核对资源）。'
                : '命中后立即推送给下载客户端并开始下载，不再人工确认。' }}
            </div>
          </div>

          <!-- 规则状态 -->
          <div class="mt-3">
            <v-switch v-model="ruleForm.enabled" color="primary" density="compact" hide-details label="启用规则" />
            <div class="text-caption text-medium-emphasis">
              {{ ruleForm.enabled
                ? '生效中：每次 RSS 刷新都会用这条规则参与匹配，命中即按上面的下载设置推送。'
                : '未启用：配置会保留，但不参与匹配、也不会触发下载。' }}
            </div>
          </div>
        </v-card-text>
        <v-divider />
        <v-card-actions class="pa-4">
          <v-spacer />
          <v-btn variant="tonal" prepend-icon="mdi-close" @click="showRuleModal = false">取消</v-btn>
          <v-btn variant="tonal" color="primary" prepend-icon="mdi-content-save-outline" @click="handleSaveRule">保存规则</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>

    <!-- 规则预览弹窗 -->
    <v-dialog v-model="showPreviewModal" max-width="800" scrollable>
      <v-card class="glass-card">
        <DialogTitle icon="mdi-eye-outline" icon-color="primary" @close="showPreviewModal = false">
          规则预览 — {{ previewRuleData?.name }}
        </DialogTitle>
        <v-divider />
        <v-card-text class="pa-4">
          <v-skeleton-loader v-if="previewLoading" type="list-item@5" />
          <template v-else-if="previewItems.length > 0">
            <v-card v-for="item in previewItems" :key="item.guid || item.link || item.title" class="glass-card hover-lift pa-3 mb-2" variant="flat">
              <div class="text-body-2 font-weight-medium">{{ item.raw_title || item.title }}</div>
              <div v-if="item.description" class="text-caption text-medium-emphasis mt-1 text-truncate">{{ item.description }}</div>
            </v-card>
          </template>
          <div v-else class="text-center pa-6 text-medium-emphasis">未匹配到任何条目</div>
        </v-card-text>
        <v-divider />
        <v-card-actions class="pa-4">
          <v-spacer />
          <v-btn variant="tonal" prepend-icon="mdi-close" @click="showPreviewModal = false">关闭</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>

    <!-- 下载记录弹窗 -->
    <DownloadHistoryModal v-model:show="showHistoryModal" :feeds="feeds" />

    <!-- 下载目录浏览选择 -->
    <FolderBrowserModal
      v-model="showFolderBrowser"
      via="local"
      title="选择下载目录"
      @select="onFolderSelected"
    />
  </div>
</template>

<!-- .hover-lift / .kv-row / .kv-label / .kv-value 定义在 styles/utilities.css -->

<script setup lang="ts">
/**
 * RulesTab — 二级分类规则
 *
 * 对标旧前端 SecondaryRuleViewDesktop + ClassifierEditModal:
 * - 规则卡片列表 + 启用/禁用开关
 * - 编辑弹窗：匹配条件复用共用组件 ArchiveCriteriaFields（同「添加屏蔽条目 → 档案条件」）
 * - 导入导出、拖拽排序
 * - 卡片内容展示截断
 */
import { ref, reactive, onMounted, onActivated } from 'vue'
import { dataCenterApi } from '@/api'
import { userMappingApi } from '@/api/userMapping'
import { useNotification, useConfirm, downloadJson, useMappingCache, useDragSort } from '@/composables'
import { EmptyState, DialogTitle, ArchiveCriteriaFields, FieldConditionsFields } from '@/components/common'
import { SPEC_FIELD_LABELS, formatConditionValue, formatConditionValueWith } from '@/components/common/fieldConditions'

const { success, error: showError, warning } = useNotification()
const { confirm } = useConfirm()
const { mappingCache, fetchMappingCache, translateIds } = useMappingCache()

const rules = ref<any[]>([])
const rulesLoading = ref(false)

// 拖拽排序
const { dragIndex, dragOverIndex, onDragStart, onDragOver, onDragEnd } = useDragSort(rules, {
  onSort: async () => {
    try { await dataCenterApi.saveRules(rules.value) } catch (e) { showError('排序保存失败') }
  },
})
const showRuleEditModal = ref(false)
const isNewRule = ref(false)
const editingRuleIndex = ref(-1)
const ruleForm = reactive({
  id: undefined as number | undefined,
  name: '',
  target: 'all',
  enabled: true,
  criteria: {} as Record<string, any>,
})

// 匹配条件由共用组件维护：
// - 档案条件 ArchiveCriteriaFields（键同二级分类规则 criteria）
// - 识别解析匹配条件 FieldConditionsFields（8 个资源规格字段，键为字段名）
const specFields = ['resolution', 'team', 'source', 'video_encode', 'audio_encode', 'subtitle', 'video_effect', 'platform']
  .map(k => ({ key: k, field: k, label: SPEC_FIELD_LABELS[k] }))

function splitIds(ids: string | undefined): string[] {
  if (!ids) return []
  return ids.split(',').map((s: string) => s.trim()).filter(Boolean)
}

// ===== 补齐映射缓存缺失的公司/关键词 ID（两者按分页预取，未必覆盖规则里用到的 ID） =====
const ID_TRANSLATE_FIELDS = [
  { field: 'company_ids', map: 'companies' as const, type: 'company' },
  { field: 'keyword_ids', map: 'keywords' as const, type: 'keyword' },
]

async function resolveUnknownMappingIds() {
  await fetchMappingCache()
  for (const { field, map, type } of ID_TRANSLATE_FIELDS) {
    const cache = mappingCache.value[map] || (mappingCache.value[map] = {})
    const unknown = new Set<string>()
    for (const rule of rules.value) {
      for (const id of splitIds(rule.criteria?.[field])) {
        if (!cache[id]) unknown.add(id)
      }
    }
    if (!unknown.size) continue
    await Promise.allSettled([...unknown].map(async id => {
      try {
        const res = await userMappingApi.search({ type, q: id })
        const hit = (res as any[]).find(r => String(r.id) === id)
        if (hit?.name) cache[id] = hit.name
      } catch { /* 查不到时保留 ID 展示 */ }
    }))
  }
}

// ===== CRUD =====
async function fetchRules() {
  rulesLoading.value = true
  try {
    const res = await dataCenterApi.getRules()
    rules.value = Array.isArray(res) ? res : (res?.rules || res?.data || [])
    await resolveUnknownMappingIds()
  } catch (e) { showError('加载规则失败') }
  finally { rulesLoading.value = false }
}

function resetRuleForm() {
  ruleForm.id = undefined; ruleForm.name = ''; ruleForm.target = 'all'; ruleForm.enabled = true; ruleForm.criteria = {}
}

function openAddRule() {
  resetRuleForm(); isNewRule.value = true; editingRuleIndex.value = -1; showRuleEditModal.value = true
}

function openEditRule(index: number) {
  resetRuleForm(); isNewRule.value = false; editingRuleIndex.value = index
  const raw = rules.value[index]
  Object.assign(ruleForm, { id: raw.id, name: raw.name || '', target: raw.target || 'all', enabled: raw.enabled !== false, criteria: raw.criteria || {} })
  showRuleEditModal.value = true
}

const savingRule = ref(false)

async function handleSaveRule() {
  if (!ruleForm.name) { warning('请输入规则名称'); return }
  if (savingRule.value) return
  savingRule.value = true
  // 剔除空条件，避免残留 null/'' 的键被后端误当成"有约束"
  const criteria = Object.fromEntries(
    Object.entries(ruleForm.criteria || {}).filter(([, v]) => String(v ?? '').trim())
  )
  const ruleData = { ...ruleForm, criteria }
  if (isNewRule.value) rules.value.push(ruleData)
  else rules.value[editingRuleIndex.value] = ruleData
  try {
    await dataCenterApi.saveRules(rules.value)
    success('规则已保存'); showRuleEditModal.value = false; fetchRules()
  } catch (e) { showError('保存规则失败') } finally { savingRule.value = false }
}

async function deleteRule(index: number) {
  const rule = rules.value[index]
  const ok = await confirm({ title: '确认删除', content: `确定要删除规则 "${rule.name}" 吗？`, confirmColor: 'error' })
  if (!ok) return
  if (rule.id) { try { await dataCenterApi.deleteRule(rule.id); success('已删除') } catch (e) { showError('删除失败') } }
  rules.value.splice(index, 1)
}

async function toggleRuleEnabled(index: number) {
  rules.value[index].enabled = !rules.value[index].enabled
  try { await dataCenterApi.saveRules(rules.value) } catch (e) { showError('同步失败') }
}

async function exportRules() {
  try {
    const res = await dataCenterApi.exportRules()
    downloadJson(res, 'secondary_rules.json'); success('规则已导出')
  } catch (e) { showError('导出失败') }
}

async function importRules() {
  const input = document.createElement('input')
  input.type = 'file'; input.accept = '.json'
  input.onchange = async (e: Event) => {
    const file = (e.target as HTMLInputElement).files?.[0]
    if (!file) return
    try {
      const text = await file.text()
      const importData = JSON.parse(text)
      const arr = Array.isArray(importData) ? importData : (importData?.rules || [])
      await dataCenterApi.importRules(arr, 'append')
      success(`已导入 ${arr.length} 条规则`); fetchRules()
    } catch (e) { showError('导入失败') }
  }
  input.click()
}

// ===== 卡片展示 =====
const CRITERIA_FIELDS: { key: string; label: string; map?: 'genres' | 'companies' | 'keywords' | 'countries' | 'languages' }[] = [
  { key: 'genre_ids', label: '流派', map: 'genres' },
  { key: 'company_ids', label: '制作公司', map: 'companies' },
  { key: 'keyword_ids', label: '关键词', map: 'keywords' },
  { key: 'origin_country', label: '原始国家', map: 'countries' },
  { key: 'original_language', label: '原始语言', map: 'languages' },
  { key: 'title', label: '名称匹配' },
  { key: 'year', label: '年份/范围' },
]

// 识别解析匹配条件（资源规格字段），卡片展示与编辑弹窗共用同一套字段
const SPEC_CRITERIA_FIELDS = ['resolution', 'team', 'source', 'video_encode', 'audio_encode', 'subtitle', 'video_effect', 'platform']
  .map(k => ({ key: k, label: SPEC_FIELD_LABELS[k] }))

function getCriteriaLines(rule: any): { label: string; value: string; unrestricted: boolean }[] {
  const c = rule.criteria || {}
  const archiveLines = CRITERIA_FIELDS.map(({ key, label, map }) => {
    const raw = key === 'origin_country' ? (c.origin_country || c.country_codes) : c[key]
    const m = map
    const val = m ? formatConditionValueWith(raw, (s) => translateIds(s, m)) : formatConditionValue(raw)
    return { label, value: val || '不限制', unrestricted: !val }
  })
  const specLines = SPEC_CRITERIA_FIELDS.map(({ key, label }) => {
    const raw = c[key] || ''
    const val = formatConditionValue(raw)
    return { label, value: val || '不限制', unrestricted: !val }
  })
  return [...archiveLines, ...specLines]
}

const targetItems = [
  { title: '全部', value: 'all' },
  { title: '剧集', value: 'tv' },
  { title: '电影', value: 'movie' },
]

onMounted(async () => {
  await Promise.all([fetchRules(), fetchMappingCache()])
})
onActivated(() => { if (rules.value.length === 0) fetchRules() })

defineExpose({ fetchRules })
</script>

<template>
  <div class="d-flex justify-end mb-4 ga-2">
    <v-btn color="info" variant="tonal" prepend-icon="mdi-upload-outline" @click="importRules">导入规则</v-btn>
    <v-btn color="info" variant="tonal" prepend-icon="mdi-download-outline" @click="exportRules">导出规则</v-btn>
    <v-btn variant="tonal" color="primary" prepend-icon="mdi-plus" @click="openAddRule">添加规则</v-btn>
  </div>

  <v-skeleton-loader v-if="rulesLoading" type="card@3" />

  <v-row v-else-if="rules.length > 0">
    <v-col
      v-for="(rule, index) in rules"
      :key="rule.id || index"
      cols="12" sm="6" md="4"
      draggable="true"
      :class="{ 'drag-sorting': dragIndex === index, 'drag-over': dragOverIndex === index }"
      @dragstart="onDragStart(index, $event)"
      @dragover="onDragOver(index, $event)"
      @dragend="onDragEnd"
    >
      <v-card class="glass-card manage-card cursor-pointer" :class="{ 'hover-lift': dragIndex === -1 }" @click="dragIndex === -1 && openEditRule(index)">
        <!-- 标题行 -->
        <div class="manage-card__header">
          <div class="d-flex align-center ga-2 manage-card__title">
            <span class="text-body-2 text-medium-emphasis">#{{ index + 1 }}</span>
            <span class="text-truncate">{{ rule.name }}</span>
          </div>
          <v-switch
            :model-value="rule.enabled !== false"
            @update:model-value="toggleRuleEnabled(index)"
            density="compact"
            hide-details
            color="primary"
            size="small"
            class="manage-card__badge"
            @click.stop
          />
        </div>

        <!-- 信息区：档案条件 + 识别解析匹配条件，空值显示「不限制」 -->
        <div class="manage-card__body">
          <div class="manage-card__info" v-for="line in getCriteriaLines(rule)" :key="line.label">
            <span class="manage-card__info-label">{{ line.label }}</span>
            <span class="manage-card__info-value" :class="{ 'text-medium-emphasis': line.unrestricted }" :title="line.value">{{ line.value }}</span>
          </div>

          <div class="manage-card__tags">
            <v-chip size="x-small" variant="tonal" color="info">
              {{ rule.target === 'movie' ? '电影' : rule.target === 'tv' ? '剧集' : '全部' }}
            </v-chip>
          </div>
        </div>

        <v-divider />
        <v-card-actions class="manage-card__actions">
          <v-spacer />
          <v-btn size="small" variant="tonal" color="error" prepend-icon="mdi-delete-outline" @click.stop="deleteRule(index)">删除</v-btn>
        </v-card-actions>
      </v-card>
    </v-col>
  </v-row>

  <EmptyState v-else icon="mdi-tag-off-outline" title="暂无分类规则" description="添加规则来自动分类整理后的文件" />

  <!-- 规则编辑弹窗 -->
  <v-dialog v-model="showRuleEditModal" max-width="800" scrollable>
    <v-card class="glass-card">
<DialogTitle icon="mdi-tag-outline" icon-color="primary" :title="isNewRule ? '创建分类规则' : '编辑分类规则'" @close="showRuleEditModal = false" />
      <v-divider />
      <v-card-text class="pa-4">
        <!-- 基础设置 -->
        <div class="text-subtitle-2 font-weight-bold text-primary mb-2">基础设置</div>
        <v-text-field v-model="ruleForm.name" label="分类名称 (对应二级文件夹名)" variant="outlined" density="compact" class="mb-3" />
        <v-select v-model="ruleForm.target" label="适用对象" :items="targetItems" variant="outlined" density="compact" class="mb-3" />
        <v-switch v-model="ruleForm.enabled" label="启用" color="primary" density="compact" hide-details class="mb-3" />

        <v-divider class="my-3" />

        <!-- 档案条件统一由共用组件 ArchiveCriteriaFields 维护（标题由组件统一渲染） -->
        <ArchiveCriteriaFields v-model="ruleForm.criteria" allow-exclude />

        <!-- 识别解析匹配条件（资源规格字段，标题由组件统一渲染） -->
        <div class="mt-4">
          <FieldConditionsFields :form="ruleForm.criteria" :fields="specFields" />
        </div>
      </v-card-text>
      <v-divider />
      <v-card-actions class="pa-4">
        <v-spacer />
        <v-btn variant="tonal" prepend-icon="mdi-close" @click="showRuleEditModal = false">取消</v-btn>
        <v-btn variant="tonal" color="primary" prepend-icon="mdi-content-save-outline" :loading="savingRule" :disabled="savingRule" @click="handleSaveRule">保存规则</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<!-- .manage-card 基础样式在 styles/utilities.css；下方为本页私有的等高约束 -->
<style scoped>
/* 固定信息区高度 — 7 行固定，保证所有卡片高度一致 */
:deep(.manage-card__body) {
  min-height: 180px;
}
</style>

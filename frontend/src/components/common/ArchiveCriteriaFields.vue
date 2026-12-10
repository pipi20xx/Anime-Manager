<script setup lang="ts">
/**
 * ArchiveCriteriaFields — 作品档案级匹配条件编辑（全站唯一共用组件）
 *
 * 【单一来源】「档案条件（按作品 TMDB 档案匹配）」的编辑 UI 全部收口到本组件。
 * 当前引用方（改这里 = 全站同步生效，无需逐页改）：
 *   1. 数据中心 → 二级分类规则（RulesTab）
 *   2. 订阅 → 添加屏蔽条目（TmdbBlocklistModal）
 *   3. 数据中心 → 元数据资产筛选（MetadataTab）
 * 字段与措辞均由本组件统一维护：流派 / 制作公司 / 关键词 / 原始国家 / 原始语言 / 名称匹配 / 年份/范围。
 *
 * 匹配口径（与后端 TmdbFullClassifier._check_rule_match 一致）：
 * - 流派/公司/关键词/国家：逗号分隔多值，集合交集（任一命中）
 * - 语言：精确多值（任一命中）
 * - 名称匹配：作品标题子串，候选顺序 custom_title（锁定名）→ title（官方标题）→ original_title（原始标题），
 *             三者任一命中即可（忽略大小写，多词逗号任一命中）；不含别名 / 简介
 * - 年份/范围：如 2024 或 2020-2025（闭区间）
 *
 * allowExclude=true 时，整块分成「包含」「排除」两个分区（对应「必须包含 / 不能包含」两处），
 * 排除项以 '!' 前缀存储（与规格字段、后端 field_match 一致）。
 * 注意：元数据浏览（MetadataTab）走 SQL 过滤，未支持 '!' 前缀，故那里保持 allowExclude=false。
 *
 * modelValue 为逗号分隔字符串字典，键同后端 ARCHIVE_CONDITION_KEYS / 分类规则 criteria。
 */
import { ref, computed, watch, onMounted } from 'vue'
import { userMappingApi } from '@/api'
import { useMappingCache } from '@/composables/useDataCenter'

const props = withDefaults(defineProps<{
  modelValue?: Record<string, any> | null
  /** 是否在顶部显示标准标题（默认显示，保证三处措辞一致） */
  showTitle?: boolean
  /** 标题文案，默认即全站统一措辞 */
  title?: string
  /** 是否启用「排除」分区（默认关闭；档案条件后端判定需支持 '!' 前缀才可开启） */
  allowExclude?: boolean
}>(), {
  modelValue: () => ({}),
  showTitle: true,
  title: '档案条件（按作品 TMDB 档案匹配）',
  allowExclude: false,
})

const emit = defineEmits<{ (e: 'update:modelValue', v: Record<string, any>): void }>()

const { mappingCache, fetchMappingCache } = useMappingCache()

// 包含（主）选择
const selectedGenreIds = ref<string[]>([])
const selectedCompanyIds = ref<string[]>([])
const selectedKeywordIds = ref<string[]>([])
const selectedCountryCodes = ref<string[]>([])
const selectedLanguageCodes = ref<string[]>([])
const criteriaTitle = ref('')
const criteriaYear = ref('')

// 排除选择
const exGenreIds = ref<string[]>([])
const exCompanyIds = ref<string[]>([])
const exKeywordIds = ref<string[]>([])
const exCountryCodes = ref<string[]>([])
const exLanguageCodes = ref<string[]>([])
const exTitle = ref('')
const exYear = ref('')

// 预载国家/语言选项
const countryOptions = ref<any[]>([])
const languageOptions = ref<any[]>([])
// 远程搜索选项
const genreSearchOptions = ref<any[]>([])
const companySearchOptions = ref<any[]>([])
const keywordSearchOptions = ref<any[]>([])
const genreSearchLoading = ref(false)
const companySearchLoading = ref(false)
const keywordSearchLoading = ref(false)

/** 按逗号/中文逗号拆成去空白、去空的字符串数组 */
function splitTextList(v: any): string[] {
  return String(v ?? '').split(/[,，]/).map((s) => s.trim()).filter(Boolean)
}

/** 把逗号串拆成 (包含项, 排除项)；以 '!' 前缀标记排除项 */
function splitIncExc(v: any): { inc: string[]; exc: string[] } {
  const inc: string[] = []
  const exc: string[] = []
  for (const raw of String(v ?? '').split(/[,，]/)) {
    const t = raw.trim()
    if (!t) continue
    if (t.startsWith('!')) {
      const x = t.slice(1).trim()
      if (x) exc.push(x)
    } else {
      inc.push(t)
    }
  }
  return { inc, exc }
}

// 把已选中但不在选项里的 ID 用映射缓存补进选项，保证 chips 显示名称而非裸 ID
function withSelectedItems(items: any[], selected: string[], map: 'genres' | 'companies' | 'keywords' | 'countries' | 'languages'): any[] {
  const present = new Set(items.map(i => String(i.value)))
  const extra = selected
    .filter(id => !present.has(id))
    .map(id => ({ title: mappingCache.value[map]?.[id] || id, value: id }))
  return [...items, ...extra]
}

// 包含分区 items
const genreItems = computed(() => withSelectedItems(genreSearchOptions.value, selectedGenreIds.value, 'genres'))
const companyItems = computed(() => withSelectedItems(companySearchOptions.value, selectedCompanyIds.value, 'companies'))
const keywordItems = computed(() => withSelectedItems(keywordSearchOptions.value, selectedKeywordIds.value, 'keywords'))
const countryItems = computed(() => withSelectedItems(countryOptions.value, selectedCountryCodes.value, 'countries'))
const languageItems = computed(() => withSelectedItems(languageOptions.value, selectedLanguageCodes.value, 'languages'))
// 排除分区 items
const exGenreItems = computed(() => withSelectedItems(genreSearchOptions.value, exGenreIds.value, 'genres'))
const exCompanyItems = computed(() => withSelectedItems(companySearchOptions.value, exCompanyIds.value, 'companies'))
const exKeywordItems = computed(() => withSelectedItems(keywordSearchOptions.value, exKeywordIds.value, 'keywords'))
const exCountryItems = computed(() => withSelectedItems(countryOptions.value, exCountryCodes.value, 'countries'))
const exLanguageItems = computed(() => withSelectedItems(languageOptions.value, exLanguageCodes.value, 'languages'))

function joinIncExc(inc: string[], exc: string[]): string {
  return [...inc.filter(Boolean), ...exc.filter(Boolean).map((v) => '!' + v)].join(',')
}

function fieldsToCriteria(): Record<string, any> {
  const c: Record<string, any> = {}
  const put = (key: string, inc: string[], exc: string[]) => {
    const s = joinIncExc(inc, exc)
    if (s) c[key] = s
  }
  put('genre_ids', selectedGenreIds.value, exGenreIds.value)
  put('company_ids', selectedCompanyIds.value, exCompanyIds.value)
  put('keyword_ids', selectedKeywordIds.value, exKeywordIds.value)
  put('origin_country', selectedCountryCodes.value, exCountryCodes.value)
  put('original_language', selectedLanguageCodes.value, exLanguageCodes.value)
  put('title', splitTextList(criteriaTitle.value), splitTextList(exTitle.value))
  put('year', splitTextList(criteriaYear.value), splitTextList(exYear.value))
  return c
}

// 外部 → 内部（内容有变化才回填，避免与 emit 形成回环）
watch(() => props.modelValue, (c) => {
  const m: Record<string, any> = c || {}
  const g = splitIncExc(m.genre_ids)
  const co = splitIncExc(m.company_ids)
  const kw = splitIncExc(m.keyword_ids)
  const oc = splitIncExc(m.origin_country)
  const ol = splitIncExc(m.original_language)
  const ti = splitIncExc(m.title)
  const yr = splitIncExc(m.year)

  const nextSig = JSON.stringify([g, co, kw, oc, ol, ti, yr])
  const curSig = JSON.stringify([
    { inc: selectedGenreIds.value, exc: exGenreIds.value },
    { inc: selectedCompanyIds.value, exc: exCompanyIds.value },
    { inc: selectedKeywordIds.value, exc: exKeywordIds.value },
    { inc: selectedCountryCodes.value, exc: exCountryCodes.value },
    { inc: selectedLanguageCodes.value, exc: exLanguageCodes.value },
    { inc: splitTextList(criteriaTitle.value), exc: splitTextList(exTitle.value) },
    { inc: splitTextList(criteriaYear.value), exc: splitTextList(exYear.value) },
  ])
  if (nextSig === curSig) return

  selectedGenreIds.value = g.inc; exGenreIds.value = g.exc
  selectedCompanyIds.value = co.inc; exCompanyIds.value = co.exc
  selectedKeywordIds.value = kw.inc; exKeywordIds.value = kw.exc
  selectedCountryCodes.value = oc.inc; exCountryCodes.value = oc.exc
  selectedLanguageCodes.value = ol.inc; exLanguageCodes.value = ol.exc
  criteriaTitle.value = ti.inc.join(', '); exTitle.value = ti.exc.join(', ')
  criteriaYear.value = yr.inc.join(', '); exYear.value = yr.exc.join(', ')
}, { immediate: true, deep: true })

// 内部 → 外部
watch([
  selectedGenreIds, exGenreIds, selectedCompanyIds, exCompanyIds, selectedKeywordIds, exKeywordIds,
  selectedCountryCodes, exCountryCodes, selectedLanguageCodes, exLanguageCodes,
  criteriaTitle, exTitle, criteriaYear, exYear,
], () => emit('update:modelValue', fieldsToCriteria()), { deep: true })

onMounted(async () => {
  fetchMappingCache()
  // 预取各字段默认选项：点开即可直接下拉，无需先输入搜索
  remoteSearch('genre', '')
  remoteSearch('company', '')
  remoteSearch('keyword', '')
  try {
    const [countries, languages] = await Promise.all([
      userMappingApi.getCountries(),
      userMappingApi.getLanguages(),
    ])
    countryOptions.value = (countries as any[]).map((c: any) => ({
      title: `${c.name_zh || c.name_en || c.name} (${c.code || c.id})`,
      value: String(c.code || c.id),
    }))
    languageOptions.value = (languages as any[]).map((l: any) => ({
      title: `${l.name_zh || l.name_en || l.name} (${l.code || l.id})`,
      value: String(l.code || l.id).toLowerCase(),
    }))
  } catch { /* 选项加载失败时仍可手输 */ }
})

async function remoteSearch(type: 'genre' | 'company' | 'keyword', query: string) {
  const loadingRef = type === 'genre' ? genreSearchLoading : type === 'company' ? companySearchLoading : keywordSearchLoading
  const optionsRef = type === 'genre' ? genreSearchOptions : type === 'company' ? companySearchOptions : keywordSearchOptions
  loadingRef.value = true
  try {
    const data = await userMappingApi.search({ type, q: query || '' })
    optionsRef.value = (data as any[]).map((r: any) => ({
      title: `${r.name} (ID:${r.id})${r.source === '用户自定义' ? ' ★' : ''}`,
      value: String(r.id),
    }))
  } catch { optionsRef.value = [] }
  finally { loadingRef.value = false }
}
</script>

<template>
  <div v-if="showTitle" class="text-subtitle-2 font-weight-medium mb-2">{{ title }}</div>

  <!-- 仅包含（元数据筛选等不支持排除的场景） -->
  <template v-if="!allowExclude">
    <v-combobox
      v-model="selectedGenreIds"
      :items="genreItems"
      :return-object="false"
      no-filter
      label="流派"
      placeholder="搜索选择流派，或输入 ID 回车添加"
      variant="outlined"
      density="compact"
      multiple
      chips
      closable-chips
      clearable
      :loading="genreSearchLoading"
      @update:search="(q: string) => remoteSearch('genre', q)"
      @update:menu="(open: boolean) => { if (open && genreSearchOptions.length === 0) remoteSearch('genre', '') }"
      class="mb-3"
    />
    <v-combobox
      v-model="selectedCompanyIds"
      :items="companyItems"
      :return-object="false"
      no-filter
      label="制作公司"
      placeholder="搜索选择公司，或输入 ID 回车添加"
      variant="outlined"
      density="compact"
      multiple
      chips
      closable-chips
      clearable
      :loading="companySearchLoading"
      @update:search="(q: string) => remoteSearch('company', q)"
      @update:menu="(open: boolean) => { if (open && companySearchOptions.length === 0) remoteSearch('company', '') }"
      class="mb-3"
    />
    <v-combobox
      v-model="selectedKeywordIds"
      :items="keywordItems"
      :return-object="false"
      no-filter
      label="关键词"
      placeholder="搜索选择关键词，或输入 ID 回车添加"
      variant="outlined"
      density="compact"
      multiple
      chips
      closable-chips
      clearable
      :loading="keywordSearchLoading"
      @update:search="(q: string) => remoteSearch('keyword', q)"
      @update:menu="(open: boolean) => { if (open && keywordSearchOptions.length === 0) remoteSearch('keyword', '') }"
      class="mb-3"
    />
    <v-combobox
      v-model="selectedCountryCodes"
      :items="countryItems"
      :return-object="false"
      label="原始国家"
      placeholder="下拉选择或输入国家代码"
      variant="outlined"
      density="compact"
      multiple
      chips
      closable-chips
      clearable
      class="mb-3"
    />
    <v-combobox
      v-model="selectedLanguageCodes"
      :items="languageItems"
      :return-object="false"
      label="原始语言"
      placeholder="下拉选择或输入语言代码"
      variant="outlined"
      density="compact"
      multiple
      chips
      closable-chips
      clearable
      class="mb-3"
    />
    <v-text-field
      v-model="criteriaTitle"
      label="名称匹配"
      placeholder="匹配作品名称关键词（锁定名/官方标题/原始标题）"
      variant="outlined"
      density="compact"
      class="mb-3"
      persistent-hint
      hint="候选顺序：锁定名（custom_title）→ 官方标题（title）→ 原始标题（original_title）；三者任一命中，多个关键词用逗号分隔（忽略大小写）"
    />
    <v-text-field v-model="criteriaYear" label="年份/范围" placeholder="2024 或 2020-2025" variant="outlined" density="compact" class="mb-1" />
  </template>
  <template v-else>
    <!-- 包含 -->
    <div class="d-flex align-center ga-2 mb-2 mt-1">
      <v-chip size="x-small" color="success" variant="tonal" label>包含</v-chip>
      <span class="text-caption text-medium-emphasis">满足任一即算命中</span>
    </div>
    <v-combobox
      v-model="selectedGenreIds"
      :items="genreItems"
      :return-object="false"
      no-filter
      label="流派"
      placeholder="搜索选择流派，或输入 ID 回车添加"
      variant="outlined"
      density="compact"
      multiple
      chips
      closable-chips
      clearable
      :loading="genreSearchLoading"
      @update:search="(q: string) => remoteSearch('genre', q)"
      @update:menu="(open: boolean) => { if (open && genreSearchOptions.length === 0) remoteSearch('genre', '') }"
      class="mb-3"
    />
    <v-combobox
      v-model="selectedCompanyIds"
      :items="companyItems"
      :return-object="false"
      no-filter
      label="制作公司"
      placeholder="搜索选择公司，或输入 ID 回车添加"
      variant="outlined"
      density="compact"
      multiple
      chips
      closable-chips
      clearable
      :loading="companySearchLoading"
      @update:search="(q: string) => remoteSearch('company', q)"
      @update:menu="(open: boolean) => { if (open && companySearchOptions.length === 0) remoteSearch('company', '') }"
      class="mb-3"
    />
    <v-combobox
      v-model="selectedKeywordIds"
      :items="keywordItems"
      :return-object="false"
      no-filter
      label="关键词"
      placeholder="搜索选择关键词，或输入 ID 回车添加"
      variant="outlined"
      density="compact"
      multiple
      chips
      closable-chips
      clearable
      :loading="keywordSearchLoading"
      @update:search="(q: string) => remoteSearch('keyword', q)"
      @update:menu="(open: boolean) => { if (open && keywordSearchOptions.length === 0) remoteSearch('keyword', '') }"
      class="mb-3"
    />
    <v-combobox
      v-model="selectedCountryCodes"
      :items="countryItems"
      :return-object="false"
      label="原始国家"
      placeholder="下拉选择或输入国家代码"
      variant="outlined"
      density="compact"
      multiple
      chips
      closable-chips
      clearable
      class="mb-3"
    />
    <v-combobox
      v-model="selectedLanguageCodes"
      :items="languageItems"
      :return-object="false"
      label="原始语言"
      placeholder="下拉选择或输入语言代码"
      variant="outlined"
      density="compact"
      multiple
      chips
      closable-chips
      clearable
      class="mb-3"
    />
    <v-text-field
      v-model="criteriaTitle"
      label="名称匹配"
      placeholder="匹配作品名称关键词（锁定名/官方标题/原始标题）"
      variant="outlined"
      density="compact"
      class="mb-3"
      persistent-hint
      hint="候选顺序：锁定名 → 官方标题 → 原始标题；三者任一命中，多个关键词用逗号分隔（忽略大小写）"
    />
    <v-text-field v-model="criteriaYear" label="年份/范围" placeholder="2024 或 2020-2025" variant="outlined" density="compact" class="mb-3" />

    <!-- 排除 -->
    <div class="d-flex align-center ga-2 mb-2 mt-2">
      <v-chip size="x-small" color="error" variant="tonal" label>排除</v-chip>
      <span class="text-caption text-medium-emphasis">命中即不匹配</span>
    </div>
    <v-combobox
      v-model="exGenreIds"
      :items="exGenreItems"
      :return-object="false"
      no-filter
      label="流派（排除）"
      placeholder="搜索选择流派，或输入 ID 回车添加"
      variant="outlined"
      density="compact"
      multiple
      chips
      closable-chips
      clearable
      :loading="genreSearchLoading"
      @update:search="(q: string) => remoteSearch('genre', q)"
      @update:menu="(open: boolean) => { if (open && genreSearchOptions.length === 0) remoteSearch('genre', '') }"
      class="mb-3"
    />
    <v-combobox
      v-model="exCompanyIds"
      :items="exCompanyItems"
      :return-object="false"
      no-filter
      label="制作公司（排除）"
      placeholder="搜索选择公司，或输入 ID 回车添加"
      variant="outlined"
      density="compact"
      multiple
      chips
      closable-chips
      clearable
      :loading="companySearchLoading"
      @update:search="(q: string) => remoteSearch('company', q)"
      @update:menu="(open: boolean) => { if (open && companySearchOptions.length === 0) remoteSearch('company', '') }"
      class="mb-3"
    />
    <v-combobox
      v-model="exKeywordIds"
      :items="exKeywordItems"
      :return-object="false"
      no-filter
      label="关键词（排除）"
      placeholder="搜索选择关键词，或输入 ID 回车添加"
      variant="outlined"
      density="compact"
      multiple
      chips
      closable-chips
      clearable
      :loading="keywordSearchLoading"
      @update:search="(q: string) => remoteSearch('keyword', q)"
      @update:menu="(open: boolean) => { if (open && keywordSearchOptions.length === 0) remoteSearch('keyword', '') }"
      class="mb-3"
    />
    <v-combobox
      v-model="exCountryCodes"
      :items="exCountryItems"
      :return-object="false"
      label="原始国家（排除）"
      placeholder="下拉选择或输入国家代码"
      variant="outlined"
      density="compact"
      multiple
      chips
      closable-chips
      clearable
      class="mb-3"
    />
    <v-combobox
      v-model="exLanguageCodes"
      :items="exLanguageItems"
      :return-object="false"
      label="原始语言（排除）"
      placeholder="下拉选择或输入语言代码"
      variant="outlined"
      density="compact"
      multiple
      chips
      closable-chips
      clearable
      class="mb-3"
    />
    <v-text-field
      v-model="exTitle"
      label="名称匹配（排除）"
      placeholder="命中这些名称关键词的作品将被排除"
      variant="outlined"
      density="compact"
      class="mb-3"
    />
    <v-text-field v-model="exYear" label="年份/范围（排除）" placeholder="2024 或 2020-2025" variant="outlined" density="compact" class="mb-1" />
  </template>
</template>

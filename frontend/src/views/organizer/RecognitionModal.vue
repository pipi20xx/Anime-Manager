<script setup lang="ts">
/**
 * RecognitionModal — 单文件识别弹窗
 *
 * 对标旧前端 RecognitionModalDesktop，功能：
 * - 识别策略开关（动漫优先/本地数据中心/BGM优先/BGM故障转移/强制单文件/智能记忆/合集增强），持久化到 localStorage
 * - 强制参数输入（TMDB ID / 类型 / 季 / 集）
 * - TMDB 快捷搜索（搜剧名自动填入 ID 和类型）
 * - 识别结果展示（海报 + 详细元数据 + TMDB链接）
 * - 重命名预览
 * - 哈希计算（SHA1/ED2K）
 * - 深度审计日志
 */
import { reactive, ref, watch } from 'vue'
import { tmdbApi, fileHashApi } from '@/api'
import { useNotification } from '@/composables'
import { DialogTitle, MetaTag } from '@/components/common'
import { getGlobalFlag } from '@/utils/globalConfig'

const props = defineProps<{
  modelValue: boolean
  file: any
  data: any
  previewPath: string
  loading: boolean
  isRenaming: boolean
  availableRules: any[]
  /** 文件路径归属域: local | cd2（决定哈希计算通道） */
  fileVia?: 'local' | 'cd2'
}>()

const emit = defineEmits<{
  'update:modelValue': [val: boolean]
  recognize: [params: any]
  rename: []
  repreview: [ruleId: string]
}>()

const { success, error: showError, warning } = useNotification()

// --- 策略偏好持久化 ---
const STRATEGY_KEYS = [
  'anime_priority', 'offline_priority', 'bangumi_priority',
  'bangumi_failover', 'force_filename', 'series_fingerprint', 'batch_enhancement',
  'enable_title_segmentation', 'season_resolve_mode'
] as const
const STORAGE_KEY = 'recognition_strategy_prefs'

function loadStrategyPrefs(): Record<string, any> {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (raw) return JSON.parse(raw)
  } catch {}
  return {}
}

function saveStrategyPrefs(params: Record<string, any>) {
  const prefs: Record<string, any> = {}
  for (const key of STRATEGY_KEYS) {
    prefs[key] = params[key]
  }
  localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs))
}

// --- 强制参数 ---
const savedPrefs = loadStrategyPrefs()
const forcedParams = reactive({
  tmdb_id: '' as string,
  type: null as string | null,
  season: '' as string,
  episode: '' as string,
  anime_priority: savedPrefs.anime_priority ?? false,
  offline_priority: savedPrefs.offline_priority ?? false,
  bangumi_priority: savedPrefs.bangumi_priority ?? false,
  bangumi_failover: savedPrefs.bangumi_failover ?? false,
  force_filename: savedPrefs.force_filename ?? false,
  series_fingerprint: savedPrefs.series_fingerprint ?? false,
  batch_enhancement: savedPrefs.batch_enhancement ?? false,
  enable_title_segmentation: savedPrefs.enable_title_segmentation ?? false,
  season_resolve_mode: savedPrefs.season_resolve_mode ?? 'on',
  // 每次打开弹窗都重新取全局「强制 AI 识别」当默认（不持久化，避免旧快照压掉全局改动）
  force_ai: undefined as boolean | undefined,
})

// 策略开关变化时自动保存
for (const key of STRATEGY_KEYS) {
  watch(() => forcedParams[key], () => {
    saveStrategyPrefs(forcedParams)
  })
}

// 每次打开弹窗：强制 AI 的默认值取全局设置（本次仍可在这里改）
watch(() => props.modelValue, async (open) => {
  if (!open) return
  forcedParams.force_ai = await getGlobalFlag('force_ai', false)
}, { immediate: true })

// --- TMDB 搜索 ---
const testSearch = reactive({ keyword: '', loading: false, results: [] as any[] })

async function searchTmdbForTest() {
  if (!testSearch.keyword) return
  testSearch.loading = true
  try {
    const data = await tmdbApi.search({
      query: testSearch.keyword,
      type: forcedParams.type || 'multi',
    })
    testSearch.results = data?.results || []
  } catch {
    showError('搜索失败')
  } finally {
    testSearch.loading = false
  }
}

function selectSearchResult(res: any) {
  forcedParams.tmdb_id = String(res.id)
  forcedParams.type = res.media_type || forcedParams.type
  testSearch.results = []
}

// --- 哈希计算 ---
const isHashing = ref(false)
const hashResult = ref<any>(null)

async function calculateHash() {
  if (!props.file?.path || !props.data?.final_result) {
    warning('缺少文件路径或识别结果')
    return
  }
  isHashing.value = true
  hashResult.value = null
  try {
    const fr = props.data.final_result
    const data = await fileHashApi.calculate({
      file_path: props.file.path,
      source_via: props.fileVia || 'local',
      tmdb_id: fr.tmdb_id && fr.tmdb_id !== 'N/A' ? String(fr.tmdb_id) : undefined,
      title: fr.title || undefined,
      season: fr.season !== undefined ? Number(fr.season) : undefined,
      episode: fr.episode !== undefined ? String(fr.episode) : undefined,
      media_type: fr.category || undefined,
      resolution: fr.resolution || undefined,
      team: fr.team || undefined,
      video_encode: fr.video_encode || undefined,
    })
    if (data?.status === 'success') {
      hashResult.value = data.data
      success(data.message || '哈希计算完成，已写入数据库')
    } else {
      showError(data?.detail || '哈希计算失败')
    }
  } catch (e: any) {
    showError(e?.message || '哈希计算请求失败')
  } finally {
    isHashing.value = false
  }
}

// --- 图片 URL ---
function getImg(path: string): string {
  if (!path) return ''
  if (path.includes('/api/system/img')) return path
  if (path.startsWith('http')) return path
  return `/api/system/img?path=${path.startsWith('/') ? '' : '/'}${path}`
}

// --- 审计日志分类（与 useRecognitionStore.getLogClass 保持同一套长类名，样式在 styles/cards.css） ---
function getLogClass(log: string): string {
  if (log.includes('深度审计启动') || log.includes('🚀')) return 'log-header'
  if (log.includes('[DEBUG]')) return 'log-debug'
  if (log.includes('🎯') || log.includes('成功')) return 'log-success'
  if (log.includes('✂️') || log.includes('拦截')) return 'log-warning'
  if (log.includes('📢') || log.includes('结论')) return 'log-result'
  return ''
}

// --- 重命名规则选择 ---
const selectedRuleId = ref('')

// 弹窗打开时默认选中第一条规则
watch(() => props.modelValue, (newVal) => {
  if (newVal && props.availableRules.length > 0) {
    selectedRuleId.value = props.availableRules[0].id
  }
})

// 切换规则时通知父组件重新预览
watch(selectedRuleId, (newId) => {
  if (newId && props.data) {
    emit('repreview', newId)
  }
})

// --- 识别 ---
function handleRecognize() {
  emit('recognize', { ...forcedParams })
}

// --- 弹窗打开时重置非策略字段 ---
watch(() => props.modelValue, (newVal) => {
  if (newVal && !props.loading) {
    Object.assign(forcedParams, {
      tmdb_id: '', type: null, season: '', episode: ''
    })
    testSearch.keyword = ''
    testSearch.results = []
    hashResult.value = null
  }
})
</script>

<template>
  <v-dialog :model-value="modelValue" @update:model-value="emit('update:modelValue', $event)" max-width="850" scrollable>
    <v-card class="glass-card">
      <DialogTitle icon="mdi-head-cog-outline" icon-color="primary" title="单文件识别" @close="emit('update:modelValue', false)" />
      <v-divider />

      <v-card-text class="pa-4 dialog-scroll-body">
        <v-skeleton-loader v-if="loading" type="paragraph, paragraph" />

        <template v-else>
          <!-- 识别参数配置 -->
          <div class="config-section mb-4">
            <div class="section-title mb-3">
              <v-icon size="18" color="info">mdi-wrench-outline</v-icon>
              识别参数配置 (仅本次生效)
            </div>

            <!-- 策略开关 -->
            <div class="strategy-grid mb-4">
              <v-card
                v-for="item in [
                  { key: 'anime_priority', title: '动漫识别优化', desc: '提升动画匹配精度，过滤同名真人剧' },
                  { key: 'enable_title_segmentation', title: '标题分词搜索', desc: '匹配失败时将标题切分为单词重试；建议保持关闭' },
                  { key: 'offline_priority', title: '本地数据中心', desc: '优先碰撞本地数据库，实现毫秒级离线匹配' },
                  { key: 'bangumi_priority', title: 'Bangumi 数据源优先', desc: '针对新番或缺失条目，优先尝试 BGM 镜像' },
                  { key: 'bangumi_failover', title: 'Bangumi 故障转移', desc: 'TMDB 匹配失败时自动使用 BGM 补全' },
                  { key: 'force_filename', title: '强制单文件模式', desc: '将完整输入作为文件名解析，无视路径干扰' },
                  { key: 'series_fingerprint', title: '智能记忆', desc: '自动记住系列特征，后续文件实现秒级识别' },
                  { key: 'batch_enhancement', title: '合集识别增强', desc: '支持解析 01-12 等合集，自动计算集数区间' },
                  { key: 'force_ai', title: '强制 AI 识别', desc: '跳过常规搜索直接由 AI 推断标题/季/集（等效 ai=1）；默认取全局设置，可本次改' },
                ]"
                :key="item.key"
                class="glass-card pa-3 d-flex align-center justify-space-between"
                variant="flat"
              >
                <div class="strategy-info">
                  <div class="strategy-label">{{ item.title }}</div>
                  <div class="strategy-desc">{{ item.desc }}</div>
                </div>
                <v-switch v-model="forcedParams[item.key]" density="compact" color="primary" hide-details />
              </v-card>
            </div>

            <!-- 季号校准（三档） -->
            <div class="mb-3">
              <v-select
                v-model="forcedParams.season_resolve_mode"
                label="季号校准"
                :items="[
                  { title: '自动校正（强证据生效，推荐）', value: 'on' },
                  { title: '仅记录不生效（观察准确率）', value: 'shadow' },
                  { title: '关闭', value: 'off' },
                ]"
                density="compact"
                variant="outlined"
                hide-details
              />
              <div class="text-caption text-medium-emphasis mt-1">
                用 TMDB 季表校准季号/集数：季名对齐、季标、边界校验等强证据才自动生效，首播日期等弱证据仅记录。
              </div>
            </div>

            <!-- 强制参数 -->
            <v-row density="compact" class="mb-2">
              <v-col cols="3">
                <v-text-field v-model="forcedParams.tmdb_id" label="TMDB ID" placeholder="TMDB ID" density="compact" hide-details variant="outlined" />
              </v-col>
              <v-col cols="3">
                <v-select
                  v-model="forcedParams.type"
                  label="资源类型"
                  :items="[{ title: '自动', value: null }, { title: '剧集', value: 'tv' }, { title: '电影', value: 'movie' }]"
                  density="compact" hide-details variant="outlined" clearable
                />
              </v-col>
              <v-col cols="3">
                <v-text-field v-model="forcedParams.season" label="指定季" placeholder="指定季" density="compact" hide-details variant="outlined" />
              </v-col>
              <v-col cols="3">
                <v-text-field v-model="forcedParams.episode" label="指定集" placeholder="指定集" density="compact" hide-details variant="outlined" />
              </v-col>
            </v-row>

            <!-- TMDB 快捷搜索 -->
            <v-text-field
              v-model="testSearch.keyword"
              placeholder="快捷搜索剧名找 ID..."
              density="compact"
              hide-details
              variant="outlined"
              prepend-inner-icon="mdi-magnify"
              @keydown.enter="searchTmdbForTest"
              class="mb-2"
            >
              <template #append-inner>
                <v-btn variant="tonal" color="primary" size="small" :loading="testSearch.loading" @click="searchTmdbForTest">
                  搜索
                </v-btn>
              </template>
            </v-text-field>

            <!-- 搜索结果 -->
            <div v-if="testSearch.results.length > 0" class="search-results-list">
              <div
                v-for="res in testSearch.results"
                :key="res.id"
                class="search-result-item"
                @click="selectSearchResult(res)"
              >
                <v-img v-if="res.poster_path" :src="getImg(res.poster_path)" width="50" height="75" cover class="rounded">
                  <template #placeholder><v-skeleton-loader type="image" /></template>
                </v-img>
                <div v-else class="poster-placeholder-sm">无</div>
                <div class="search-result-info">
                  <div class="search-result-title">{{ res.title }} ({{ res.year }})</div>
                  <div class="search-result-sub">ID: {{ res.id }} · {{ res.category }} · {{ res.original_title || '-' }}</div>
                  <div v-if="res.genres?.length" class="search-result-sub">流派：{{ res.genres.join(' / ') }}</div>
                </div>
              </div>
            </div>

            <!-- 开始识别按钮 -->
            <v-btn variant="tonal" color="primary" block size="small" class="mt-3" :loading="loading" prepend-icon="mdi-play-circle-outline" @click="handleRecognize">
              开始识别
            </v-btn>
          </div>

          <!-- 识别结果 -->
          <div v-if="data" class="result-section">
            <div class="text-subtitle-1 font-weight-bold mb-3 d-flex align-center ga-2">
              <v-icon color="primary" size="22">mdi-flag-checkered</v-icon>
              最终识别结论
            </div>

            <v-card variant="flat" class="glass-card mb-4 pa-4">
              <v-row>
                <!-- 海报 -->
                <v-col v-if="data.final_result?.poster_path" cols="12" sm="3" md="2" class="d-flex justify-center">
                  <v-img
                    :src="getImg(data.final_result.poster_path)"
                    cover
                    rounded="xl"
                    aspect-ratio="2/3"
                    max-height="220"
                    class="recog-poster"
                  >
                    <template #placeholder><v-skeleton-loader type="image" /></template>
                  </v-img>
                </v-col>
                <!-- 详情 -->
                <v-col cols="12" sm="9" md="10">
                  <div class="d-flex align-center ga-2 flex-wrap">
                    <div class="text-h6 font-weight-bold">{{ data.final_result?.title || '未知标题' }}</div>
                    <MetaTag v-if="data.final_result?.category" label="媒体类型" class="meta-tag meta-tag--type">
                      {{ data.final_result.category === 'tv' ? '剧集' : data.final_result.category === 'movie' ? '电影' : data.final_result.category }}
                    </MetaTag>
                  </div>

                  <!-- 文本信息行 -->
                  <div class="recog-text-rows mt-4">
                    <div class="recog-text-row">
                      <span class="recog-text-label">季 / 集:</span>
                      <MetaTag v-if="data.final_result?.season !== undefined && data.final_result.season !== null || data.final_result?.episode" label="季集" class="meta-tag meta-tag--season">
                        <template v-if="data.final_result?.season !== undefined && data.final_result.season !== null">S{{ String(data.final_result.season).padStart(2, '0') }}</template><template v-if="data.final_result?.episode">E{{ String(data.final_result.episode).padStart(2, '0') }}</template>
                      </MetaTag>
                      <v-chip v-else size="x-small" variant="flat" class="meta-tag meta-tag--miss">无</v-chip>
                    </div>
                    <div class="recog-text-row">
                      <span class="recog-text-label">TMDB ID:</span>
                      <MetaTag v-if="data.final_result?.tmdb_id && data.final_result.tmdb_id !== 'N/A'" label="TMDB ID" :href="`https://www.themoviedb.org/${data.final_result.category?.includes('电影') ? 'movie' : 'tv'}/${data.final_result.tmdb_id}`" target="_blank" class="meta-tag meta-tag--tmdb">{{ data.final_result.tmdb_id }}</MetaTag>
                      <v-chip v-else size="x-small" variant="flat" class="meta-tag meta-tag--miss">N/A</v-chip>
                    </div>
                    <div class="recog-text-row">
                      <span class="recog-text-label">上映日期:</span>
                      <MetaTag v-if="data.final_result?.release_date" label="发布日期" class="meta-tag meta-tag--time">{{ data.final_result.release_date }}</MetaTag>
                      <v-chip v-else size="x-small" variant="flat" class="meta-tag meta-tag--miss">未知</v-chip>
                    </div>
                    <div class="recog-text-row">
                      <span class="recog-text-label">二级分类:</span>
                      <MetaTag v-if="data.final_result?.secondary_category && data.final_result.secondary_category !== '123'" label="二级分类" class="meta-tag meta-tag--subscribed">{{ data.final_result.secondary_category }}</MetaTag>
                      <span v-else class="recog-text-value">{{ data.final_result?.secondary_category === '123' ? '未分类 (待修正)' : (data.final_result?.secondary_category || '-') }}</span>
                    </div>
                    <div class="recog-text-row">
                      <span class="recog-text-label">分辨率:</span>
                      <MetaTag v-if="data.final_result?.resolution" label="分辨率" class="meta-tag meta-tag--resolution">{{ data.final_result.resolution }}</MetaTag>
                      <span v-else class="recog-text-value">-</span>
                    </div>
                    <div class="recog-text-row">
                      <span class="recog-text-label">视频编码:</span>
                      <MetaTag v-if="data.final_result?.video_encode" label="视频编码" class="meta-tag meta-tag--encode">{{ data.final_result.video_encode }}</MetaTag>
                      <span v-else class="recog-text-value">-</span>
                    </div>
                    <div class="recog-text-row">
                      <span class="recog-text-label">音频编码:</span>
                      <MetaTag v-if="data.final_result?.audio_encode" label="音频编码" class="meta-tag meta-tag--encode">{{ data.final_result.audio_encode }}</MetaTag>
                      <span v-else class="recog-text-value">-</span>
                    </div>
                    <div class="recog-text-row">
                      <span class="recog-text-label">原产地:</span>
                      <MetaTag v-if="data.final_result?.origin_country" label="原产地国家" class="meta-tag meta-tag--country">{{ data.final_result.origin_country }}</MetaTag>
                      <span v-else class="recog-text-value">-</span>
                    </div>
                    <div class="recog-text-row">
                      <span class="recog-text-label">字幕语言:</span>
                      <MetaTag v-if="data.final_result?.subtitle" label="字幕语言" class="meta-tag meta-tag--encode">{{ data.final_result.subtitle }}</MetaTag>
                      <span v-else class="recog-text-value">无</span>
                    </div>
                    <div class="recog-text-row">
                      <span class="recog-text-label">制作组:</span>
                      <MetaTag v-if="data.final_result?.team" label="制作组" class="meta-tag meta-tag--team">{{ data.final_result.team }}</MetaTag>
                      <v-chip v-else size="x-small" variant="flat" class="meta-tag meta-tag--team">未知制作组</v-chip>
                    </div>
                    <div class="recog-text-row">
                      <span class="recog-text-label">发布平台:</span>
                      <MetaTag v-if="data.final_result?.platform" label="发布平台" class="meta-tag meta-tag--source">{{ data.final_result.platform }}</MetaTag>
                      <span v-else class="recog-text-value">-</span>
                    </div>
                    <div class="recog-text-row">
                      <span class="recog-text-label">视频特效:</span>
                      <MetaTag v-if="data.final_result?.video_effect" label="视频特效" class="meta-tag meta-tag--encode">{{ data.final_result.video_effect }}</MetaTag>
                      <span v-else class="recog-text-value">-</span>
                    </div>
                    <div class="recog-text-row">
                      <span class="recog-text-label">处理后名:</span>
                      <span class="recog-text-value font-mono">{{ data.final_result?.processed_name || '-' }}</span>
                    </div>
                  </div>
                </v-col>
              </v-row>
            </v-card>

            <!-- 季号校准结果 -->
            <v-card v-if="data.season_resolution" variant="flat" class="glass-card pa-3 mb-3">
              <div class="d-flex align-center mb-2 ga-2">
                <v-icon size="16" color="info">mdi-calendar-refresh</v-icon>
                <span class="text-subtitle-2 font-weight-bold">季号校准</span>
                <v-spacer />
                <v-chip v-if="data.season_resolution.applied" size="x-small" color="success" variant="tonal">✅ 已应用</v-chip>
                <v-chip v-else-if="data.season_resolution.applied_reason === '一致'" size="x-small" variant="tonal">一致</v-chip>
                <v-chip v-else size="x-small" color="warning" variant="tonal">未应用</v-chip>
              </div>
              <div class="recog-text-rows">
                <div class="recog-text-row">
                  <span class="recog-text-label">依据:</span>
                  <span class="recog-text-value">{{ data.season_resolution.reason_label || data.season_resolution.reason || '-' }}</span>
                </div>
                <div v-if="data.season_resolution.season !== null && data.season_resolution.season !== undefined" class="recog-text-row">
                  <span class="recog-text-label">季号:</span>
                  <span class="recog-text-value">
                    S{{ data.season_resolution.before?.season ?? '?' }} → S{{ data.season_resolution.season }}
                    <template v-if="data.season_resolution.applied_reason">（{{ data.season_resolution.applied_reason }}）</template>
                  </span>
                </div>
                <div v-if="data.season_resolution.detail" class="recog-text-row">
                  <span class="recog-text-label">详情:</span>
                  <span class="recog-text-value">{{ data.season_resolution.detail }}</span>
                </div>
              </div>
              <div v-if="data.season_resolution.align" class="align-detail mt-2">
                {{ data.season_resolution.align }}
              </div>
            </v-card>

            <!-- 重命名预览 -->
            <v-card class="glass-card pa-3 mb-3" variant="flat">
              <div class="d-flex align-center mb-2 ga-2">
                <v-icon size="16" color="info">mdi-folder-sync-outline</v-icon>
                <span class="text-subtitle-2 font-weight-bold">重命名路径预览</span>
                <v-spacer />
                <v-select
                  v-model="selectedRuleId"
                  :items="availableRules.map((r: any) => ({ title: r.name, value: r.id }))"
                  density="compact"
                  variant="outlined"
                  hide-details
                  style="max-width: 220px"
                  label="重命名规则"
                />
              </div>
              <div class="preview-path">{{ previewPath || (loading ? '正在计算...' : '无法生成预览') }}</div>
            </v-card>

            <!-- 哈希结果 -->
            <v-card v-if="hashResult" class="glass-card pa-3 mb-3" variant="flat">
              <div class="section-title" style="color: rgb(var(--v-theme-success))">
                <v-icon size="16" color="success">mdi-check-circle-outline</v-icon>
                哈希已计算并入库
              </div>
              <div class="hash-info">
                <div class="hash-row"><span class="hash-label">SHA1</span><span class="hash-value font-mono">{{ hashResult.sha1 }}</span></div>
                <div class="hash-row"><span class="hash-label">ED2K</span><span class="hash-value font-mono">{{ hashResult.ed2k }}</span></div>
                <div class="hash-row"><span class="hash-label">ED2K链接</span><span class="hash-value font-mono" style="font-size: 11px">{{ hashResult.ed2k_link }}</span></div>
              </div>
            </v-card>

            <!-- 审计日志 -->
            <v-expansion-panels v-if="data.logs?.length" class="mt-3">
              <v-expansion-panel>
                <v-expansion-panel-title>
                  <div class="d-flex align-center ga-2">
                    <v-icon size="16">mdi-magnify</v-icon>
                    查看深度识别审计日志
                  </div>
                </v-expansion-panel-title>
                <v-expansion-panel-text>
                  <div class="audit-log-box">
                    <div v-for="(log, i) in data.logs" :key="i" :class="['audit-log-line', getLogClass(log)]">
                      <span class="audit-log-idx">{{ String(Number(i) + 1).padStart(2, '0') }}</span>
                      <span class="audit-log-text">{{ log }}</span>
                    </div>
                  </div>
                </v-expansion-panel-text>
              </v-expansion-panel>
            </v-expansion-panels>
          </div>
        </template>
      </v-card-text>

      <v-divider />
      <v-card-actions class="pa-4">
        <v-spacer />
        <v-btn variant="tonal" prepend-icon="mdi-close" @click="emit('update:modelValue', false)">取消</v-btn>
        <v-btn v-if="data" color="info" variant="tonal" :loading="isHashing" prepend-icon="mdi-calculator" @click="calculateHash">
          计算哈希
        </v-btn>
        <v-btn v-if="data" variant="tonal" color="primary" :loading="isRenaming" prepend-icon="mdi-rename-box" @click="emit('rename')">
          确认重命名
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<style scoped>
/* 策略网格 */
.strategy-grid {
  display: flex;
  flex-direction: column;
  gap: 8px;
}


.strategy-info { min-width: 0; }
.strategy-label { font-size: 14px; font-weight: 600; color: rgb(var(--v-theme-on-surface)); margin-bottom: 2px; }
.strategy-desc { font-size: 12px; color: rgb(var(--v-theme-on-surface)); line-height: 1.4; }

/* .recog-* 信息行与 .audit-log-* 审计日志已迁移至 styles/cards.css（与 HomeView 共用） */

.align-detail {
  white-space: pre-line;
  font-family: monospace;
  font-size: 12px;
  line-height: 1.5;
  word-break: break-all;
  color: rgb(var(--v-theme-on-surface));
  background: rgba(var(--v-theme-on-surface), 0.04);
  border-radius: 6px;
  padding: 8px 10px;
}

.preview-path {
  font-family: monospace; font-size: 13px;
  color: rgb(var(--v-theme-on-surface));
  word-break: break-all; padding: 8px 0;
}

.hash-info { display: flex; flex-direction: column; gap: 4px; }
.hash-row { display: flex; gap: 8px; align-items: baseline; }
.hash-label { font-size: 11px; color: rgb(var(--v-theme-on-surface)); width: 60px; flex-shrink: 0; text-align: right; }
/* .hash-value 与全局同名（cards.css FileHashes 区块），此处为本弹窗的变体覆盖 */
.hash-value { font-size: 12px; color: rgb(var(--v-theme-on-surface)); word-break: break-all; }
</style>

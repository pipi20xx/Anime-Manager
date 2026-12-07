<script setup lang="ts">
/**
 * SubEditModal — 订阅编辑弹窗
 *
 * 从 SubscriptionView 拆出的独立组件
 */
import { ref, reactive, watch } from 'vue'
import { subscriptionApi, tmdbApi, bangumiApi, clientsApi } from '@/api'
import { useNotification } from '@/composables'
import { FieldConditionSelect, DialogTitle } from '@/components/common'
import FolderBrowserModal from '@/views/organizer/FolderBrowserModal.vue'

// ---------- 下载目录浏览选择 ----------
const showFolderBrowser = ref(false)
const openFolderBrowser = () => { showFolderBrowser.value = true }
const onFolderSelected = (path: string) => { form.save_path = path }

// 匹配字段: key 为 form 上的 filter_* 属性, field 为规范值选项字段名
const filterFields = [
  { key: 'filter_res', field: 'resolution', label: '分辨率' },
  { key: 'filter_team', field: 'team', label: '制作组' },
  { key: 'filter_source', field: 'source', label: '介质来源' },
  { key: 'filter_codec', field: 'video_encode', label: '视频编码' },
  { key: 'filter_audio', field: 'audio_encode', label: '音频编码' },
  { key: 'filter_sub', field: 'subtitle', label: '字幕语言' },
  { key: 'filter_effect', field: 'video_effect', label: '视频特效' },
  { key: 'filter_platform', field: 'platform', label: '发布平台' },
]

const props = defineProps<{
  show: boolean
  subData: any
  isNew: boolean
  clients: any[]
  templates: any[]
  profiles: any[]
}>()
const emit = defineEmits(['update:show', 'save'])

const { success, error: showError, warning } = useNotification()

const form = reactive({
  id: null as number | null,
  tmdb_id: '',
  media_type: 'tv' as 'tv' | 'movie',
  title: '',
  year: '',
  poster_path: '',
  quality_profile_id: null as number | null,
  filter_res: '',
  filter_team: '',
  filter_source: '',
  filter_codec: '',
  filter_audio: '',
  filter_sub: '',
  filter_effect: '',
  filter_platform: '',
  include_keywords: '',
  exclude_keywords: '',
  target_feeds: [] as string[],
  target_client_id: null as number | null,
  save_path: '',
  category: 'Anime',
  tags: '',
  enabled: true,
  auto_fill: true,
  bangumi_id: '',
  season: 1,
  start_episode: 1,
  end_episode: 0,
})

const searchQuery = ref('')
const searchLoading = ref(false)
const searchResults = ref<any[]>([])
const tmdbSeasons = ref<any[]>([])
const bangumiName = ref('')
const availableFeeds = ref<any[]>([])
/** 最近一次套用的预设名（仅用于界面提示，不参与保存） */
const appliedPresetName = ref('')

watch(() => props.show, (val) => {
  if (val) {
    loadModalData()
    appliedPresetName.value = ''
    if (props.subData) {
      Object.keys(form).forEach(key => {
        if (props.subData[key] !== undefined) (form as any)[key] = props.subData[key]
      })
      if (typeof props.subData.target_feeds === 'string' && props.subData.target_feeds) {
        form.target_feeds = props.subData.target_feeds.split(',').filter(Boolean)
      } else if (!Array.isArray(props.subData.target_feeds)) {
        form.target_feeds = []
      }
      if (form.media_type === 'tv' && form.tmdb_id) fetchTvSeasons(form.tmdb_id)
      if (form.bangumi_id) fetchBangumiInfo(form.bangumi_id)
    } else {
      resetForm()
    }
  }
})

function resetForm() {
  Object.assign(form, {
    id: null, tmdb_id: '', media_type: 'tv', title: '', year: '', poster_path: '',
    quality_profile_id: null, filter_res: '', filter_team: '', filter_source: '',
    filter_codec: '', filter_audio: '', filter_sub: '', filter_effect: '', filter_platform: '',
    include_keywords: '', exclude_keywords: '', target_feeds: [], target_client_id: null,
    save_path: '', category: 'Anime', tags: '', enabled: true, auto_fill: true, bangumi_id: '',
    season: 1, start_episode: 1, end_episode: 0,
  })
  searchQuery.value = ''
  searchResults.value = []
  tmdbSeasons.value = []
  bangumiName.value = ''
  appliedPresetName.value = ''
}

async function loadModalData() {
  try {
    const data = await subscriptionApi.getFeeds()
    availableFeeds.value = data || []
  } catch { /* */ }
}

/**
 * 套用预设：与「探测任务」「订阅预设」表单同一套语义 ——
 * 把预设的匹配条件 / 洗版策略 / 下载设置整体填进表单，之后可自由修改
 * （仅覆盖配置类参数，保留标题、TMDB ID、海报等核心元数据）。
 */
function applyTemplate(tmplId: number | null) {
  if (!tmplId) return
  const tmpl = props.templates.find((t: any) => t.id === tmplId)
  if (!tmpl) return
  form.filter_res = tmpl.filter_res || ''
  form.filter_team = tmpl.filter_team || ''
  form.filter_source = tmpl.filter_source || ''
  form.filter_codec = tmpl.filter_codec || ''
  form.filter_audio = tmpl.filter_audio || ''
  form.filter_sub = tmpl.filter_sub || ''
  form.filter_effect = tmpl.filter_effect || ''
  form.filter_platform = tmpl.filter_platform || ''
  form.include_keywords = tmpl.include_keywords || ''
  form.exclude_keywords = tmpl.exclude_keywords || ''
  form.target_client_id = tmpl.target_client_id || null
  form.save_path = tmpl.save_path || ''
  form.category = tmpl.category || 'Anime'
  form.tags = tmpl.tags || ''
  form.auto_fill = tmpl.auto_fill !== false
  form.target_feeds = tmpl.target_feeds
    ? String(tmpl.target_feeds).split(',').filter(Boolean)
    : []
  form.quality_profile_id = tmpl.quality_profile_id ?? null
  appliedPresetName.value = tmpl.name
  success(`已套用预设: ${tmpl.name}`)
}

async function handleSearch() {
  if (!searchQuery.value) return
  searchLoading.value = true
  try {
    const data = await tmdbApi.search({ query: searchQuery.value, type: form.media_type })
    searchResults.value = data?.results || []
  } catch (e) { showError('搜索失败') }
  finally { searchLoading.value = false }
}

function selectSearchResult(item: any) {
  form.tmdb_id = String(item.id)
  form.title = item.title || item.name
  form.year = item.year || ''
  form.poster_path = item.poster_path || ''
  searchResults.value = []
  if (form.media_type === 'tv') fetchTvSeasons(form.tmdb_id)
}

async function fetchTvSeasons(tmdbId: string) {
  try {
    const data = await tmdbApi.getDetail('tv', tmdbId)
    tmdbSeasons.value = data?.seasons || []
    if (!form.bangumi_id && tmdbSeasons.value.length > 0) {
      const matched = tmdbSeasons.value.find((s: any) => s.season_number === form.season)
      if (matched) form.end_episode = matched.episode_count || 0
    }
  } catch { /* */ }
}

async function fetchBangumiInfo(bgmid: string) {
  if (!bgmid) { bangumiName.value = ''; return }
  try {
    const data = await bangumiApi.getSubject(bgmid)
    bangumiName.value = data?.title || ''
    if (data?.title && !form.title) form.title = data.title
    if (data?.poster_path && !form.poster_path) form.poster_path = data.poster_path
    if (data?.release_date && !form.year) form.year = String(data.release_date).slice(0, 4)
    if (data?.total_episodes > 0 && (form.end_episode === 0 || props.isNew)) {
      form.end_episode = data.total_episodes
    }
  } catch { bangumiName.value = '条目未找到' }
}

function onBangumiBlur() {
  if (form.bangumi_id) fetchBangumiInfo(form.bangumi_id)
  else bangumiName.value = ''
}

function handleSave() {
  const hasTmdb = !!String(form.tmdb_id || '').trim()
  const hasBgm = !!String(form.bangumi_id || '').trim()
  if ((!hasTmdb && !hasBgm) || !form.title) {
    warning('请填写 TMDB ID 或 Bangumi ID，并填写标题')
    return
  }
  const payload = { ...form }
  if (!hasTmdb) {
    payload.tmdb_id = ''
    payload.season = 1 // BGM 身份：无季概念，锁定 1
  } else {
    payload.season = parseInt(String(payload.season)) || 0
  }
  payload.start_episode = parseInt(String(payload.start_episode)) || 0
  payload.end_episode = parseInt(String(payload.end_episode)) || 0
  if (Array.isArray(payload.target_feeds)) {
    (payload as any).target_feeds = payload.target_feeds.join(',')
  }
  emit('save', payload)
}
</script>

<template>
  <v-dialog :model-value="show" max-width="720" scrollable @update:model-value="$emit('update:show', $event)">
    <v-card class="glass-card">
      <DialogTitle icon="mdi-rss" :title="isNew ? '新建订阅' : '编辑订阅'" @close="$emit('update:show', false)" />
      <v-divider />

      <v-card-text class="pa-4">
        <!-- ① 订阅信息 -->
        <div class="text-subtitle-2 font-weight-medium mb-2">订阅信息</div>

        <!-- TMDB 搜索 -->
        <div class="mb-3">
          <v-text-field v-model="searchQuery" placeholder="搜索 TMDB..." variant="outlined" density="compact" hide-details @keyup.enter="handleSearch">
            <template #append-inner>
              <v-btn variant="tonal" prepend-icon="mdi-magnify" :loading="searchLoading" @click="handleSearch">搜索</v-btn>
            </template>
          </v-text-field>
          <div v-if="searchResults.length > 0" class="sub-search-results">
            <div v-for="item in searchResults" :key="item.id" class="sub-search-result-item" @click="selectSearchResult(item)">
              <span class="font-weight-medium">{{ item.title || item.name }}</span>
              <span class="text-caption text-medium-emphasis ml-2">({{ item.year || '-' }}) ID:{{ item.id }}</span>
            </div>
          </div>
        </div>

        <v-row density="compact">
          <v-col cols="12" sm="6"><v-text-field v-model="form.tmdb_id" label="TMDB ID（与 Bangumi ID 二选一）" variant="outlined" density="compact" /></v-col>
          <v-col cols="12" sm="6">
            <v-select v-model="form.media_type" label="媒体类型" :items="[{ title: '剧集', value: 'tv' }, { title: '电影', value: 'movie' }]" variant="outlined" density="compact" />
          </v-col>
          <v-col cols="12" sm="6">
            <v-text-field v-model="form.bangumi_id" label="Bangumi ID（仅 BGM 追更可只填此项）" variant="outlined" density="compact" @blur="onBangumiBlur">
              <template #details><div v-if="bangumiName" class="text-primary text-caption font-weight-bold mt-1">📺 {{ bangumiName }}</div></template>
            </v-text-field>
          </v-col>
          <v-col cols="12" sm="6"><v-text-field v-model="form.title" label="标题" variant="outlined" density="compact" /></v-col>
        </v-row>

        <!-- 剧集信息 -->
        <template v-if="form.media_type === 'tv'">
          <v-row density="compact">
            <v-col cols="4">
              <v-select v-model="form.season" label="订阅季度" :items="[{ title: '全部季度', value: 0 }, ...tmdbSeasons.map((s: any) => ({ title: `第${s.season_number}季(${s.episode_count}集)`, value: s.season_number }))]" variant="outlined" density="compact" />
            </v-col>
            <v-col cols="4"><v-text-field v-model="form.start_episode" label="起始集数" type="number" variant="outlined" density="compact" /></v-col>
            <v-col cols="4"><v-text-field v-model="form.end_episode" label="结束集数" type="number" variant="outlined" density="compact" /></v-col>
          </v-row>
        </template>

        <div class="d-flex align-center ga-3 py-1">
          <v-switch v-model="form.enabled" label="启用订阅" color="primary" density="compact" hide-details />
          <span class="text-caption text-medium-emphasis">{{ form.enabled ? '订阅将参与自动匹配与下载' : '订阅已暂停，不会自动下载' }}</span>
        </div>

        <v-divider class="my-3" />

        <!-- 套用预设：下拉铺满整行，说明单独一行（填完可自由修改） -->
        <div v-if="isNew && templates.length > 0" class="mb-3">
          <div class="d-flex align-center ga-2">
            <v-select
              :model-value="null"
              label="套用预设"
              :items="templates.map((t: any) => ({ title: t.name, value: t.id }))"
              variant="outlined"
              density="compact"
              hide-details
              class="flex-grow-1"
              placeholder="选择预设，一键填入下方参数"
              @update:model-value="applyTemplate"
            />
            <v-chip v-if="appliedPresetName" size="small" variant="tonal" color="accent" label class="flex-shrink-0">
              <v-icon start size="14">mdi-check</v-icon>已套用 {{ appliedPresetName }}
            </v-chip>
          </div>
          <div class="text-caption text-medium-emphasis mt-1">
            仅把预设的匹配条件、洗版策略与下载设置填进下面的表单，之后按表单里的值保存，可任意修改。
          </div>
        </div>

        <!-- ② 匹配条件 -->
        <div class="text-subtitle-2 font-weight-medium mb-2">匹配条件</div>
        <v-row density="compact">
          <v-col v-for="f in filterFields" :key="f.key" cols="6">
            <FieldConditionSelect v-model="(form as any)[f.key]" :field="f.field" :label="f.label" />
          </v-col>
          <v-col cols="12"><v-text-field v-model="form.include_keywords" label="必须包含" placeholder="包含这些关键词才下载" variant="outlined" density="compact" /></v-col>
          <v-col cols="12"><v-text-field v-model="form.exclude_keywords" label="排除关键词" placeholder="包含这些关键词则跳过" variant="outlined" density="compact" /></v-col>
        </v-row>

        <v-divider class="my-3" />

        <!-- ③ 下载设置 -->
        <div class="text-subtitle-2 font-weight-medium mb-2">下载设置</div>
        <v-row density="compact">
          <v-col cols="6">
            <v-select v-model="form.target_client_id" label="下载客户端" :items="clients.map((c: any) => ({ title: c.name, value: c.id }))" clearable variant="outlined" density="compact" placeholder="留空则使用默认客户端" />
          </v-col>
          <v-col cols="6">
            <v-text-field
              v-model="form.save_path"
              label="下载目录"
              variant="outlined"
              density="compact"
              placeholder="留空则使用客户端默认路径"
              append-inner-icon="mdi-folder-open-outline"
              @click:append-inner="openFolderBrowser"
            />
          </v-col>
          <v-col cols="6"><v-text-field v-model="form.category" label="分类" variant="outlined" density="compact" placeholder="例如: Anime" /></v-col>
          <v-col cols="6"><v-text-field v-model="form.tags" label="标签" variant="outlined" density="compact" placeholder="例如: 追番, 1080p" /></v-col>
          <v-col cols="12">
            <v-select v-model="form.target_feeds" label="监控订阅源" :items="availableFeeds.map((f: any) => ({ title: f.title || f.url, value: String(f.id) }))" multiple chips clearable variant="outlined" density="compact" placeholder="留空则监控所有" />
          </v-col>
          <v-col cols="12">
            <div class="d-flex align-center ga-3">
              <v-switch v-model="form.auto_fill" label="定时补全" color="primary" density="compact" hide-details class="flex-shrink-0" />
              <span class="text-caption text-medium-emphasis">
                开启后会被「任务计划 → 订阅自动搜寻补全」纳入自动搜索（按设定的小时周期去 Jackett 找缺失集数）；关闭则只在手动点「补全」时搜索。
              </span>
            </div>
          </v-col>
        </v-row>

        <v-divider class="my-3" />

        <!-- ④ 洗版设置 -->
        <div class="text-subtitle-2 font-weight-medium mb-2">洗版设置</div>
        <v-row density="compact">
          <v-col cols="12">
            <v-select
              v-model="form.quality_profile_id"
              label="洗版策略"
              :items="profiles.map((p: any) => ({ title: p.name, value: p.id }))"
              clearable
              variant="outlined"
              density="compact"
              placeholder="留空则不洗版"
              :no-data-text="'还没有洗版策略，可在「洗版规则管理」中创建'"
            />
          </v-col>
        </v-row>
        <div class="text-caption text-medium-emphasis">与「洗版规则管理」里的策略联动：决定高分版本是否替换已下载版本。</div>
      </v-card-text>

      <v-divider />
      <v-card-actions class="pa-4">
        <v-spacer />
        <v-btn variant="tonal" prepend-icon="mdi-close" @click="$emit('update:show', false)">取消</v-btn>
        <v-btn variant="tonal" color="primary" prepend-icon="mdi-content-save-outline" @click="handleSave">保存订阅</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>

  <!-- 下载目录浏览选择 -->
  <FolderBrowserModal
    v-model="showFolderBrowser"
    via="local"
    title="选择下载目录"
    @select="onFolderSelected"
  />
</template>



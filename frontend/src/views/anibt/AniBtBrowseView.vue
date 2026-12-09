<script setup lang="ts">
/**
 * AniBtBrowseView — AniBT 种子浏览（详情页「搜索 AniBT」入口）
 *
 * 两步：
 *  1. 选择种子：按制作组卡片分组，进入组内种子卡片多选，可按单组「拼接获取完整数据」。
 *  2. 设置与预览：预览选中种子的识别事实 + 文件清单，设置下载参数，确认下载（种子清单模式默认开）。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { anibtApi, clientsApi } from '@/api'
import type { AniBtDownloadResult, AniBtGroup, AniBtManifest, AniBtSeed } from '@/api/anibt'
import { useNotification } from '@/composables'
import { EmptyState } from '@/components/common'
import AniBtGroupCard from './components/AniBtGroupCard.vue'
import AniBtSeedCard from './components/AniBtSeedCard.vue'
import AniBtPreviewCard from './components/AniBtPreviewCard.vue'
import AniBtSettingsPanel from './components/AniBtSettingsPanel.vue'
import { computeAlignOffset, seedKey } from './format'

defineOptions({ name: 'AniBtBrowseView' })

const route = useRoute()
const router = useRouter()
const { success, error: showError, warning } = useNotification()

const bgmId = computed(() => String(route.params.bgmId || ''))
const pageTitle = computed(() =>
  typeof route.query.title === 'string' && route.query.title ? route.query.title : `Bangumi ${bgmId.value}`,
)

const step = ref<1 | 2>(1)
const loading = ref(false)
const loadError = ref('')
const groups = ref<AniBtGroup[]>([])
const truncated = ref(false)

const activeGroupKey = ref<string | null>(null)
const filterText = ref('')
const completingGroup = ref<string | null>(null)

// 种子列表的分面筛选（字幕/分辨率/介质来源/视频编码/平台）
const FACET_DEFS = [
  { key: 'resolution', label: '分辨率' },
  { key: 'source', label: '介质来源' },
  { key: 'video_encode', label: '视频编码' },
  { key: 'audio_encode', label: '音频编码' },
  { key: 'subtitle', label: '字幕' },
  { key: 'platform', label: '平台' },
] as const
type FacetKey = (typeof FACET_DEFS)[number]['key']
const facetFilters = reactive<Record<FacetKey, string[]>>({
  resolution: [],
  source: [],
  video_encode: [],
  audio_encode: [],
  subtitle: [],
  platform: [],
})

const selected = ref<Set<string>>(new Set())
const expandedKeys = ref<Set<string>>(new Set())
const manifests = reactive<Record<string, AniBtManifest>>({})
const expandLoading = reactive<Record<string, boolean>>({})
const expandErrors = reactive<Record<string, string>>({})
const results = reactive<Record<string, AniBtDownloadResult>>({})
// 每个种子按文件的手动集号/跳过：seedKey -> rel_path -> {episode, skip, manual}
const fileOverrides = reactive<
  Record<string, Record<string, { episode: number | null; skip: boolean; manual: boolean }>>
>({})
const submitting = ref(false)

const clients = ref<any[]>([])
const settings = reactive({
  clientId: '',
  savePath: '',
  category: 'Anime',
  tags: 'AniBT',
  manifest: true,
  episodeOffset: 0,
  mediaType: 'tv',
  season: 1,
  tmdbId: '',
  title: '',
})

function groupKey(group: AniBtGroup): string {
  return group.group_slug || group.group_name || 'unknown'
}

const activeGroup = computed<AniBtGroup | null>(() =>
  activeGroupKey.value ? groups.value.find((g) => groupKey(g) === activeGroupKey.value) || null : null,
)
const activeGroupName = computed(() => activeGroup.value?.group_name || '')
const activeGroupCount = computed(() => activeGroup.value?.count || 0)

const allSeeds = computed<AniBtSeed[]>(() => groups.value.flatMap((g) => g.seeds))
const selectedSeeds = computed<AniBtSeed[]>(() => allSeeds.value.filter((s) => selected.value.has(seedKey(s))))
const visibleSeeds = computed<AniBtSeed[]>(() => {
  let list = activeGroup.value?.seeds || []
  const needle = filterText.value.trim().toLowerCase()
  if (needle) list = list.filter((s) => (s.title || '').toLowerCase().includes(needle))
  // 跨维度 AND；同维度多选按 OR（values.includes）
  for (const def of FACET_DEFS) {
    const values = facetFilters[def.key]
    if (values.length) list = list.filter((s) => values.includes(String((s as any)[def.key] || '')))
  }
  return list
})

const hasFacetFilter = computed(() => FACET_DEFS.some((def) => facetFilters[def.key].length > 0))

const facetOptions = computed(() =>
  FACET_DEFS.map((def) => {
    const counts = new Map<string, number>()
    for (const seed of activeGroup.value?.seeds || []) {
      const value = (seed as any)[def.key]
      if (value) counts.set(String(value), (counts.get(String(value)) || 0) + 1)
    }
    const options = [...counts.entries()]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .map(([value, count]) => ({ value, count }))
    return { key: def.key, label: def.label, options }
  }).filter((facet) => facet.options.length > 0),
)

const facetChips = computed(() =>
  facetOptions.value.flatMap((facet) =>
    facet.options.map((opt) => ({ key: facet.key, value: opt.value, count: opt.count })),
  ),
)

function isFacetActive(key: FacetKey, value: string): boolean {
  return facetFilters[key].includes(value)
}

function toggleFacet(key: FacetKey, value: string) {
  const values = facetFilters[key]
  const idx = values.indexOf(value)
  if (idx >= 0) values.splice(idx, 1)
  else values.push(value)
}

function clearFacets() {
  for (const def of FACET_DEFS) facetFilters[def.key] = []
}

async function loadSeeds() {
  loading.value = true
  loadError.value = ''
  try {
    const data = await anibtApi.getSeeds(bgmId.value)
    groups.value = data.groups || []
    truncated.value = !!data.truncated
  } catch (e: any) {
    loadError.value = e?.message || '拉取 AniBT 种子失败'
  } finally {
    loading.value = false
  }
}

async function loadClients() {
  try {
    clients.value = (await clientsApi.getClients()) || []
  } catch {
    clients.value = []
  }
  const last = localStorage.getItem('apm_anibt_last_client')
  const pick = clients.value.find((c: any) => c.id === last) || clients.value[0]
  if (pick) {
    settings.clientId = pick.id
    settings.savePath = pick.default_save_path || settings.savePath
  }
}

function enterGroup(group: AniBtGroup) {
  activeGroupKey.value = groupKey(group)
  filterText.value = ''
  clearFacets()
}

function backToGroups() {
  activeGroupKey.value = null
  filterText.value = ''
  clearFacets()
}

async function completeGroup(group: AniBtGroup) {
  if (!group.group_slug) {
    warning('该组缺少 slug，无法单独拼接')
    return
  }
  const key = groupKey(group)
  completingGroup.value = key
  try {
    const data = await anibtApi.getSeeds(bgmId.value, { group_slug: group.group_slug, complete: true })
    const fresh = (data.groups || []).find((x) => groupKey(x) === key) || (data.groups || [])[0]
    if (fresh) {
      const idx = groups.value.findIndex((x) => groupKey(x) === key)
      if (idx >= 0) groups.value.splice(idx, 1, fresh)
      else groups.value.push(fresh)
      success(`已补全「${fresh.group_name}」：${fresh.count} 个种子`)
    } else {
      warning('该组暂无可补全的数据')
    }
  } catch (e: any) {
    showError(e?.message || '拼接获取完整数据失败')
  } finally {
    completingGroup.value = null
  }
}

function completeActiveGroup() {
  if (activeGroup.value) void completeGroup(activeGroup.value)
}

function isSelected(seed: AniBtSeed): boolean {
  return selected.value.has(seedKey(seed))
}

function toggleSeed(seed: AniBtSeed) {
  const key = seedKey(seed)
  const next = new Set(selected.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  selected.value = next
}

function selectAllVisible() {
  const next = new Set(selected.value)
  visibleSeeds.value.forEach((s) => next.add(seedKey(s)))
  selected.value = next
}

function clearSelection() {
  selected.value = new Set()
}

async function expandSeed(seed: AniBtSeed) {
  const key = seedKey(seed)
  if (manifests[key] || expandLoading[key]) return
  expandLoading[key] = true
  delete expandErrors[key]
  try {
    const manifest = await anibtApi.expandSeed(bgmId.value, seed.link)
    manifests[key] = manifest
  } catch (e: any) {
    expandErrors[key] = e?.message || '获取种子文件失败'
  } finally {
    expandLoading[key] = false
  }
}

function toggleExpand(seed: AniBtSeed) {
  const key = seedKey(seed)
  const next = new Set(expandedKeys.value)
  if (next.has(key)) {
    next.delete(key)
    expandedKeys.value = next
    return
  }
  next.add(key)
  expandedKeys.value = next
  if (!manifests[key]) void expandSeed(seed)
}

function goStep2() {
  if (!selectedSeeds.value.length) return
  // 默认名称取首个所选种子的番剧名（站点 animeTitle），允许用户改写
  if (!settings.title) {
    const first = selectedSeeds.value[0]
    settings.title =
      (first?.facts?.title as string) || (first?.facts?.bgm_title as string) || first?.title || ''
  }
  step.value = 2
  // 只选 1 个种子时自动加载其文件清单（1 次请求）；多个种子仍按需手动加载，
  // 避免像之前那样一进第 2 步就批量下载所有种子。
  if (selectedSeeds.value.length === 1) {
    void expandSeed(selectedSeeds.value[0])
  }
}

function buildFileOverrides(seed: AniBtSeed) {
  const key = seedKey(seed)
  const map = fileOverrides[key] || {}
  const manifest = manifests[key]
  const offset = settings.episodeOffset || 0
  const hasManual = Object.values(map).some((o) => o.manual || o.skip)
  // 纯自动（没填偏移、没手动改、没勾跳过）→ 不写每文件集号；后端写清单时会自动顺序对齐
  if (offset === 0 && !hasManual) return undefined
  const align = computeAlignOffset(seed, manifest?.files, hasManual)

  const result: { rel_path: string; episode: number | null; skip: boolean }[] = []
  if (manifest?.files?.length) {
    for (const file of manifest.files) {
      if (file.kind !== 'video') continue
      const override = map[file.rel_path]
      if (override?.skip) {
        result.push({ rel_path: file.rel_path, episode: override.manual ? override.episode : null, skip: true })
        continue
      }
      if (override?.manual) {
        result.push({ rel_path: file.rel_path, episode: override.episode, skip: false })
        continue
      }
      // 填了集数偏移时，写入“猜测集号 + 自动对齐 + 偏移”（与界面显示一致）
      if (offset !== 0 && file.episode_guess !== null && file.episode_guess !== undefined) {
        result.push({ rel_path: file.rel_path, episode: file.episode_guess + align + offset, skip: false })
      }
    }
  } else {
    for (const [rel_path, override] of Object.entries(map)) {
      if (override.skip || override.episode !== null) {
        result.push({ rel_path, episode: override.episode, skip: !!override.skip })
      }
    }
  }
  return result.length ? result : undefined
}

async function submit() {
  if (!settings.clientId) {
    warning('请先选择下载客户端')
    return
  }
  if (!selectedSeeds.value.length) {
    warning('请先选择种子')
    return
  }
  submitting.value = true
  try {
    const res = await anibtApi.downloadSeeds(bgmId.value, {
      client_id: settings.clientId,
      save_path: settings.savePath || undefined,
      category: settings.category || undefined,
      tags: settings.tags || undefined,
      manifest: settings.manifest,
      episode_offset: settings.episodeOffset || 0,
      title: settings.title || undefined,
      media_type: settings.mediaType,
      season: settings.season,
      tmdb_id: settings.tmdbId || undefined,
      seeds: selectedSeeds.value.map((s) => ({
        link: s.link,
        fallback_link: s.fallback_link || null,
        guid: s.guid,
        title: s.title,
        facts: s.facts || {},
        file_overrides: buildFileOverrides(s),
      })),
    })
    const list = res?.results || []
    list.forEach((r) => {
      results[r.guid] = r
    })
    const ok = list.filter((r) => r.ok).length
    const failed = list.length - ok
    if (failed === 0) success(`已提交 ${ok} 个下载`)
    else if (ok === 0) showError('全部提交失败')
    else warning(`成功 ${ok} 个，失败 ${failed} 个`)
    localStorage.setItem('apm_anibt_last_client', settings.clientId)
  } catch (e: any) {
    showError(e?.message || '提交下载失败')
  } finally {
    submitting.value = false
  }
}

watch(
  () => settings.clientId,
  (id) => {
    const client = clients.value.find((c: any) => c.id === id)
    if (client) settings.savePath = client.default_save_path || ''
  },
)

onMounted(() => {
  void loadClients()
  void loadSeeds()
})
</script>

<template>
  <v-container fluid class="pa-4 pa-md-6 anibt-view">
    <!-- 页头 -->
    <div class="d-flex align-center ga-3 mb-4 flex-wrap">
      <v-btn size="small" variant="tonal" color="primary" prepend-icon="mdi-arrow-left" @click="router.back()">返回</v-btn>
      <div class="flex-grow-1" style="min-width: 0">
        <div class="page-title text-h5 font-weight-bold">浏览种子</div>
        <div class="page-subtitle text-body-2 text-truncate" :title="pageTitle">{{ pageTitle }} · AniBT</div>
      </div>
      <v-chip size="small" variant="tonal" color="primary">
        第 {{ step }} 步，共 2 步 · {{ step === 1 ? '选择种子' : '设置与预览' }}
      </v-chip>
    </div>

    <!-- 第 1 步 -->
    <template v-if="step === 1">
      <v-card v-if="!activeGroup" class="filter-bar glass-card mb-4 pa-3" flat>
        <div class="d-flex align-center ga-3 flex-wrap">
          <v-chip size="small" variant="tonal">共 {{ groups.length }} 个制作组 / {{ allSeeds.length }} 个种子</v-chip>
          <v-chip v-if="truncated" size="small" variant="tonal" color="warning" prepend-icon="mdi-alert-outline">
            可能被站点上限截断，可点「拼接获取完整数据」补全
          </v-chip>
          <v-spacer />
          <v-btn size="small" variant="text" prepend-icon="mdi-refresh" :loading="loading" @click="loadSeeds">刷新</v-btn>
        </div>
      </v-card>

      <div v-if="loading" class="anibt-grid--groups">
        <v-skeleton-loader v-for="i in 6" :key="i" type="card" />
      </div>

      <EmptyState
        v-else-if="loadError"
        icon="mdi-alert-circle-outline"
        icon-color="error"
        title="加载失败"
        :description="loadError"
      >
        <template #actions>
          <v-btn color="primary" prepend-icon="mdi-refresh" @click="loadSeeds">重新加载</v-btn>
        </template>
      </EmptyState>

      <EmptyState
        v-else-if="!groups.length"
        icon="mdi-magnet-off"
        title="该番在 AniBT 暂无种子"
        description="可能尚未收录，或站点暂无该番发布。"
      />

      <!-- 制作组卡片网格 -->
      <div v-else-if="!activeGroup" class="anibt-grid--groups">
        <AniBtGroupCard
          v-for="group in groups"
          :key="groupKey(group)"
          :group="group"
          :completing="completingGroup === groupKey(group)"
          @enter="enterGroup(group)"
          @complete="completeGroup(group)"
        />
      </div>

      <!-- 组内种子卡片网格 -->
      <template v-else>
        <div class="d-flex align-center ga-2 mb-3 flex-wrap">
          <v-btn size="small" variant="text" prepend-icon="mdi-arrow-left" @click="backToGroups">返回制作组</v-btn>
          <div class="text-subtitle-1 font-weight-bold">{{ activeGroupName }}</div>
          <v-chip size="small" variant="tonal">{{ activeGroupCount }} 个种子</v-chip>
          <v-spacer />
          <v-btn
            size="small"
            variant="outlined"
            prepend-icon="mdi-link-variant"
            :loading="completingGroup === activeGroupKey"
            @click="completeActiveGroup"
          >
            拼接获取完整数据
          </v-btn>
        </div>

        <v-card class="filter-bar glass-card mb-3 pa-3" flat>
          <div class="d-flex align-center ga-3 flex-wrap">
            <v-text-field
              v-model="filterText"
              density="compact"
              variant="outlined"
              hide-details
              prepend-inner-icon="mdi-magnify"
              placeholder="标题关键词"
              style="max-width: 360px"
            />
            <v-chip size="small" variant="tonal">已选 {{ selectedSeeds.length }}</v-chip>
            <v-spacer />
            <v-btn size="small" variant="text" @click="selectAllVisible">全选</v-btn>
            <v-btn size="small" variant="text" @click="clearSelection">清空</v-btn>
          </div>
        </v-card>

        <!-- 分面筛选：所有标签平铺一行，点选即筛选 -->
        <v-card v-if="facetChips.length" class="filter-bar glass-card mb-3 pa-2" flat>
          <div class="d-flex align-center ga-1 flex-wrap">
            <v-icon size="18" class="mx-1">mdi-filter-variant</v-icon>
            <v-chip
              v-for="chip in facetChips"
              :key="chip.key + ':' + chip.value"
              size="small"
              class="cursor-pointer"
              :color="isFacetActive(chip.key, chip.value) ? 'primary' : undefined"
              :variant="isFacetActive(chip.key, chip.value) ? 'flat' : 'outlined'"
              @click="toggleFacet(chip.key, chip.value)"
            >
              {{ chip.value }}<span class="ml-1">({{ chip.count }})</span>
            </v-chip>
            <v-btn
              v-if="hasFacetFilter"
              size="x-small"
              variant="text"
              prepend-icon="mdi-filter-remove-outline"
              @click="clearFacets"
            >
              清除
            </v-btn>
          </div>
        </v-card>

        <EmptyState v-if="!visibleSeeds.length" icon="mdi-magnet-off" title="没有匹配的种子" />
        <div v-else class="anibt-grid--seeds">
          <AniBtSeedCard
            v-for="seed in visibleSeeds"
            :key="seedKey(seed)"
            :seed="seed"
            :selected="isSelected(seed)"
            :expanded="expandedKeys.has(seedKey(seed))"
            :expanding="!!expandLoading[seedKey(seed)]"
            :expand-error="expandErrors[seedKey(seed)]"
            :manifest="manifests[seedKey(seed)]"
            @toggle="toggleSeed(seed)"
            @expand="toggleExpand(seed)"
          />
        </div>
      </template>
    </template>

    <!-- 第 2 步：设置与预览 -->
    <template v-else>
      <v-row>
        <v-col cols="12" md="8">
          <div class="section-title text-subtitle-1 font-weight-bold mb-3">
            <v-icon start size="small">mdi-eye-outline</v-icon>
            预览（{{ selectedSeeds.length }} 个种子）
          </div>
          <div class="d-flex flex-column ga-3">
            <AniBtPreviewCard
              v-for="seed in selectedSeeds"
              :key="seedKey(seed)"
              :seed="seed"
              :manifest="manifests[seedKey(seed)]"
              :loading="!!expandLoading[seedKey(seed)]"
              :error="expandErrors[seedKey(seed)]"
              :result="results[seedKey(seed)]"
              :offset="settings.episodeOffset"
              :file-overrides="fileOverrides[seedKey(seed)] || {}"
              @retry="expandSeed(seed)"
              @update-overrides="(v) => (fileOverrides[seedKey(seed)] = v)"
            />
          </div>
        </v-col>
        <v-col cols="12" md="4">
          <div class="anibt-settings-wrap">
            <AniBtSettingsPanel
              :clients="clients"
              :submitting="submitting"
              v-model:client-id="settings.clientId"
              v-model:save-path="settings.savePath"
              v-model:category="settings.category"
              v-model:tags="settings.tags"
              v-model:manifest="settings.manifest"
              v-model:episode-offset="settings.episodeOffset"
              v-model:media-type="settings.mediaType"
              v-model:season="settings.season"
              v-model:tmdb-id="settings.tmdbId"
              v-model:title="settings.title"
            />
          </div>
        </v-col>
      </v-row>
    </template>

    <!-- 底部操作栏 -->
    <div class="anibt-footer glass-card">
      <div class="d-flex align-center ga-3 flex-wrap pa-3">
        <span class="text-body-2">已选 {{ selectedSeeds.length }} 个种子</span>
        <v-spacer />
        <template v-if="step === 1">
          <v-btn
            variant="tonal"
            color="primary"
            prepend-icon="mdi-chevron-right"
            :disabled="!selectedSeeds.length"
            @click="goStep2"
          >
            下一步（{{ selectedSeeds.length }}）
          </v-btn>
        </template>
        <template v-else>
          <v-btn variant="tonal" prepend-icon="mdi-chevron-left" :disabled="submitting" @click="step = 1">上一步</v-btn>
          <v-btn
            color="primary"
            prepend-icon="mdi-download"
            :loading="submitting"
            :disabled="!settings.clientId || !selectedSeeds.length"
            @click="submit"
          >
            确认下载（{{ selectedSeeds.length }}）
          </v-btn>
        </template>
      </div>
    </div>
  </v-container>
</template>

<style scoped>
.anibt-view {
  width: 100%;
  min-height: 100%;
  padding-bottom: 88px !important;
}

/* 一行一个卡片 */
.anibt-grid--groups,
.anibt-grid--seeds {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.anibt-settings-wrap {
  position: sticky;
  top: 16px;
}

.anibt-footer {
  position: sticky;
  bottom: 0;
  z-index: 5;
  margin-top: 16px;
  border-radius: var(--glass-radius, 12px);
}
</style>

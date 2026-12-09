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
import { seedKey } from './format'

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

const selected = ref<Set<string>>(new Set())
const expandedKeys = ref<Set<string>>(new Set())
const manifests = reactive<Record<string, AniBtManifest>>({})
const expandLoading = reactive<Record<string, boolean>>({})
const expandErrors = reactive<Record<string, string>>({})
const results = reactive<Record<string, AniBtDownloadResult>>({})
const submitting = ref(false)

const clients = ref<any[]>([])
const settings = reactive({
  clientId: '',
  savePath: '',
  category: 'Anime',
  tags: 'AniBT',
  manifest: true,
  episodeOffset: 0,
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
  const list = activeGroup.value?.seeds || []
  const needle = filterText.value.trim().toLowerCase()
  if (!needle) return list
  return list.filter((s) => (s.title || '').toLowerCase().includes(needle))
})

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
}

function backToGroups() {
  activeGroupKey.value = null
  filterText.value = ''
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
  // 进入第 2 步不预先下载任何种子：预览只展示已在第 1 步解析出的事实，
  // 文件清单由用户在需要时点“加载文件清单”按需获取，避免浪费接口/流量。
  step.value = 2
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
      seeds: selectedSeeds.value.map((s) => ({
        link: s.link,
        fallback_link: s.fallback_link || null,
        guid: s.guid,
        title: s.title,
        facts: s.facts || {},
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
          <v-text-field
            v-model="filterText"
            density="compact"
            variant="outlined"
            hide-details
            prepend-inner-icon="mdi-magnify"
            placeholder="筛选种子标题关键词"
            style="max-width: 360px"
          />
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
              placeholder="筛选种子标题关键词"
              style="max-width: 360px"
            />
            <v-chip size="small" variant="tonal">已选 {{ selectedSeeds.length }}</v-chip>
            <v-spacer />
            <v-btn size="small" variant="text" @click="selectAllVisible">全选</v-btn>
            <v-btn size="small" variant="text" @click="clearSelection">清空</v-btn>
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
              @retry="expandSeed(seed)"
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

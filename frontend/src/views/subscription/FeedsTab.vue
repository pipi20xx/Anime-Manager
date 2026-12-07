<script setup lang="ts">
/**
 * FeedsTab — 订阅源管理
 *
 * 对标旧前端 Feeds Tab:
 * - Feed 卡片列表（含状态标签、URL 展示、编辑/删除）
 * - 订阅源详情弹窗（聚合浏览条目）
 * - Jackett 同步
 * - TMDB 屏蔽管理
 * - 全局操作：全量刷新（触发所有源 RSS 抓取）、清空黑名单（识别缓存）
 */
import { ref, computed, onMounted } from 'vue'
import { subscriptionApi, clientsApi, api } from '@/api'
import { useNotification, useConfirm } from '@/composables'
import TmdbBlocklistModal from './TmdbBlocklistModal.vue'
import FeedItemsModal from './FeedItemsModal.vue'
import { EmptyState, DialogTitle } from '@/components/common'
import { getGlobalFlag } from '@/utils/globalConfig'

defineOptions({ name: 'FeedsTab' })

const { success, error: showError } = useNotification()
const { confirm } = useConfirm()

const feeds = ref<any[]>([])
const loading = ref(false)
const clients = ref<any[]>([])
const syncing = ref(false)

// Feed 编辑弹窗
const showFeedModal = ref(false)
const isNewFeed = ref(false)
const feedForm = ref<any>({})

// 来源类型
const providerOptions = [
  { label: '普通 RSS 源', value: 'generic' },
  { label: 'AniBT 站点源', value: 'anibt' },
]

// AniBT 订阅地址预览（与后端 anibt/urls.py 同规则）
const anibtUrl = computed(() => {
  const bgm = feedForm.value.anibt_bgm_id
  const slug = (feedForm.value.anibt_group_slug || '').trim()
  if (!bgm) return 'https://anibt.net/rss/magnets.xml'
  let u = `https://anibt.net/rss/anime.xml?bgmId=${bgm}`
  if (slug) u += `&groupSlug=${encodeURIComponent(slug)}`
  return u
})

// AniBT 字幕组目录（缓存 7 天，后端接口 /api/anibt/subtitle-groups）
const anibtGroupOptions = ref<any[]>([])
const anibtGroupsLoading = ref(false)
async function fetchAnibtGroups() {
  anibtGroupsLoading.value = true
  try {
    const data: any = await api.get('/api/anibt/subtitle-groups')
    const list = data?.data || []
    anibtGroupOptions.value = list.map((g: any) => ({
      title: `${g.name || g.slug}（${g.slug} · ${g.total_releases ?? 0} 发布）`,
      value: g.slug,
    }))
  } catch { anibtGroupOptions.value = [] }
  finally { anibtGroupsLoading.value = false }
}

// 订阅源详情弹窗
const showItemsModal = ref(false)
const currentFeedForItems = ref<any>(null)

// TMDB 屏蔽列表
const showTmdbBlocklist = ref(false)

async function fetchFeeds() {
  loading.value = true
  try { feeds.value = (await subscriptionApi.getFeeds()) || [] }
  catch { showError('加载订阅源失败') }
  finally { loading.value = false }
}

async function fetchClients() {
  try { clients.value = (await clientsApi.getClients()) || [] } catch { /* */ }
}

// --- 全局操作（原顶栏按钮，收敛到本 Tab 操作栏） ---
async function runNow() {
  const ok = await confirm({ title: '确认触发', content: '将立即触发所有订阅源的 RSS 全量刷新，可能产生较大负载，确定要继续吗？', confirmColor: 'info' })
  if (!ok) return
  syncing.value = true
  try { await subscriptionApi.runNow(); success('已触发 RSS 刷新') }
  catch { showError('触发失败') }
  finally { syncing.value = false }
}

async function clearRecognitionCache() {
  const ok = await confirm({ title: '确认清空', content: '清空黑名单后，之前被识别引擎排除的条目将不再被屏蔽，可能导致已忽略的资源重新进入下载流程。确定要继续吗？', confirmColor: 'warning' })
  if (!ok) return
  try { await subscriptionApi.clearRecognitionCache(); success('识别缓存已清除') }
  catch { showError('清除失败') }
}

// --- Feed CRUD ---
async function openAddFeed() {
  isNewFeed.value = true
  feedForm.value = {
    title: '', url: '', enabled: true, for_subscription: true, for_rules: true,
    anime_priority: true, check_emby_exists: false, batch_enhance: false,
    parse_torrent_manifest: false,
    force_ai: await getGlobalFlag('force_ai', false),
    include_keywords: '', exclude_keywords: '',
    provider: 'generic', anibt_bgm_id: null, anibt_group_slug: '',
  }
  fetchAnibtGroups()
  showFeedModal.value = true
}

async function openEditFeed(feed: any) {
  isNewFeed.value = false
  feedForm.value = { ...feed }
  if (feedForm.value.for_subscription === undefined) feedForm.value.for_subscription = true
  if (feedForm.value.for_rules === undefined) feedForm.value.for_rules = true
  if (feedForm.value.anime_priority === undefined) feedForm.value.anime_priority = true
  if (feedForm.value.provider === undefined || feedForm.value.provider === null) feedForm.value.provider = 'generic'
  if (feedForm.value.anibt_bgm_id === undefined) feedForm.value.anibt_bgm_id = null
  if (feedForm.value.anibt_group_slug === undefined) feedForm.value.anibt_group_slug = ''
  // 历史数据没有该字段（null）→ 用全局设置填充；保存后即成为该源的明确选择
  if (feedForm.value.force_ai === undefined || feedForm.value.force_ai === null) {
    feedForm.value.force_ai = await getGlobalFlag('force_ai', false)
  }
  fetchAnibtGroups()
  showFeedModal.value = true
}

async function handleSaveFeed() {
  try {
    const body = { ...feedForm.value }
    if (body.provider === 'anibt') body.url = anibtUrl.value
    await subscriptionApi.saveFeed(body)
    success('Feed 已保存')
    showFeedModal.value = false
    fetchFeeds()
  } catch { showError('保存失败') }
}

async function deleteFeed(feed: any) {
  const ok = await confirm({ title: '确认删除', content: `确定要删除订阅源「${feed.title || feed.url}」吗？`, confirmColor: 'error' })
  if (!ok) return
  try { await subscriptionApi.deleteFeed(feed.id); success('已删除'); fetchFeeds() }
  catch { showError('删除失败') }
}

async function resetFeedHistory(feed: any) {
  const ok = await confirm({ title: '确认重置', content: `重置「${feed.title || feed.url}」的抓取历史后，已记录的条目将被清除，下次轮询时会重新拉取所有条目。确定要重置吗？`, confirmColor: 'warning' })
  if (!ok) return
  try { await subscriptionApi.resetFeedHistory(feed.id); success('历史已重置') }
  catch { showError('重置失败') }
}

function openFeedItems(feed?: any) {
  currentFeedForItems.value = feed || null
  showItemsModal.value = true
}

async function syncJackettFeeds() {
  const ok = await confirm({
    title: '确认同步',
    content: '将拉取 Jackett 的全部索引站并添加为订阅源（已存在的源会自动跳过），是否继续？',
    confirmColor: 'primary',
  })
  if (!ok) return
  try {
    const data = await subscriptionApi.syncJackettFeeds()
    if (data?.success) { success(data.message || '同步成功'); fetchFeeds() }
    else showError(data?.message || '同步失败')
  } catch (e: any) { showError(e?.message || '同步失败') }
}

onMounted(() => {
  fetchFeeds()
  fetchClients()
})

defineExpose({ fetchFeeds })
</script>

<template>
  <div>
    <!-- 操作栏 -->
    <div class="d-flex justify-end mb-4 ga-2 flex-wrap">
      <v-btn variant="tonal" size="small" prepend-icon="mdi-refresh" color="info" :loading="syncing" @click="runNow">全量刷新</v-btn>
      <v-btn variant="tonal" size="small" prepend-icon="mdi-eraser" color="warning" @click="clearRecognitionCache">清空黑名单</v-btn>
      <v-btn variant="tonal" size="small" prepend-icon="mdi-eye-outline" color="info" @click="showItemsModal = true">订阅源详情</v-btn>
      <v-btn variant="tonal" size="small" prepend-icon="mdi-database-sync-outline" color="info" @click="syncJackettFeeds">同步 Jackett 源</v-btn>
      <v-btn variant="tonal" size="small" prepend-icon="mdi-shield-off-outline" color="error" @click="showTmdbBlocklist = true">TMDB屏蔽管理</v-btn>
      <v-btn variant="tonal" color="primary" size="small" prepend-icon="mdi-plus" @click="openAddFeed">新增订阅源</v-btn>
    </div>

    <v-skeleton-loader v-if="loading" type="card@3" />

    <v-row v-else-if="feeds.length > 0">
      <v-col v-for="feed in feeds" :key="feed.id" cols="12" sm="6" md="4">
        <v-card class="glass-card manage-card hover-lift cursor-pointer" @click="openEditFeed(feed)">
          <!-- 标题行 -->
          <div class="manage-card__header">
            <div class="manage-card__title">{{ feed.title || '未命名订阅' }}</div>
            <v-chip size="x-small" :color="feed.enabled !== false ? 'success' : 'error'" variant="tonal" class="manage-card__badge">
              {{ feed.enabled !== false ? '监控中' : '已暂停' }}
            </v-chip>
          </div>

          <!-- 信息区 -->
          <div class="manage-card__body">
            <div class="manage-card__info">
              <span class="manage-card__info-label">地址</span>
              <span class="manage-card__info-value" :title="feed.url">{{ feed.url }}</span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">来源类型</span>
              <span class="manage-card__info-value">
                <v-chip size="x-small" :color="feed.provider === 'anibt' ? 'info' : 'grey'" variant="tonal">
                  {{ feed.provider === 'anibt' ? 'AniBT 站点源' : '普通 RSS 源' }}
                </v-chip>
              </span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">全局监控</span>
              <span class="manage-card__info-value">
                <v-chip size="x-small" :color="feed.enabled !== false ? 'success' : 'grey'" variant="tonal">{{ feed.enabled !== false ? '已启用' : '未启用' }}</v-chip>
              </span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">追剧订阅</span>
              <span class="manage-card__info-value">
                <v-chip size="x-small" :color="feed.for_subscription ? 'success' : 'grey'" variant="tonal">{{ feed.for_subscription ? '已启用' : '未启用' }}</v-chip>
              </span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">下载规则</span>
              <span class="manage-card__info-value">
                <v-chip size="x-small" :color="feed.for_rules ? 'success' : 'grey'" variant="tonal">{{ feed.for_rules ? '已启用' : '未启用' }}</v-chip>
              </span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">动漫优先</span>
              <span class="manage-card__info-value">
                <v-chip size="x-small" :color="feed.anime_priority ? 'success' : 'grey'" variant="tonal">{{ feed.anime_priority ? '已启用' : '未启用' }}</v-chip>
              </span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">Emby 检查</span>
              <span class="manage-card__info-value">
                <v-chip size="x-small" :color="feed.check_emby_exists ? 'success' : 'grey'" variant="tonal">{{ feed.check_emby_exists ? '已启用' : '未启用' }}</v-chip>
              </span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">副标题合集提取</span>
              <span class="manage-card__info-value">
                <v-chip size="x-small" :color="feed.batch_enhance ? 'success' : 'grey'" variant="tonal">{{ feed.batch_enhance ? '已启用' : '未启用' }}</v-chip>
              </span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">种子清单复用</span>
              <span class="manage-card__info-value">
                <v-chip size="x-small" :color="feed.parse_torrent_manifest ? 'success' : 'grey'" variant="tonal">{{ feed.parse_torrent_manifest ? '已启用' : '未启用' }}</v-chip>
              </span>
            </div>
          </div>

          <v-divider />
          <v-card-actions class="manage-card__actions">
            <v-spacer />
            <v-btn size="small" variant="tonal" color="warning" prepend-icon="mdi-restore" @click.stop="resetFeedHistory(feed)">重置</v-btn>
            <v-btn size="small" variant="tonal" color="error" prepend-icon="mdi-delete-outline" @click.stop="deleteFeed(feed)">删除</v-btn>
          </v-card-actions>
        </v-card>
      </v-col>
    </v-row>

    <EmptyState v-else icon="mdi-rss-off" title="暂无订阅源" description="点击&quot;新增订阅源&quot;开始" />

    <!-- Feed 编辑弹窗 -->
    <v-dialog v-model="showFeedModal" max-width="560" scrollable>
      <v-card class="glass-card">
        <DialogTitle icon="mdi-rss" :title="isNewFeed ? '添加 RSS 订阅源' : '编辑 RSS 订阅源'" @close="showFeedModal = false" />
        <v-divider />
        <v-card-text class="pa-4">
          <v-text-field v-model="feedForm.title" label="订阅名称" placeholder="例如: 蜜柑 - 季度新番" variant="outlined" density="compact" class="mb-3" />
          <v-select
            v-model="feedForm.provider"
            :items="providerOptions"
            item-title="label"
            item-value="value"
            label="来源类型"
            variant="outlined"
            density="compact"
            class="mb-3"
          />
          <template v-if="feedForm.provider === 'anibt'">
            <v-text-field
              v-model.number="feedForm.anibt_bgm_id"
              type="number"
              label="Bangumi ID（bgmId，留空 = 全局源）"
              placeholder="例如: 614640"
              variant="outlined"
              density="compact"
              class="mb-3"
            />
            <v-autocomplete
              v-model="feedForm.anibt_group_slug"
              :items="anibtGroupOptions"
              item-title="title"
              item-value="value"
              label="字幕组（可选，留空 = 该番全部组）"
              placeholder="搜索字幕组名称..."
              clearable
              :loading="anibtGroupsLoading"
              variant="outlined"
              density="compact"
              class="mb-3"
            />
            <v-text-field
              :model-value="anibtUrl"
              label="RSS 地址（自动生成）"
              readonly
              variant="outlined"
              density="compact"
              class="mb-3"
            />
          </template>
          <template v-else>
            <v-text-field v-model="feedForm.url" label="RSS 地址" placeholder="支持 Mikan, Nyaa, Jackett 等标准 RSS 链接" variant="outlined" density="compact" class="mb-3" />
          </template>
          <v-text-field v-model="feedForm.include_keywords" label="前置包含词 (可选)" variant="outlined" density="compact" class="mb-3" />
          <v-text-field v-model="feedForm.exclude_keywords" label="前置排除词 (可选)" variant="outlined" density="compact" class="mb-4" />

          <div class="text-subtitle-2 font-weight-medium mb-3">自动监控设置</div>
          <div class="d-flex flex-column ga-3">
            <div class="switch-row">
              <v-switch v-model="feedForm.enabled" color="primary" density="compact" hide-details />
              <div>
                <div class="switch-label">全局监控</div>
                <div class="switch-desc">启用后定时轮询此 RSS 源，拉取最新资源条目</div>
              </div>
            </div>
            <div class="switch-row">
              <v-switch v-model="feedForm.for_subscription" color="primary" density="compact" hide-details />
              <div>
                <div class="switch-label">追剧订阅</div>
                <div class="switch-desc">将抓取到的条目与已追剧的番剧进行匹配，自动下载新集</div>
              </div>
            </div>
            <div class="switch-row">
              <v-switch v-model="feedForm.for_rules" color="primary" density="compact" hide-details />
              <div>
                <div class="switch-label">下载规则</div>
                <div class="switch-desc">将抓取到的条目与自定义下载规则匹配，命中后自动添加下载</div>
              </div>
            </div>
            <div class="switch-row">
              <v-switch v-model="feedForm.anime_priority" color="primary" density="compact" hide-details />
              <div>
                <div class="switch-label">动漫识别优化</div>
                <div class="switch-desc">提升动画匹配精度，过滤同名真人剧</div>
              </div>
            </div>
            <div class="switch-row">
              <v-switch v-model="feedForm.force_ai" color="primary" density="compact" hide-details />
              <div>
                <div class="switch-label">强制 AI 识别</div>
                <div class="switch-desc">该源的条目跳过常规搜索，直接由 AI 推断标题/季/集（等效 ai=1）；关闭即该源不走 AI（覆盖全局设置）</div>
              </div>
            </div>
            <div class="switch-row">
              <v-switch v-model="feedForm.check_emby_exists" color="primary" density="compact" hide-details />
              <div>
                <div class="switch-label">Emby 检查</div>
                <div class="switch-desc">检测 Emby 库是否存在，存在则跳过处理</div>
              </div>
            </div>
            <div class="switch-row">
              <v-switch v-model="feedForm.batch_enhance" color="primary" density="compact" hide-details />
              <div>
                <div class="switch-label">副标题合集提取</div>
                <div class="switch-desc">从 RSS 条目副标题中提取合集信息，增强多集识别能力</div>
              </div>
            </div>
            <div class="switch-row">
              <v-switch v-model="feedForm.parse_torrent_manifest" color="primary" density="compact" hide-details />
              <div>
                <div class="switch-label">种子清单复用</div>
                <div class="switch-desc">推送直链种子后解析其文件清单并连同识别结果写入清单库，供整理任务复用（磁力链自动跳过）</div>
              </div>
            </div>
          </div>
        </v-card-text>
        <v-divider />
        <v-card-actions class="pa-4">
          <v-spacer />
          <v-btn variant="tonal" prepend-icon="mdi-close" @click="showFeedModal = false">取消</v-btn>
          <v-btn variant="tonal" color="primary" prepend-icon="mdi-content-save-outline" @click="handleSaveFeed">保存</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>

    <!-- 订阅源详情弹窗 -->
    <FeedItemsModal v-model:show="showItemsModal" :feeds="feeds" />

    <!-- TMDB 屏蔽列表弹窗 -->
    <TmdbBlocklistModal v-model:show="showTmdbBlocklist" />
  </div>
</template>

<!-- .hover-lift 定义在 styles/utilities.css（视觉部分在 visual.css §16） -->

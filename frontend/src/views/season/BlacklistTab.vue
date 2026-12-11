<script setup lang="ts">
/**
 * BlacklistTab — 番剧分季「黑名单」子 Tab
 *
 * 名称 / 年份来自项目内永久缓存与数据中心的元数据资产（MetaCacheManager），
 * 不联网。卡片式展示，方便查看与移除。刻意不渲染海报——黑名单只是维护 ID，
 * 拉图没有信息价值，只会白白多出图片请求。
 *
 * 列表用「后端 page/page_size 分页 + 前端 IntersectionObserver 触底加载」，
 * 与数据中心「元数据资产」同一套做法。
 */
import { onMounted, onUnmounted, ref, watch, nextTick } from 'vue'
import { useSeasonSplitStore } from '@/stores'
import { AsyncState } from '@/components/common'

defineOptions({ name: 'BlacklistTab' })

const store = useSeasonSplitStore()

// 无限滚动哨兵
const blacklistSentinelRef = ref<HTMLElement | null>(null)
let blacklistObserver: IntersectionObserver | null = null

function cleanupBlacklistObserver() {
  if (blacklistObserver) {
    blacklistObserver.disconnect()
    blacklistObserver = null
  }
}

function setupBlacklistObserver() {
  cleanupBlacklistObserver()
  nextTick(() => {
    const el = blacklistSentinelRef.value
    if (!el) return
    blacklistObserver = new IntersectionObserver((entries) => {
      if (
        entries[0].isIntersecting
        && !store.blacklistLoading
        && !store.blacklistLoadingMore
        && store.blacklistHasMore
      ) {
        store.loadMoreBlacklist()
      }
    }, { rootMargin: '300px' })
    blacklistObserver.observe(el)
  })
}

watch(() => store.blacklistItems.length, () => {
  if (store.blacklistHasMore) setupBlacklistObserver()
})

onMounted(() => {
  store.loadBlacklistMeta()
  setupBlacklistObserver()
})

onUnmounted(cleanupBlacklistObserver)
</script>

<template>
  <div>
    <div class="d-flex ga-2 mb-4 flex-wrap align-center">
      <span class="section-title">番剧黑名单</span>
      <v-chip size="small" variant="tonal" color="grey" label>{{ store.blacklistTotal }} 个</v-chip>
      <v-spacer />
      <v-text-field
        v-model="store.blacklistSearch"
        label="搜索番名或 TMDB ID"
        density="compact"
        variant="outlined"
        prepend-inner-icon="mdi-magnify"
        clearable
        hide-details
        style="min-width: 200px; max-width: 260px"
        @keyup.enter="store.loadBlacklistMeta"
        @click:clear="store.blacklistSearch = ''; store.loadBlacklistMeta()"
      />
      <v-text-field
        v-model="store.blacklistInput"
        label="添加 TMDB ID"
        density="compact"
        variant="outlined"
        hide-details
        style="max-width: 200px"
        @keyup.enter="store.addBlacklist"
      />
      <v-btn variant="tonal" color="primary" prepend-icon="mdi-plus" @click="store.addBlacklist">添加</v-btn>
      <v-btn variant="text" prepend-icon="mdi-refresh" :loading="store.blacklistLoading" @click="store.loadBlacklistMeta">刷新</v-btn>
    </div>

    <v-alert type="info" variant="tonal" density="compact" class="mb-3">
      <div class="text-caption">
        <div>
          <b>黑名单里的番永远不会套用分季规则</b>：识别注入时直接跳过，也不会再自动生成规则
          （自动流程遇到它直接绕过）。和「停用规则」不同——停用是规则还在、只是不生效。
        </div>
        <div class="mt-2">以下两种情况会被<b>自动加进来</b>（需要「启用」模式 + 高级里打开「自动生成规则」）：</div>
        <ol class="pl-5 mt-1">
          <li>
            <b>TMDB 只有一季且集数 &lt; 15</b>：既拆不出两季，也没有可折算的跨季边界，
            这种番在拉参照源之前就直接判定，不进规则库；
          </li>
          <li>
            <b>判定「无需拆分」，又生成不出「连番号折算」规则</b>：折算开关没打开，
            或者拿到的集列表构不出跨季边界（例如某一季没有集数据）。
          </li>
        </ol>
        <div class="mt-2">
          <b>自动加入的条目会自己出来</b>：系统记下了当时的判定前提（TMDB 季表 +「连番号折算」开关），
          之后每次识别到这部番都会免费比对一次——前提变了（多了新季、集数变了、刚打开折算开关）
          就自动解除并重新判定；前提没变则什么都不做，也不会去拉参照源。
          <b>手动加入的条目（以及升级前没有判定记录的老条目）永远不会被自动解除。</b>
        </div>
        <div class="mt-2">
          反过来，只要该番能生成规则（拆分类或连番号折算），就<b>不会</b>进黑名单；
          在工作台给这部番建/存一条规则，也会顺手把它移出黑名单。
          名称 / 年份 / 判定原因来自本地永久缓存与数据中心元数据，不联网；查不到显示「未收录」。
        </div>
      </div>
    </v-alert>

    <AsyncState
      :loading="store.blacklistLoading && !store.blacklistItems.length"
      :empty="!store.blacklistLoading && !store.blacklistItems.length"
      empty-icon="mdi-shield-off-outline"
      empty-title="黑名单为空"
      empty-description="上方输入 TMDB ID 手动添加，或等「自动生成规则」判定后自动加入"
    >
      <template #loading><v-skeleton-loader type="card@3" /></template>
      <div class="card-grid">
      <v-card v-for="item in store.blacklistItems" :key="item.tmdb_id" class="glass-card manage-card">
        <div class="manage-card__header">
          <div class="manage-card__title" :title="item.title || `TMDB ${item.tmdb_id}`">
            {{ item.title || `TMDB ${item.tmdb_id}` }}
          </div>
          <v-chip
            class="manage-card__badge"
            size="x-small"
            :color="item.has_meta ? 'success' : 'warning'"
            variant="tonal"
            label
          >
            {{ item.has_meta ? (item.is_custom ? '已收录 · 固定名' : '已收录') : '未收录' }}
          </v-chip>
        </div>

        <div class="manage-card__body">
          <div class="d-flex flex-column ga-1 min-width-0">
            <div class="manage-card__info">
              <span class="manage-card__info-label">TMDB</span>
              <span class="manage-card__info-value font-mono">{{ item.tmdb_id }}</span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">年份</span>
              <span class="manage-card__info-value">{{ item.year || '—' }}</span>
            </div>
            <div class="manage-card__info">
              <span class="manage-card__info-label">判定</span>
              <span class="manage-card__info-value">
                <v-chip size="x-small" :color="item.auto ? 'info' : 'grey'" variant="tonal" label class="mr-1">
                  {{ item.auto ? '自动' : '手动' }}
                </v-chip>
                <span class="text-medium-emphasis">
                  {{ item.auto ? '前提变了会自动解除' : '只有人能删' }}
                </span>
              </span>
            </div>
            <div v-if="item.auto && item.reason_label" class="manage-card__info">
              <span class="manage-card__info-label">原因</span>
              <span class="manage-card__info-value">{{ item.reason_label }}</span>
            </div>
            <div v-if="item.auto && item.at" class="manage-card__info">
              <span class="manage-card__info-label">加入</span>
              <span class="manage-card__info-value">{{ item.at }}</span>
            </div>
          </div>
        </div>

        <v-card-actions class="manage-card__actions">
          <v-spacer />
          <v-btn
            size="small"
            variant="tonal"
            color="primary"
            prepend-icon="mdi-shield-refresh-outline"
            :loading="store.blacklistRechecking === item.tmdb_id"
            :disabled="store.blacklistRechecking !== null && store.blacklistRechecking !== item.tmdb_id"
            @click="store.recheckBlacklist(item.tmdb_id)"
          >
            重新评估
          </v-btn>
          <v-btn
            size="small"
            variant="tonal"
            color="error"
            prepend-icon="mdi-delete-outline"
            @click="store.removeBlacklist(item.tmdb_id)"
          >
            移出黑名单
          </v-btn>
        </v-card-actions>
      </v-card>
      </div>
    </AsyncState>

    <!-- 无限滚动哨兵 -->
    <div ref="blacklistSentinelRef" style="min-height: 1px">
      <div v-if="store.blacklistLoadingMore" class="text-center pa-4">
        <v-progress-circular indeterminate size="24" class="mr-2" />加载中...
      </div>
      <div v-else-if="!store.blacklistHasMore && store.blacklistItems.length" class="text-center pa-4 text-caption text-medium-emphasis">
        已全部加载（共 {{ store.blacklistTotal }} 个）
      </div>
    </div>
  </div>
</template>

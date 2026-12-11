<script setup lang="ts">
/**
 * DownloadTaskDialog — 通用「推送到下载客户端」弹框
 *
 * 点击下载时弹出：选择下载客户端（自动带出默认保存路径）+ 保存路径（可浏览）+ 分类 + 标签，
 * 确认后交给调用方传入的 submit 回调执行真正的推送。弹框内统一处理 busy / 成功失败提示。
 *
 * 用法（命令式）：
 *   const dl = ref<InstanceType<typeof DownloadTaskDialog> | null>(null)
 *   <DownloadTaskDialog ref="dl" :clients="clients" :submit="pushDownload" />
 *   dl.value?.open({ url: item.link, title: item.title, context: item })
 *
 * submit 回调返回 { ok, message }；ok=true 时自动提示成功并关闭。
 */
import { computed, nextTick, ref, watch } from 'vue'
import { clientsApi } from '@/api'
import { useNotification } from '@/composables'
import { DialogTitle } from '@/components/common'
import FolderBrowserModal from '@/views/organizer/FolderBrowserModal.vue'
import ResourceProcessDialog from './ResourceProcessDialog.vue'

defineOptions({ name: 'DownloadTaskDialog' })

interface DownloadSubmitPayload {
  clientId: string
  url: string
  savePath?: string
  category?: string
  tags?: string
  context?: unknown
}

interface DownloadOpenOptions {
  url: string
  title?: string
  defaultClientId?: string
  defaultSavePath?: string
  defaultCategory?: string
  defaultTags?: string
  context?: unknown
}

const props = withDefaults(defineProps<{
  /** 可选的客户端列表；不传则弹框内部自行拉取 */
  clients?: any[]
  /** 必填：真正执行推送的回调 */
  submit: (payload: DownloadSubmitPayload) => Promise<{ ok: boolean; message?: string }>
  /** 弹框标题 */
  title?: string
  /** 成功提示文案（submit 未返回 message 时使用） */
  successMessage?: string
}>(), {
  clients: () => [],
  title: '推送到下载客户端',
  successMessage: '已推送到下载客户端',
})

const { success, error: showError } = useNotification()

const show = ref(false)
const busy = ref(false)
const loadingClients = ref(false)

const clientList = ref<any[]>([])
const clientId = ref('')
const savePath = ref('')
const category = ref('')
const tags = ref('')
const resourceTitle = ref('')
const resourceUrl = ref('')
const context = ref<unknown>(undefined)
/** 用户是否手动改过路径：改过则切客户端不再覆盖 */
const pathTouched = ref(false)

const showFolderBrowser = ref(false)
const processDialog = ref<InstanceType<typeof ResourceProcessDialog> | null>(null)

const effectiveClients = computed<any[]>(() =>
  props.clients?.length ? props.clients : clientList.value,
)
const clientItems = computed(() =>
  effectiveClients.value.map((c: any) => ({ title: `${c.name}（${c.type || 'qbittorrent'}）`, value: c.id })),
)
const selectedClient = computed<any | null>(
  () => effectiveClients.value.find((c: any) => c.id === clientId.value) || null,
)
const isCd2 = computed(() => String(selectedClient.value?.type || '').toLowerCase() === 'cd2')
const browseVia = computed<'local' | 'cd2'>(() => (isCd2.value ? 'cd2' : 'local'))

async function ensureClients() {
  if (props.clients?.length || clientList.value.length) return
  loadingClients.value = true
  try {
    clientList.value = (await clientsApi.getClients()) || []
  } catch {
    /* 拉取失败时弹框展示空态，不阻塞 */
  } finally {
    loadingClients.value = false
  }
}

function pickDefaultClient(preferred?: string): string {
  const list = effectiveClients.value
  if (!list.length) return ''
  if (preferred && list.some((c: any) => c.id === preferred)) return preferred
  const def = list.find((c: any) => c.is_default)
  if (def) return def.id
  return list[0].id
}

function applyClientDefaultPath(id: string) {
  const c = effectiveClients.value.find((x: any) => x.id === id)
  savePath.value = c?.default_save_path || ''
}

async function open(opts: DownloadOpenOptions) {
  resourceUrl.value = opts.url || ''
  resourceTitle.value = opts.title || ''
  context.value = opts.context
  category.value = opts.defaultCategory || ''
  tags.value = opts.defaultTags || ''
  pathTouched.value = false
  clientId.value = ''
  savePath.value = ''
  show.value = true

  await ensureClients()
  clientId.value = pickDefaultClient(opts.defaultClientId)

  if (opts.defaultSavePath) {
    savePath.value = opts.defaultSavePath
    pathTouched.value = true
  } else {
    applyClientDefaultPath(clientId.value)
  }
}

function close() {
  if (busy.value) return
  show.value = false
}

watch(clientId, (id, old) => {
  if (!show.value || id === old) return
  // 用户没手动改过路径时，随下载客户端切换带出默认保存路径
  if (!pathTouched.value) applyClientDefaultPath(id)
})

function onPathInput() {
  pathTouched.value = true
}

function onFolderSelected(path: string) {
  savePath.value = path
  pathTouched.value = true
}

async function confirm() {
  if (!clientId.value) {
    showError('请选择下载客户端')
    return
  }
  if (!resourceUrl.value) {
    showError('下载链接为空')
    return
  }
  busy.value = true
  try {
    const r = await props.submit({
      clientId: clientId.value,
      url: resourceUrl.value,
      savePath: savePath.value.trim() || undefined,
      category: isCd2.value ? undefined : category.value.trim() || undefined,
      tags: isCd2.value ? undefined : tags.value.trim() || undefined,
      context: context.value,
    })
    if (r?.ok) {
      success(r.message || props.successMessage)
      show.value = false
    } else {
      showError(r?.message || '推送失败')
    }
  } catch (e: any) {
    showError(e?.message || '请求失败')
  } finally {
    busy.value = false
  }
}

async function openProcess() {
  const ctx: any = context.value || {}
  const current = {
    title: resourceTitle.value || ctx.title || '',
    link: resourceUrl.value || ctx.link || '',
    description: ctx.description || null,
    guid: ctx.guid || null,
    fallback_link: ctx.fallback_link || null,
    size: ctx.size ?? null,
  }
  // 单条进入处理（批量在资源搜索页勾选后走各自的批量入口）
  show.value = false
  await nextTick()
  processDialog.value?.open([current])
}

defineExpose({ open, close })
</script>

<template>
  <v-dialog v-model="show" max-width="560">
    <v-card class="glass-card">
      <DialogTitle icon="mdi-download" icon-color="primary" :title="props.title" @close="close" />
      <v-divider />

      <v-card-text class="pa-4 d-flex flex-column ga-3">
        <div v-if="resourceTitle" class="text-body-2">
          <span class="text-medium-emphasis">即将下载：</span>
          <span class="font-weight-bold word-break-all">{{ resourceTitle }}</span>
        </div>

        <v-progress-linear v-if="loadingClients" indeterminate />

        <v-select
          v-model="clientId"
          :items="clientItems"
          label="下载客户端"
          variant="outlined"
          density="compact"
          hide-details
          :menu-props="{ maxHeight: 320 }"
        >
          <template #no-data>
            <span class="text-caption">未配置下载客户端，请先到「系统设置 → 下载客户端管理」添加</span>
          </template>
        </v-select>

        <v-text-field
          v-model="savePath"
          label="保存路径（留空用下载客户端默认）"
          variant="outlined"
          density="compact"
          hide-details
          append-inner-icon="mdi-folder-open-outline"
          @click:append-inner="showFolderBrowser = true"
          @update:model-value="onPathInput"
        />

        <div v-if="!isCd2" class="d-flex ga-2">
          <v-text-field v-model="category" label="分类（选填）" variant="outlined" density="compact" hide-details />
          <v-text-field v-model="tags" label="标签（选填）" variant="outlined" density="compact" hide-details />
        </div>
        <div v-else class="text-caption text-medium-emphasis">
          CloudDrive2 为离线下载，仅支持保存路径（云盘目录）。
        </div>
      </v-card-text>

      <v-divider />
      <v-card-actions class="pa-4">
        <v-spacer />
        <v-btn variant="tonal" prepend-icon="mdi-tune-variant" :disabled="busy" @click="openProcess">
          进入处理
        </v-btn>
        <v-btn variant="tonal" prepend-icon="mdi-close" :disabled="busy" @click="close">取消</v-btn>
        <v-btn variant="tonal" color="primary" prepend-icon="mdi-download" :loading="busy" :disabled="!clientId" @click="confirm">
          确认下载
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>

  <!-- 保存目录浏览（复用现有目录浏览弹窗） -->
  <FolderBrowserModal
    v-model="showFolderBrowser"
    :via="browseVia"
    title="选择保存目录"
    :initial-path="savePath"
    @select="onFolderSelected"
  />

  <!-- 通用资源处理（进入处理） -->
  <ResourceProcessDialog ref="processDialog" />
</template>

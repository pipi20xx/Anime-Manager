/**
 * useResourceProcess — 通用资源处理流程的状态与动作。
 *
 * 资源在选择阶段就已确定（搜索页勾选批量 / 单条进入），弹框内不再二次选择：
 *  - open(candidates) 直接进入处理并自动逐条识别；
 *  - 批量按「同一部作品」处理：身份取第一个识别结果，全局统一、可改；
 *  - 每条资源只保留自己的集号与文件清单，集数偏移全局统一。
 * 与 AniBT 无关，只调 /api/resource/*。
 */
import { computed, reactive, ref } from 'vue'

import { clientsApi, resourceApi } from '@/api'
import type {
  ResourceCandidate,
  ResourceDownloadResult,
  ResourceManifest,
} from '@/api/resource'
import { useNotification } from './useNotification'

export interface FileOverrideState {
  episode: number | null
  skip: boolean
  /** 是否用户手动改过集号：true 时不再叠加集数偏移。 */
  manual: boolean
}

export interface ProcessItem {
  key: string
  title: string
  link: string
  fallbackLink: string | null
  description: string | null
  guid: string | null
  selected: boolean
  recognized: boolean
  recognizing: boolean
  facts: Record<string, any>
  logs: string[]
  expanded: boolean
  loading: boolean
  manifest: ResourceManifest | null
  expandError: string
  fileOverrides: Record<string, FileOverrideState>
  result: ResourceDownloadResult | null
}

/** 批量共享的作品身份（取第一个识别结果为准）。 */
export interface BatchIdentity {
  title: string
  media_type: string
  season: number
  tmdb_id: string
  bgm_id: string
}

export interface ProcessSettings {
  clientId: string
  savePath: string
  category: string
  tags: string
  manifest: boolean
  episodeOffset: number
}

function keyOf(c: { guid?: string | null; link?: string }): string {
  return c.guid || c.link || ''
}

export function useResourceProcess() {
  const { success, error: showError, warning } = useNotification()

  const show = ref(false)
  const preparing = ref(false)
  const submitting = ref(false)
  const items = reactive<ProcessItem[]>([])
  const clients = ref<any[]>([])

  const identity = reactive<BatchIdentity>({
    title: '',
    media_type: 'tv',
    season: 1,
    tmdb_id: '',
    bgm_id: '',
  })

  const settings = reactive<ProcessSettings>({
    clientId: '',
    savePath: '',
    category: 'Anime',
    tags: '',
    manifest: true,
    episodeOffset: 0,
  })

  const recognizedCount = computed(() => items.filter((i) => i.recognized).length)

  function makeItem(c: ResourceCandidate): ProcessItem {
    return {
      key: keyOf(c),
      title: c.title || '',
      link: c.link || '',
      fallbackLink: c.fallback_link || null,
      description: c.description || null,
      guid: c.guid || null,
      selected: true,
      recognized: false,
      recognizing: false,
      facts: {},
      logs: [],
      expanded: false,
      loading: false,
      manifest: null,
      expandError: '',
      fileOverrides: {},
      result: null,
    }
  }

  async function loadClients() {
    try {
      clients.value = (await clientsApi.getClients()) || []
    } catch {
      clients.value = []
    }
    const last = localStorage.getItem('apm_resource_last_client')
    const pick = clients.value.find((c: any) => c.id === last) || clients.value[0]
    if (pick) {
      settings.clientId = pick.id
      settings.savePath = pick.default_save_path || ''
    }
  }

  function resetIdentity() {
    identity.title = ''
    identity.media_type = 'tv'
    identity.season = 1
    identity.tmdb_id = ''
    identity.bgm_id = ''
  }

  /** 用单个资源的识别结果作为整批共享身份。 */
  function applyIdentityFromItem(base: ProcessItem) {
    const f = base.facts || {}
    identity.title = f.title || base.title || ''
    identity.media_type = f.media_type === 'movie' ? 'movie' : 'tv'
    identity.season = Number.isFinite(Number(f.season)) ? Number(f.season) : 1
    identity.tmdb_id = f.tmdb_id != null ? String(f.tmdb_id) : ''
    identity.bgm_id = f.bgm_id != null ? String(f.bgm_id) : ''
  }

  /** 打开处理弹框：candidates 为已选定的资源，直接进入并自动识别。 */
  function open(candidates: ResourceCandidate[]) {
    items.splice(0, items.length)
    resetIdentity()
    settings.episodeOffset = 0
    for (const c of candidates || []) items.push(makeItem(c))
    show.value = true
    void loadClients()
    if (items.length) void recognizeTargets([...items])
  }

  function close() {
    if (preparing.value || submitting.value) return
    show.value = false
  }

  /** 逐条自动识别、边识别边回填；第一条识别到身份的作为整批身份。 */
  async function recognizeTargets(targets: ProcessItem[]) {
    preparing.value = true
    let identitySet = false
    for (const it of targets) {
      it.recognizing = true
      try {
        const res = await resourceApi.prepare([
          {
            title: it.title,
            link: it.link,
            description: it.description,
            guid: it.guid,
            fallback_link: it.fallbackLink,
          },
        ])
        const r = (res.results || [])[0]
        if (r) {
          it.recognized = !!r.recognized
          it.facts = r.facts || {}
          it.logs = r.logs || []
        }
      } catch (e: any) {
        it.logs = [e?.message || '识别失败']
      } finally {
        it.recognizing = false
      }
      if (!identitySet && (it.facts?.tmdb_id || it.facts?.bgm_id)) {
        applyIdentityFromItem(it)
        identitySet = true
      }
    }
    if (!identitySet && items[0]) applyIdentityFromItem(items[0])
    preparing.value = false
  }

  async function loadManifest(item: ProcessItem) {
    if (item.manifest || item.loading) return
    item.loading = true
    item.expandError = ''
    try {
      item.manifest = await resourceApi.expand(item.link)
    } catch (e: any) {
      item.expandError = e?.message || '获取种子文件清单失败'
    } finally {
      item.loading = false
    }
  }

  function toggleExpand(item: ProcessItem) {
    item.expanded = !item.expanded
    if (item.expanded && !item.manifest) void loadManifest(item)
  }

  /** 把共享身份覆盖到单条资源的 facts 上（身份统一、集号保留自身）。 */
  function composeFacts(item: ProcessItem): Record<string, any> {
    const facts: Record<string, any> = { ...(item.facts || {}) }
    if (identity.title) facts.title = identity.title
    if (identity.media_type) facts.media_type = identity.media_type
    if (identity.season != null) facts.season = identity.season
    const tid = String(identity.tmdb_id || '').trim()
    const bid = String(identity.bgm_id || '').trim()
    if (tid) {
      facts.tmdb_id = tid
      delete facts.bgm_id
    } else if (bid) {
      facts.bgm_id = Number(bid) || bid
      delete facts.tmdb_id
    }
    return facts
  }

  function buildFileOverrides(item: ProcessItem) {
    const map = item.fileOverrides || {}
    const offset = settings.episodeOffset || 0
    const isMovie = item.facts?.media_type === 'movie'
    const result: { rel_path: string; episode: number | null; skip: boolean }[] = []

    if (item.manifest?.files?.length) {
      for (const file of item.manifest.files) {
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
        // 加载清单即固化：即使未手改，也按文件名解析出的集号（+全局偏移）逐文件下发，
        // 让它成为整理侧的权威值，从而不再依赖顶层识别集号 / 合集区间对齐。电影不写文件集号。
        if (!isMovie && file.episode_guess !== null && file.episode_guess !== undefined) {
          result.push({ rel_path: file.rel_path, episode: file.episode_guess + offset, skip: false })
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

  /** 提交下载；返回是否全部成功。 */
  async function submit(): Promise<boolean> {
    const targets = [...items]
    if (!settings.clientId) {
      warning('请先选择下载客户端')
      return false
    }
    if (!targets.length) {
      warning('没有可处理的资源')
      return false
    }
    const hasIdentity =
      !!identity.tmdb_id ||
      !!identity.bgm_id ||
      targets.some((i) => !!i.facts?.tmdb_id || !!i.facts?.bgm_id)
    if (!hasIdentity) {
      warning('请先填写 TMDB ID 或 BGM ID')
      return false
    }
    submitting.value = true
    try {
      const res = await resourceApi.download({
        client_id: settings.clientId,
        save_path: settings.savePath || undefined,
        category: settings.category || undefined,
        tags: settings.tags || undefined,
        manifest: settings.manifest,
        items: targets.map((i) => ({
          link: i.link,
          fallback_link: i.fallbackLink,
          guid: i.guid,
          title: i.title,
          facts: composeFacts(i),
          episode_offset: settings.episodeOffset || 0,
          file_overrides: buildFileOverrides(i),
        })),
      })
      const byKey = new Map<string, ResourceDownloadResult>()
      for (const r of res.results || []) byKey.set(r.guid || r.title, r)
      for (const it of targets) it.result = byKey.get(it.key) || null

      const list = res.results || []
      const ok = list.filter((r) => r.ok).length
      const failed = list.length - ok
      if (failed === 0) success(`已提交 ${ok} 个下载`)
      else if (ok === 0) showError('全部提交失败')
      else warning(`成功 ${ok} 个，失败 ${failed} 个`)
      localStorage.setItem('apm_resource_last_client', settings.clientId)
      return failed === 0
    } catch (e: any) {
      showError(e?.message || '提交下载失败')
      return false
    } finally {
      submitting.value = false
    }
  }

  return {
    // state
    show,
    preparing,
    submitting,
    items,
    clients,
    identity,
    settings,
    recognizedCount,
    // actions
    open,
    close,
    loadManifest,
    toggleExpand,
    submit,
  }
}

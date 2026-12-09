/**
 * AniBT API — 番剧种子浏览（详情页「搜索 AniBT」）
 */
import { api } from './client'

export interface AniBtSeed {
  guid: string | null
  title: string
  link: string
  fallback_link?: string | null
  size?: number | null
  pub_date?: string
  group_slug?: string | null
  group_name?: string
  episode?: string | null
  /** 站点原始集号（未做本季归一前），用于界面小字显示「原号 / 排序」。 */
  episode_raw?: string | null
  is_batch?: boolean
  media_type?: string | null
  resolution?: string | null
  subtitle?: string | null
  source?: string | null
  video_encode?: string | null
  audio_encode?: string | null
  platform?: string | null
  year?: string | null
  facts?: Record<string, any>
}

export interface AniBtGroup {
  group_slug?: string | null
  group_name: string
  count: number
  latest_pub_date?: string
  seeds: AniBtSeed[]
}

export interface AniBtSeedsResponse {
  success: boolean
  bgm_id: number
  base_url?: string
  fetched_url?: string
  groups: AniBtGroup[]
  total: number
  truncated: boolean
}

export interface AniBtFile {
  rel_path: string
  size: number
  ext: string
  kind: string
  episode_guess?: number | null
}

export interface AniBtFileOverride {
  rel_path: string
  episode?: number | null
  skip?: boolean
}

export interface AniBtManifest {
  success?: boolean
  info_hash: string
  root_name: string
  single_file: boolean
  files: AniBtFile[]
  video_count: number
  subtitle_count: number
  total_size: number
}

export interface AniBtDownloadItem {
  link: string
  fallback_link?: string | null
  guid?: string | null
  title: string
  facts?: Record<string, any>
  file_overrides?: AniBtFileOverride[]
}

export interface AniBtDownloadRequest {
  client_id: string
  save_path?: string
  category?: string
  tags?: string
  manifest?: boolean
  episode_offset?: number
  title?: string
  media_type?: string
  season?: number
  tmdb_id?: string
  seeds: AniBtDownloadItem[]
}

export interface AniBtDownloadResult {
  guid: string
  title: string
  ok: boolean
  adopted: boolean
  info_hash: string | null
  message: string
}

export const anibtApi = {
  /** 拉取该番种子（默认全组；complete=true 且带 group_slug 时按单组补全） */
  getSeeds: (bgmId: number | string, opts?: { group_slug?: string; complete?: boolean }) =>
    api.get<AniBtSeedsResponse>(`/api/anibt/anime/${bgmId}/seeds`, { params: opts }),

  /** 展开单个种子的文件清单 */
  expandSeed: (bgmId: number | string, link: string) =>
    api.post<AniBtManifest>(`/api/anibt/anime/${bgmId}/seeds/expand`, { link }),

  /** 一次性推送选中种子（种子清单模式默认开启） */
  downloadSeeds: (bgmId: number | string, body: AniBtDownloadRequest) =>
    api.post<{ success: boolean; results: AniBtDownloadResult[] }>(`/api/anibt/anime/${bgmId}/download`, body),
}

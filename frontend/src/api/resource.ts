/**
 * 通用资源处理 API — 搜索资源 → 识别 → 推送（写种子清单）
 *
 * 与 AniBT 完全独立：只用后端 /api/resource/* 通用接口。
 */
import { api } from './client'

export interface ResourceCandidate {
  title: string
  link: string
  description?: string | null
  guid?: string | null
  fallback_link?: string | null
  size?: number | null
}

export interface ResourceFile {
  rel_path: string
  size: number
  ext: string
  kind: string
  episode_guess?: number | null
}

export interface ResourceManifest {
  success?: boolean
  info_hash: string
  root_name: string
  single_file: boolean
  files: ResourceFile[]
  video_count: number
  subtitle_count: number
  total_size: number
}

export interface ResourceFileOverride {
  rel_path: string
  episode?: number | null
  skip?: boolean
}

export interface ResourcePrepareResult {
  guid: string
  title: string
  link: string
  fallback_link?: string | null
  size?: number | null
  recognized: boolean
  facts: Record<string, any>
  logs: string[]
}

export interface ResourceDownloadItem {
  link: string
  fallback_link?: string | null
  guid?: string | null
  title: string
  facts?: Record<string, any>
  episode_offset?: number
  file_overrides?: ResourceFileOverride[]
}

export interface ResourceDownloadRequest {
  client_id: string
  save_path?: string
  category?: string
  tags?: string
  manifest?: boolean
  items: ResourceDownloadItem[]
}

export interface ResourceDownloadResult {
  guid: string
  title: string
  ok: boolean
  info_hash: string | null
  message: string
}

export const resourceApi = {
  /** 批量识别资源标题 */
  prepare: (items: ResourceCandidate[]) =>
    api.post<{ success: boolean; results: ResourcePrepareResult[] }>('/api/resource/prepare', { items }),

  /** 手填 BGM / TMDB 补全识别事实 */
  identity: (body: { bangumi_id?: number; tmdb_id?: string; media_type?: string }) =>
    api.post<{ success: boolean; facts: Record<string, any> }>('/api/resource/identity', body),

  /** 展开单个资源的文件清单 */
  expand: (link: string) =>
    api.post<ResourceManifest>('/api/resource/expand', { link }),

  /** 批量推送选中的资源（种子清单模式默认开启） */
  download: (body: ResourceDownloadRequest) =>
    api.post<{ success: boolean; ok_count: number; results: ResourceDownloadResult[] }>(
      '/api/resource/download',
      body,
    ),
}

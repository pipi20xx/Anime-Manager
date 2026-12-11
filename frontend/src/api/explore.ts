/**
 * Explore API — 番剧探索
 */
import { api } from './client'

export const exploreApi = {
  /** 获取筛选配置（按数据源） */
  getConfig: (source?: string) =>
    api.get<any>('/api/explore/config', { params: source ? { source } : undefined }),

  /** 通用发现查询 */
  getList: (params?: Record<string, any>) => api.get<any>('/api/explore/list', { params }),

  /** 手动综合搜索（按所选数据源搜索 TMDB 和/或 Bangumi） */
  search: (keyword: string, sources?: string[]) =>
    api.get<any>('/api/explore/search', {
      params: {
        keyword,
        ...(sources && sources.length ? { sources: sources.join(',') } : {}),
      },
    }),
}

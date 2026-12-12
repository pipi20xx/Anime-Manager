/**
 * Subscription API — RSS 订阅接口
 */
import { api } from './client'

// 订阅列表在多处被同时拉取（探索页、详情页、日历等）：同一时刻只发一次请求，
// 多组件复用同一个 in-flight Promise，避免重复请求突发（请求完成后即清空，保证数据新鲜）。
let subscriptionsInFlight: Promise<any> | null = null
function getSubscriptionsDeduped(): Promise<any> {
  if (!subscriptionsInFlight) {
    subscriptionsInFlight = api.get<any>('/api/subscriptions').finally(() => {
      subscriptionsInFlight = null
    })
  }
  return subscriptionsInFlight
}

export const subscriptionApi = {
  // --- Feeds ---
  getFeeds: () => api.get<any>('/api/feeds'),
  saveFeed: (body: any) => api.post<any>('/api/feeds', body),
  deleteFeed: (id: number) => api.delete<any>(`/api/feeds/${id}`),
  getFeedItems: (id: number) => api.get<any>(`/api/feeds/${id}/items`),
  resetFeedHistory: (id: number) => api.post<any>(`/api/feeds/${id}/reset`),
  syncJackettFeeds: () => api.post<any>('/api/feeds/sync-jackett'),

  // --- Rules ---
  getRules: () => api.get<any>('/api/rules'),
  saveRule: (body: any) => api.post<any>('/api/rules', body),
  reorderRules: (ruleIds: number[]) => api.post<any>('/api/rules/reorder', { rule_ids: ruleIds }),
  deleteRule: (id: number) => api.delete<any>(`/api/rules/${id}`),
  getRuleHistory: (ruleId: number) => api.get<any>(`/api/rules/${ruleId}/history`),
  getAllRuleHistory: (params?: { limit?: number; offset?: number; rule_ids?: string; keyword?: string }) => {
    const qs = new URLSearchParams()
    if (params?.limit) qs.set('limit', String(params.limit))
    if (params?.offset) qs.set('offset', String(params.offset))
    if (params?.rule_ids) qs.set('rule_ids', params.rule_ids)
    if (params?.keyword) qs.set('keyword', params.keyword)
    const q = qs.toString()
    return api.get<any>(`/api/rules/history/all${q ? `?${q}` : ''}`)
  },

  // --- Actions ---
  runNow: () => api.post<any>('/api/rss/run'),
  retryRecognition: () => api.post<any>('/api/rss/recognition/retry'),
  clearRecognitionCache: () => api.post<any>('/api/rss/recognition/clear'),
  getDownloadHistory: () => api.get<any>('/api/rss/history'),
  saveDownloadHistory: (body: any) => api.post<any>('/api/rss/history', body),
  deleteDownloadHistory: (guid: string) => api.delete<any>(`/api/rss/history/${guid}`),
  previewRule: (body: any) => api.post<any>('/api/rss/preview', body),

  // --- Detect Tasks ---
  getDetectTasks: () => api.get<any>('/api/detect/tasks'),
  saveDetectTask: (body: any) => api.post<any>('/api/detect/tasks', body),
  previewDetect: (body: any) => api.post<any>('/api/detect/preview', body),
  detectAndSubscribe: (body: any) => api.post<any>('/api/detect/subscribe', body),
  subscribeDetectShow: (body: any) => api.post<any>('/api/detect/subscribe-show', body),
  deleteDetectTask: (taskId: string) => api.delete<any>(`/api/detect/tasks/${taskId}`),
  runDetectTask: (taskId: string) => api.post<any>(`/api/detect/tasks/${taskId}/run`),

  // --- Subscriptions ---
  getSubscriptions: getSubscriptionsDeduped,
  saveSubscription: (body: any) => api.post<any>('/api/subscriptions', body),
  deleteSubscription: (id: number) => api.delete<any>(`/api/subscriptions/${id}`),
  clearAllSubscriptions: () => api.delete<any>('/api/subscriptions/clear_all'),
  getSubscriptionEpisodes: (subId: number) => api.get<any>(`/api/subscriptions/${subId}/episodes`),
  clearSubscriptionEpisodes: (subId: number) => api.delete<any>(`/api/subscriptions/${subId}/episodes`),
  fillSubscription: (subId: number) => api.post<any>(`/api/subscriptions/${subId}/fill`),
  jackettFill: (subId: number, indexer?: string) => api.post<any>(`/api/subscriptions/${subId}/fill`, { indexer }),

  // --- Subscription Templates ---
  getTemplates: () => api.get<any>('/api/subscriptions/templates'),
  saveTemplate: (body: any) => api.post<any>('/api/subscriptions/templates', body),
  deleteTemplate: (id: number) => api.delete<any>(`/api/subscriptions/templates/${id}`),

  // --- Subscription History（订阅历史） ---
  getSubscriptionHistory: (params: Record<string, any> = {}) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.set(k, String(v))
    })
    const q = qs.toString()
    return api.get<any>(`/api/subscription-history/events${q ? `?${q}` : ''}`)
  },
  getSubscriptionHistoryStats: (params: Record<string, any> = {}) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.set(k, String(v))
    })
    const q = qs.toString()
    return api.get<any>(`/api/subscription-history/stats${q ? `?${q}` : ''}`)
  },
  getSubscriptionHistoryEvent: (id: number) => api.get<any>(`/api/subscription-history/events/${id}`),
  getSubscriptionHistoryTimeline: (params: { tmdb_id?: string; bgm_id?: string; limit?: number }) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.set(k, String(v))
    })
    return api.get<any>(`/api/subscription-history/timeline?${qs.toString()}`)
  },
  getSubscriptionEpisodeStates: (params: { tmdb_id?: string; bgm_id?: string; media_type?: string }) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.set(k, String(v))
    })
    return api.get<any>(`/api/subscription-history/states?${qs.toString()}`)
  },

  // --- TMDB Blocklist ---
  getTmdbBlocklist: () => api.get<any>('/api/tmdb-blocklist'),
  addTmdbBlocklistItem: (body: any) => api.post<any>('/api/tmdb-blocklist', body),
  updateTmdbBlocklistItem: (id: number, body: any) => api.put<any>(`/api/tmdb-blocklist/${id}`, body),
  removeTmdbBlocklistItem: (id: number) => api.delete<any>(`/api/tmdb-blocklist/${id}`),
}

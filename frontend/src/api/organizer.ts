/**
 * Organizer API — 文件整理接口
 */
import { api, apiFetch, apiStream } from './client'

/**
 * 批量删除文件请求体
 * - mode=ext：delete_extensions 为空 → 删除所有文件
 * - mode=name：delete_names 支持 * ? 通配符，无通配符时按完整文件名匹配（不区分大小写）
 * - mode=duplicate：清理重复副本（去掉 (1)、- 副本 等标记后与原文件同名者）
 * - exclude_extensions 三种模式都生效，优先级最高；为空 → 不排除任何文件
 */
export type BatchDeleteMode = 'ext' | 'name' | 'duplicate'

/** 重复副本清理选项（仅 mode=duplicate 生效） */
export interface BatchDeleteDuplicateOptions {
  /** 保留策略：original=保留原文件（推荐）；newest/oldest=按修改时间；largest=按体积 */
  keep_policy?: 'original' | 'newest' | 'oldest' | 'largest'
  /** 仅当同目录确实存在去掉副本标记后的原文件时才清理（推荐开启） */
  require_original?: boolean
  /** 仅删除与原文件大小一致的副本（推荐开启） */
  same_size_only?: boolean
}

export interface BatchDeleteFilesBody {
  path: string
  /** 删除模式，默认 ext */
  mode?: BatchDeleteMode
  delete_extensions?: string[]
  delete_names?: string[]
  exclude_extensions?: string[]
  duplicate_options?: BatchDeleteDuplicateOptions
  /** 是否递归处理子文件夹，默认 true */
  recursive?: boolean
}

export const organizerApi = {
  /** 列出目录文件 */
  listFiles: (body: { path: string; recursive?: boolean }) =>
    api.post<any>('/api/files/list', body),

  /** 删除文件或目录 */
  deleteFile: (body: { path: string }) =>
    api.post<any>('/api/files/delete', body),

  /** 复制到 / 移动到指定目录（conflict_policy: 0=覆盖 1=自动重命名 2=跳过） */
  transferFiles: (body: {
    paths: string[]
    dest_dir: string
    action: 'move' | 'copy'
    conflict_policy: number
  }) => api.post<any>('/api/files/transfer', body),

  /** 重命名文件或目录 */
  renameFile: (body: { path: string; new_name: string }) =>
    api.post<any>('/api/files/rename', body),

  /** 获取文件详情 */
  getFileInfo: (body: { path: string }) =>
    api.post<any>('/api/files/info', body),

  /** 扫描空文件夹（预览，不删除） */
  scanEmptyDirs: (body: { path: string; ignore_patterns?: string[] }) =>
    api.post<any>('/api/files/scan_empty_dirs', body),

  /** 清理空文件夹 */
  cleanEmptyDirs: (body: { path: string; ignore_patterns?: string[] }) =>
    api.post<any>('/api/files/clean_empty_dirs', body),

  /** 批量删除：按扩展名 / 文件名 / 重复副本扫描待删除的文件（预览，不删除） */
  scanFilesByExt: (body: BatchDeleteFilesBody) =>
    api.post<any>('/api/files/scan_files_by_ext', body),

  /** 批量删除：按扩展名 / 文件名 / 重复副本删除文件 */
  deleteFilesByExt: (body: BatchDeleteFilesBody) =>
    api.post<any>('/api/files/delete_files_by_ext', body),

  /** 重命名预览 */
  renamePreview: (body: any) =>
    api.post<any>('/api/rename/preview', body),

/** 启动后台整理任务 */
startBackground: (body: any, opts?: { dry_run?: boolean }) =>
  api.post<any>('/api/organize/start_background', body, { params: opts }),

  /** 获取后台任务列表 */
  getBackgroundTasks: () =>
    api.get<any>('/api/organize/background_tasks'),

  /** 停止后台任务 */
  stopBackgroundTask: (taskId: string) =>
    api.get<any>(`/api/organize/stop`, { params: { task_id: taskId } }),

  /** 删除后台任务记录 */
  deleteBackgroundTask: (taskId: string) =>
    api.delete<any>(`/api/organize/background_tasks/${taskId}`),

  /** 获取整理配置 */
  getConfig: () => api.get<any>('/api/config'),

  /** 保存整理配置 */
  saveConfig: (body: any) => api.post<any>('/api/config', body),

  /** 仅保存整理任务排序（轻量，不触发监控重载） */
  sortTasks: (ids: string[]) => api.post<any>('/api/organizer/sort', { kind: 'tasks', ids }),

  /** 仅保存重命名规则排序（轻量，不触发监控重载） */
  sortRules: (ids: string[]) => api.post<any>('/api/organizer/sort', { kind: 'rules', ids }),

  // --- 整理历史 ---
  /** 分页获取整理历史（与数据中心元数据资产同款 page/page_size，返回 {items,total,page,page_size}） */
  getHistory: (params?: { page?: number; page_size?: number; status?: string; search?: string; days?: number; start_date?: string; end_date?: string }) =>
    api.get<{ items: any[]; total: number; page: number; page_size: number }>('/api/organize/history', { params }),

  /** 获取整理历史统计（状态分布 + 今日新增/今日失败，支持与列表一致的状态/搜索/时间筛选） */
  getHistoryStats: (params?: { status?: string; search?: string; days?: number; start_date?: string; end_date?: string }) =>
    api.get<{ by_status: Record<string, number>; total: number; today_total: number; today_failed: number }>('/api/organize/history/stats', { params }),

  /** 删除单条整理历史 */
  deleteHistory: (historyId: number, deleteFile = false) =>
    api.delete<any>(`/api/organize/history/${historyId}`, { params: { delete_file: deleteFile } }),

  /** 清空整理历史 */
  clearHistory: () =>
    api.delete<any>('/api/organize/history/clear'),

  /** 重试单条整理历史 */
  retryHistory: (historyId: number) =>
    api.post<any>(`/api/organize/history/${historyId}/retry`),

  /** 按整理历史生成 STRM（单条传 history_ids；批量传 select_all + 筛选条件） */
  strmLinkHistory: (body: { history_ids?: number[]; select_all?: boolean; status?: string; search?: string; days?: number; start_date?: string; end_date?: string; count_only?: boolean }) =>
    api.post<any>('/api/organize/history/strm_link', body),

  // --- CD2 秒传重试队列 ---
  /** 分页获取秒传重试队列 */
  getRapidRetryList: (params?: { limit?: number; offset?: number; status?: string }) =>
    api.get<any>('/api/organize/rapid_retry', { params }),

  /** 删除单条秒传重试记录 */
  deleteRapidRetry: (recordId: number) =>
    api.delete<any>(`/api/organize/rapid_retry/${recordId}`),

  /** 手动立即重试秒传记录 */
  retryRapidRetry: (recordId: number) =>
    api.post<any>(`/api/organize/rapid_retry/${recordId}/retry`),

  /** 清空已完成/失败的秒传重试记录 */
  clearFinishedRapidRetry: () =>
    api.delete<any>('/api/organize/rapid_retry/finished'),

  /** 单项全流程重算 */
  recalculateItem: (body: any) =>
    api.post<any>('/api/organize/recalculate', body),

  // --- Stream-based execution (for FileBrowser) ---
  /** Ad-hoc 流式整理 (dry_run) — 返回 Response 流 */
  streamAdhoc: (body: any, params?: { dry_run?: boolean }) =>
    apiStream('/api/organize/stream_adhoc', {
      method: 'POST',
      params: { dry_run: params?.dry_run ?? true },
      body,
    }),

  /** 流式执行整理 (返回 Response 流) */
  streamExecute: (body: any) =>
    apiStream('/api/organize/execute', { method: 'POST', body }),
}

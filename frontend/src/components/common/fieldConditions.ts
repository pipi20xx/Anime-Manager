/**
 * 媒体规格匹配条件（8 字段）的唯一来源。
 *
 * - SPEC_FIELDS：标准 filter_* 字段列表（key=表单字段，field=识别字段，label=中文措辞）
 * - SPEC_FIELD_LABELS：识别字段 → 中文措辞
 *
 * 全站所有「规格匹配条件」的字段列表与措辞都从这里取，
 * 避免多个表单各自维护一份造成不同步。
 */
export interface FieldConditionDef {
  key: string
  field: string
  label: string
}

export const SPEC_FIELDS: FieldConditionDef[] = [
  { key: 'filter_res', field: 'resolution', label: '分辨率' },
  { key: 'filter_team', field: 'team', label: '制作组' },
  { key: 'filter_source', field: 'source', label: '介质来源' },
  { key: 'filter_codec', field: 'video_encode', label: '视频编码' },
  { key: 'filter_audio', field: 'audio_encode', label: '音频编码' },
  { key: 'filter_sub', field: 'subtitle', label: '字幕语言' },
  { key: 'filter_effect', field: 'video_effect', label: '视频特效' },
  { key: 'filter_platform', field: 'platform', label: '发布平台' },
]

export const SPEC_FIELD_LABELS: Record<string, string> = Object.fromEntries(
  SPEC_FIELDS.map((f) => [f.field, f.label]),
)

/**
 * 排除项前缀。存储串中带该前缀的值表示「排除」（不要匹配）。
 * 与后端 rss_core/field_match.EXCLUDE_PREFIX 保持一致。
 * 例："1080p, !720p" = 只要 1080p，且不要 720p。
 */
export const CONDITION_EXCLUDE_PREFIX = '!'

/**
 * 把含排除项的条件串格式化，支持自定义「值的格式化函数」（如把 ID 翻译成名称）。
 * 例：formatConditionValueWith('16,!35', s => translate(s)) -> '<16名称>；排除 <35名称>'
 */
export function formatConditionValueWith(
  raw: string | null | undefined,
  map?: (s: string) => string,
): string {
  if (!raw) return ''
  const parts = String(raw).split(/[,，]/).map((s) => s.trim()).filter(Boolean)
  const includes = parts.filter((p) => !p.startsWith(CONDITION_EXCLUDE_PREFIX))
  const excludes = parts
    .filter((p) => p.startsWith(CONDITION_EXCLUDE_PREFIX))
    .map((p) => p.slice(CONDITION_EXCLUDE_PREFIX.length).trim())
    .filter(Boolean)
  const fmt = map || ((s: string) => s)
  const segs: string[] = []
  if (includes.length) segs.push(fmt(includes.join(',')))
  if (excludes.length) segs.push(`排除 ${fmt(excludes.join(','))}`)
  return segs.join('；')
}

/**
 * 把含排除项的条件存储串格式化为可读文本，供卡片/摘要展示。
 * 例：'1080p,!720p' -> '1080p；排除 720p'
 */
export function formatConditionValue(raw?: string | null): string {
  return formatConditionValueWith(raw)
}



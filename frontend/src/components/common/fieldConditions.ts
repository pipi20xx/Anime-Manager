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

<script setup lang="ts">
/**
 * FieldConditionSelect — 媒体规格匹配条件输入
 *
 * 多选 combobox: 点开选规范值, 也可手输列表外的值 (回车添加)。
 * modelValue 为后端约定的逗号分隔字符串, 组件内部与数组互转。
 *
 * 「包含 / 排除」共用同一个 modelValue 字符串:
 * - 排除值在存储串中以 '!' 前缀标记 (如 "1080p, !720p"), 与后端 field_match 一致;
 * - mode="include"(默认) 只读写不带 '!' 的值; mode="exclude" 只读写带 '!' 的值,
 *   展示时去掉 '!' 前缀。因此同一个字段可同时挂「包含」「排除」两个输入框。
 *
 * 制作组（team）特殊处理：AniBT 站点字幕组排在前面，并在显示名后标注「（anibt）」，
 * 方便用户识别站点来源。注意选中值始终保存「纯组名」（不带（anibt）标注），
 * 否则后端匹配识别结果的 team 时会因多了后缀而匹配失败。
 *
 * 实现要点：v-model 始终是「纯字符串数组」，不要用 {title,value} 对象做 items，
 * 否则当前 Vuetify 的 v-combobox 多选会把对象回传进模型，join 后变成 [object Object]。
 * 这里用「显示名 ↔ 存储值」映射：展示层加后缀，存储层保持纯组名。
 */
import { computed, onMounted } from 'vue'
import { useFieldOptions } from '@/composables/useFieldOptions'
import { CONDITION_EXCLUDE_PREFIX } from './fieldConditions'

const props = withDefaults(defineProps<{
  /** 选项字段名 (resolution/team/source/video_encode/audio_encode/subtitle/video_effect/platform) */
  field: string
  label: string
  modelValue?: string | null
  placeholder?: string
  /** 输入模式: include=包含(默认), exclude=排除 */
  mode?: 'include' | 'exclude'
}>(), { modelValue: '', placeholder: '选择或输入, 可多个', mode: 'include' })

const emit = defineEmits<{ (e: 'update:modelValue', v: string | null): void }>()

const { options, load } = useFieldOptions()
onMounted(() => { load() })

const ANIBT_SUFFIX = '（anibt）'

/** 属于 AniBT 站点目录的组名集合 */
const anibtSet = computed(() => new Set(options.value['team_anibt'] || []))

/** 存储值 → 展示名（制作组里属于 AniBT 的加后缀；其余原样） */
function valueToDisplay(value: string): string {
  if (props.field === 'team' && anibtSet.value.has(value)) return `${value}${ANIBT_SUFFIX}`
  return value
}

/** 展示名 → 存储值（用于把用户选中的展示名还原成纯值） */
const displayToValue = computed<Record<string, string>>(() => {
  const map: Record<string, string> = {}
  for (const name of options.value[props.field] || []) {
    map[valueToDisplay(name)] = name
  }
  return map
})

/** 下拉选项：纯字符串（展示名） */
const items = computed<string[]>(() => (options.value[props.field] || []).map(valueToDisplay))

/** 把 modelValue 拆成 (包含值, 排除值)，排除值已去掉 '!' 前缀 */
function splitEntries(raw: string | null | undefined): { includes: string[]; excludes: string[] } {
  const includes: string[] = []
  const excludes: string[] = []
  for (const part of String(raw || '').split(',').map(s => s.trim()).filter(Boolean)) {
    if (part.startsWith(CONDITION_EXCLUDE_PREFIX)) {
      const v = part.slice(CONDITION_EXCLUDE_PREFIX.length).trim()
      if (v) excludes.push(v)
    } else {
      includes.push(part)
    }
  }
  return { includes, excludes }
}

/** 把 (包含值, 排除值) 拼回存储串；排除值加 '!' 前缀；都为空返回 null */
function joinEntries(includes: string[], excludes: string[]): string | null {
  const parts = [...includes, ...excludes.map(v => CONDITION_EXCLUDE_PREFIX + v)]
  return parts.length ? parts.join(', ') : null
}

/** v-model 始终为纯字符串数组：按 mode 只取对应一侧，写回时保留另一侧 */
const selected = computed<string[]>({
  get: () => {
    const { includes, excludes } = splitEntries(props.modelValue)
    const vals = props.mode === 'exclude' ? excludes : includes
    return vals.map(valueToDisplay)
  },
  set: (v: string[]) => {
    const values = (v || []).map(display => displayToValue.value[display] ?? display)
    const { includes, excludes } = splitEntries(props.modelValue)
    emit('update:modelValue', props.mode === 'exclude'
      ? joinEntries(includes, values)
      : joinEntries(values, excludes))
  },
})
</script>

<template>
  <v-combobox
    v-model="selected"
    :items="items"
    :label="label"
    :placeholder="selected.length ? undefined : placeholder"
    multiple
    chips
    closable-chips
    variant="outlined"
    density="compact"
    hide-no-data
    hide-selected
    clearable
  />
</template>

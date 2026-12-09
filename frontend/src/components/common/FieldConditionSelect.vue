<script setup lang="ts">
/**
 * FieldConditionSelect — 媒体规格匹配条件输入
 *
 * 多选 combobox: 点开选规范值, 也可手输列表外的值 (回车添加)。
 * modelValue 为后端约定的逗号分隔字符串, 组件内部与数组互转。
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

const props = withDefaults(defineProps<{
  /** 选项字段名 (resolution/team/source/video_encode/audio_encode/subtitle/video_effect/platform) */
  field: string
  label: string
  modelValue?: string | null
  placeholder?: string
}>(), { modelValue: '', placeholder: '选择或输入, 可多个' })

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

/** v-model 始终为纯字符串数组：get 转展示名用于 chips，set 还原为纯值后落库 */
const selected = computed<string[]>({
  get: () => {
    const vals = props.modelValue
      ? String(props.modelValue).split(',').map(s => s.trim()).filter(Boolean)
      : []
    return vals.map(valueToDisplay)
  },
  set: (v: string[]) => {
    if (!v || !v.length) { emit('update:modelValue', null); return }
    const values = v.map(display => displayToValue.value[display] ?? display)
    emit('update:modelValue', values.join(', '))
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

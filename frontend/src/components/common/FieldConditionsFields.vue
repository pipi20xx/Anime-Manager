<script setup lang="ts">
/**
 * FieldConditionsFields — 媒体规格匹配条件（8 字段块）
 *
 * 全站唯一共用组件：订阅 / 下载规则 / 探测任务 / 订阅预设 / TMDB 屏蔽列表 都引用它，
 * 避免各处各自维护一份字段列表造成措辞不同步。
 *
 * form: 承载各字段的响应式对象（直接在其上读写）。
 * fields: 可选自定义字段列表 [{key, field, label}]，默认使用标准 filter_* 8 字段。
 * cols: 每行列数，1 = 每字段一行，2 = 每行两个字段。
 */
import { computed } from 'vue'
import FieldConditionSelect from './FieldConditionSelect.vue'
import { SPEC_FIELDS } from './fieldConditions'

const DEFAULT_FIELDS = SPEC_FIELDS

const props = withDefaults(defineProps<{
  form: Record<string, any>
  /** 自定义字段列表；默认使用标准 filter_* 8 字段 */
  fields?: { key: string; field: string; label: string }[]
  /** 每行显示列数：1 = 每字段一行，2 = 每行两个字段 */
  cols?: 1 | 2
  /** 区块标题（全站统一默认「识别解析匹配条件」） */
  title?: string
  /** 标题右侧的副提示 */
  hint?: string
}>(), { fields: undefined, cols: 2, title: '识别解析匹配条件', hint: '留空表示不限制' })

const fieldList = computed(() => props.fields ?? DEFAULT_FIELDS)
</script>

<template>
  <div>
    <div class="text-subtitle-2 font-weight-medium mb-2">
      {{ props.title }}
      <span v-if="props.hint" class="text-caption text-medium-emphasis ml-1">{{ props.hint }}</span>
    </div>
    <v-row density="compact">
      <v-col v-for="f in fieldList" :key="f.key" cols="12" :sm="props.cols === 1 ? 12 : 6">
        <FieldConditionSelect v-model="props.form[f.key]" :field="f.field" :label="f.label" />
      </v-col>
    </v-row>
  </div>
</template>

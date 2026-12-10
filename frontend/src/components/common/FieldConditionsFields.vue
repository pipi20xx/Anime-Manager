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
 *
 * 每个字段同时提供「包含」与「排除」：整块分成「包含」「排除」两个分区，
 * 各自列出全部 8 个字段（对应原来「必须包含 / 不能包含」分成两处的做法）。
 * 二者共用同一个存储串：排除值以 '!' 前缀存储（与后端 field_match 一致），
 * 因此无需新增字段/接口。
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
}>(), { fields: undefined, cols: 2, title: '识别解析匹配条件', hint: '包含=白名单，排除=黑名单；留空不限' })

const fieldList = computed(() => props.fields ?? DEFAULT_FIELDS)
</script>

<template>
  <div>
    <div class="text-subtitle-2 font-weight-medium mb-2">
      {{ props.title }}
      <span v-if="props.hint" class="text-caption text-medium-emphasis ml-1">{{ props.hint }}</span>
    </div>

    <!-- 包含（白名单：有值时条目须命中其一） -->
    <div class="d-flex align-center ga-2 mb-2 mt-1">
      <v-chip size="x-small" color="success" variant="tonal" label>包含</v-chip>
      <span class="text-caption text-medium-emphasis">有值时须命中其一</span>
    </div>
    <v-row density="compact">
      <v-col v-for="f in fieldList" :key="`inc-${f.key}`" cols="12" :sm="props.cols === 1 ? 12 : 6">
        <FieldConditionSelect v-model="props.form[f.key]" :field="f.field" :label="f.label" />
      </v-col>
    </v-row>

    <!-- 排除（黑名单：命中即过滤） -->
    <div class="d-flex align-center ga-2 mb-2 mt-4">
      <v-chip size="x-small" color="error" variant="tonal" label>排除</v-chip>
      <span class="text-caption text-medium-emphasis">命中即过滤</span>
    </div>
    <v-row density="compact">
      <v-col v-for="f in fieldList" :key="`exc-${f.key}`" cols="12" :sm="props.cols === 1 ? 12 : 6">
        <FieldConditionSelect
          v-model="props.form[f.key]"
          :field="f.field"
          :label="f.label"
          mode="exclude"
        />
      </v-col>
    </v-row>
  </div>
</template>

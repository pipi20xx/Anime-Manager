<script setup lang="ts">
/**
 * DraggableCardGrid — 通用「可拖拽排序」卡片网格
 *
 * 统一封装此前在多个页面各写一份的「v-row/v-col + 原生拖拽事件 + drag-sorting/drag-over 样式」，
 * 让「整理任务 / 重命名规则 / 二级分类规则 / 下载规则」等页面共用同一套拖拽交互，便于维护。
 *
 * 用法：
 *   <DraggableCardGrid :items="rules" item-key="id" :persist="persistRuleOrder" @sort="onSort">
 *     <template #default="{ item: rule, index, draggingIndex }">
 *       <v-card ... :class="{ 'hover-lift': draggingIndex === -1 }"
 *               @click="draggingIndex === -1 && openEdit(index)">...</v-card>
 *     </template>
 *   </DraggableCardGrid>
 *
 * 约定：组件内部用 useDragSort（HTML5 原生拖拽），排序完成后 emit('sort', newList)。
 *       传入 persist（异步持久化函数）后，组件会统一 await 持久化并在成功/失败时弹提示，
 *       这样所有页面的「拖拽排序」通知文案完全一致（persistSuccessText / persistErrorText 可覆盖）。
 */
import { useDragSort, useNotification } from '@/composables'

defineOptions({ name: 'DraggableCardGrid' })

const { success, error: showError } = useNotification()

const props = withDefaults(defineProps<{
  /** 要渲染的列表 */
  items: any[]
  /** 作为 :key 的字段名，缺省 'id'；取不到时回退 index */
  itemKey?: string
  /** v-col 断点，默认移动端单列、>=sm 双列、>=md 三列 */
  cols?: string | number
  sm?: string | number
  md?: string | number
  /** 禁用拖拽（如加载中） */
  disabled?: boolean
  /** 异步持久化回调；提供后组件负责统一弹出保存结果通知 */
  persist?: (items: any[]) => Promise<any> | any
  /** 排序保存成功文案 */
  persistSuccessText?: string
  /** 排序保存失败文案 */
  persistErrorText?: string
}>(), {
  itemKey: 'id',
  cols: '12',
  sm: 6,
  md: 4,
  disabled: false,
  persist: undefined,
  persistSuccessText: '排序已保存',
  persistErrorText: '排序保存失败',
})

const emit = defineEmits<{ sort: [items: any[]] }>()

// 不可变模式：getter 取 props.items，排序后通过 emit 交父组件替换数组；
// 若配置了 persist，则由组件统一 await 持久化并提示（文案全站一致）。
const { dragIndex, dragOverIndex, onDragStart, onDragOver, onDragEnd } = useDragSort(
  () => props.items,
  {
    onSort: async (newList) => {
      emit('sort', newList!)
      if (!props.persist) return
      try {
        await props.persist(newList!)
        success(props.persistSuccessText)
      } catch {
        showError(props.persistErrorText)
      }
    },
  },
)

function getKey(item: any, index: number) {
  const k = item?.[props.itemKey]
  return k === undefined || k === null ? index : k
}
</script>

<template>
  <v-row>
    <v-col
      v-for="(item, index) in items"
      :key="getKey(item, index)"
      :cols="cols"
      :sm="sm"
      :md="md"
      :draggable="!disabled"
      :class="{ 'drag-sorting': dragIndex === index, 'drag-over': dragOverIndex === index }"
      @dragstart="!disabled && onDragStart(index, $event)"
      @dragover="!disabled && onDragOver(index, $event)"
      @dragend="!disabled && onDragEnd()"
    >
      <slot :item="item" :index="index" :dragging-index="dragIndex" />
    </v-col>
  </v-row>
</template>

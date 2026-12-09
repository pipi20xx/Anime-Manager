<script setup lang="ts">
/** 制作组卡片（一行一个）：整卡点击进入该组，“拼接获取完整数据”按钮独立。 */
import type { AniBtGroup } from '@/api/anibt'
import { formatDate } from '../format'

defineOptions({ name: 'AniBtGroupCard' })

withDefaults(defineProps<{
  group: AniBtGroup
  completing?: boolean
}>(), {
  completing: false,
})

defineEmits<{
  (e: 'enter'): void
  (e: 'complete'): void
}>()
</script>

<template>
  <v-card class="glass-card anibt-group-card" flat @click="$emit('enter')">
    <v-card-text class="d-flex align-center ga-3 flex-wrap">
      <v-icon icon="mdi-account-group-outline" color="primary" size="22" class="flex-shrink-0" />

      <div class="flex-grow-1" style="min-width: 0">
        <div class="text-subtitle-1 font-weight-bold text-truncate" :title="group.group_name">{{ group.group_name }}</div>
        <div class="d-flex flex-wrap align-center ga-1 mt-1">
          <span v-if="group.group_slug" class="text-caption mr-1">{{ group.group_slug }}</span>
          <v-chip size="x-small" variant="tonal" color="primary">{{ group.count }} 个种子</v-chip>
          <v-chip v-if="group.latest_pub_date" size="x-small" variant="tonal" prepend-icon="mdi-clock-outline">
            最新 {{ formatDate(group.latest_pub_date) }}
          </v-chip>
        </div>
      </div>

      <v-btn
        size="small"
        variant="outlined"
        prepend-icon="mdi-link-variant"
        class="flex-shrink-0"
        :loading="completing"
        @click.stop="$emit('complete')"
      >
        拼接获取完整数据
      </v-btn>
      <v-icon icon="mdi-chevron-right" size="20" class="flex-shrink-0" />
    </v-card-text>
  </v-card>
</template>

<style scoped>
.anibt-group-card {
  border-radius: var(--glass-radius, 12px);
  cursor: pointer;
  transition: box-shadow 0.15s ease;
}
.anibt-group-card:hover {
  box-shadow: var(--am-surface-hover-shadow);
}
</style>

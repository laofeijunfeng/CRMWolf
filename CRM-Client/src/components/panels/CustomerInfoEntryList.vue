<script setup lang="ts">
/**
 * CustomerInfoEntryList - 客户信息页签的入口清单（v2 纸面抽屉）
 *
 * 一行一个入口：图标底块 + 名称 + 一句摘要 + 行尾「＋」+ 箭头。点行在右栏（或窄视口整屏）打开对应清单；
 * 空行写「还没有」，整行可点 = 添加；无权限时没有「＋」也不留空位。摘要由宿主算好传入。
 */
import { EntryRow } from '@/components/ui/detail-sheet'
import type { CustomerInfoEntry, CustomerInfoEntryKey } from './customerInfoEntry'

export type { CustomerInfoEntry, CustomerInfoEntryKey }

defineProps<{
  rows: CustomerInfoEntry[]
}>()

const emit = defineEmits<{
  open: [key: CustomerInfoEntryKey]
  add: [key: CustomerInfoEntryKey]
}>()
</script>

<template>
  <div class="customer-info-entries" data-testid="customer-info-entries">
    <EntryRow
      v-for="row in rows"
      :key="row.key"
      :icon="row.icon"
      :label="row.label"
      :summary="row.summary === '' ? '还没有' : row.summary"
      :addable="row.addable"
      :add-label="row.addLabel"
      :interactive="row.interactive"
      :add-only="row.addOnly === true"
      :highlighted="row.highlighted"
      :data-entry-key="row.key"
      @click="emit('open', row.key)"
      @add="emit('add', row.key)"
    >
      <!-- 每行可挂一个具名「actions-<key>」插槽，在「＋」左侧放行内提示（如「未标决策人」） -->
      <template v-if="$slots[`actions-${row.key}`]" #actions>
        <slot :name="`actions-${row.key}`" />
      </template>
    </EntryRow>
  </div>
</template>

<style scoped lang="scss">
.customer-info-entries {
  display: flex;
  flex-direction: column;
}
</style>

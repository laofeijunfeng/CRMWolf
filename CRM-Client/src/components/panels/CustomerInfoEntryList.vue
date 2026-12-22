<script setup lang="ts">
/**
 * CustomerInfoEntryList - 客户信息页签的入口清单（v2 纸面抽屉）
 *
 * 一行一个入口：图标底块 + 名称 + 一句摘要 + 行尾「＋」+ 箭头。点行在右栏（或窄视口整屏）打开对应清单；
 * 空行写「还没有」，整行可点 = 添加；无权限时没有「＋」也不留空位。摘要由宿主算好传入。
 *
 * 入口按「人与关系 / 商务 / 交付与档案」分三组：每组一行小标题（caption + 数量），组间 12 + 发丝线 + 12；
 * 图标底块按对象类型上语气色（tone），当路标用——文字、线、徽标仍是黑灰。
 */
import { computed } from 'vue'
import { EntryRow } from '@/components/ui/detail-sheet'
import type { CustomerInfoEntry, CustomerInfoEntryGroup, CustomerInfoEntryKey } from './customerInfoEntry'

export type { CustomerInfoEntry, CustomerInfoEntryGroup, CustomerInfoEntryKey }

const props = defineProps<{
  rows: CustomerInfoEntry[]
}>()

const emit = defineEmits<{
  open: [key: CustomerInfoEntryKey]
  add: [key: CustomerInfoEntryKey]
}>()

const GROUP_ORDER: CustomerInfoEntryGroup[] = ['people', 'business', 'delivery']
const GROUP_LABELS: Record<CustomerInfoEntryGroup, string> = {
  people: '人与关系',
  business: '商务',
  delivery: '交付与档案',
}

// 只画有入口的组（权限把一组全收掉时不留空标题）
const groups = computed(() =>
  GROUP_ORDER.map((group) => ({ group, label: GROUP_LABELS[group], rows: props.rows.filter((row) => row.group === group) })).filter((entry) => entry.rows.length > 0),
)
</script>

<template>
  <div class="customer-info-entries" data-testid="customer-info-entries">
    <section v-for="entry in groups" :key="entry.group" class="customer-info-group" :data-group="entry.group" :aria-label="entry.label">
      <h3 class="customer-info-group__title">
        {{ entry.label }}<span class="customer-info-group__count"> · {{ entry.rows.length }}</span>
      </h3>
      <EntryRow
        v-for="row in entry.rows"
        :key="row.key"
        :icon="row.icon"
        :label="row.label"
        :summary="row.summary === '' ? '还没有' : row.summary"
        :addable="row.addable"
        :add-label="row.addLabel"
        :interactive="row.interactive"
        :add-only="row.addOnly === true"
        :highlighted="row.highlighted"
        :tone="row.tone"
        :data-entry-key="row.key"
        @click="emit('open', row.key)"
        @add="emit('add', row.key)"
      >
        <!-- 每行可挂一个具名「actions-<key>」插槽，在「＋」左侧放行内提示（如「未标决策人」） -->
        <template v-if="$slots[`actions-${row.key}`]" #actions>
          <slot :name="`actions-${row.key}`" />
        </template>
      </EntryRow>
    </section>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.customer-info-entries {
  display: flex;
  flex-direction: column;
}

.customer-info-group + .customer-info-group {
  margin-top: $space-3;
  padding-top: $space-3;
  border-top: 1px solid var(--hairline);
}

.customer-info-group__title {
  display: flex;
  align-items: center;
  gap: $space-1;
  margin: 0;
  padding: 0 $space-2 $space-1;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  font-weight: 500;
  color: hsl(var(--muted-foreground));
}

.customer-info-group__count {
  font-weight: 400;
  font-variant-numeric: tabular-nums;
}
</style>

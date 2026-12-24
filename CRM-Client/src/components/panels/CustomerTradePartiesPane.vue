<script setup lang="ts">
/**
 * CustomerTradePartiesPane - 客户交易主体的纸面清单（客户信息右栏，和联系人同一套表结构）
 *
 * 列：客户（可点进那个客户 + 默认）/ 城市 / 抬头 / 操作；行尾 设为默认 / 移除 悬停或聚焦才出现。
 */
import { Star, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { PaperList, type PaperColumn } from '@/components/ui/detail-sheet'
import type { TradePartyResponse } from '@/api/customer'

interface Props {
  tradeParties: TradePartyResponse[]
  canSetDefault?: boolean
  canRemove?: boolean
  canNavigate?: boolean
}

withDefaults(defineProps<Props>(), {
  canSetDefault: false,
  canRemove: false,
  canNavigate: false,
})

const emit = defineEmits<{
  'set-default': [tradePartyId: number]
  remove: [tradeParty: TradePartyResponse]
  'view-customer': [customerId: string]
}>()

const columns: PaperColumn[] = [
  { key: 'name', label: '客户', width: 'minmax(0, 1.6fr)' },
  { key: 'city', label: '城市', width: 'minmax(0, 1fr)' },
  { key: 'titles', label: '抬头', width: 'minmax(0, 0.7fr)' },
  { key: 'acts', label: '操作', width: '86px' },
]

const nameOf = (item: TradePartyResponse): string => item.trade_party.account_name
const cityOf = (item: TradePartyResponse): string => item.trade_party.city?.trim() || '-'
</script>

<template>
  <PaperList :columns="columns" :items="tradeParties" empty-text="还没有交易主体" data-testid="customer-trade-parties-paper">
    <template #row="{ item }">
      <span class="plist__stack">
        <button
          v-if="canNavigate"
          type="button"
          class="plist__name"
          :aria-label="`查看客户 ${nameOf(item)}`"
          @click="emit('view-customer', item.trade_party.id)"
        >
          {{ nameOf(item) }}
        </button>
        <span v-else class="plist__name">{{ nameOf(item) }}</span>
        <span v-if="item.is_default" class="plist__chips"><span class="plist__chip">默认</span></span>
      </span>
      <span class="plist__text">{{ cityOf(item) }}</span>
      <span class="plist__text tabular-nums">{{ item.invoice_title_count }} 个</span>
      <span class="plist__acts">
        <Button
          v-if="canSetDefault && !item.is_default"
          variant="ghost"
          size="icon-sm"
          :aria-label="`将 ${nameOf(item)} 设为默认交易主体`"
          @click="emit('set-default', item.id)"
        >
          <Star class="w-4 h-4" aria-hidden="true" />
        </Button>
        <Button
          v-if="canRemove"
          variant="ghost"
          size="icon-sm"
          :aria-label="`移除交易主体 ${nameOf(item)}`"
          @click="emit('remove', item)"
        >
          <Trash2 class="w-4 h-4" aria-hidden="true" />
        </Button>
      </span>
    </template>
  </PaperList>
</template>

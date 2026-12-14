<script setup lang="ts">
/**
 * CustomerTradePartiesPanel.vue - 客户「交易主体」卡片
 *
 * 沿用 ListCard 与发票抬头卡片的星标默认写法：默认项带「默认」徽标，非默认项用星标按钮设为默认，可移除。
 * 无障碍：所有图标按钮均有 aria-label
 */
import { Building2, Plus, Star, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import ListCard from '@/components/crmwolf/ListCard.vue'
import FieldHelpTip from '@/components/crmwolf/FieldHelpTip.vue'
import type { ActionConfig } from '@/components/crmwolf/tableRowActionTypes'
import type { TradePartyResponse } from '@/api/customer'

interface Props {
  tradeParties: TradePartyResponse[]
  loading?: boolean
  showAdd?: boolean
  canSetDefault?: boolean
  canRemove?: boolean
  canNavigate?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  showAdd: true,
  canSetDefault: true,
  canRemove: true,
  canNavigate: true,
})

const emit = defineEmits<{
  'add': []
  'set-default': [tradePartyId: number]
  'remove': [tradeParty: TradePartyResponse]
  'view-customer': [customerId: string]
}>()

const TITLE_HELP = '商机赢单后，合同、回款、发票默认使用这里的默认主体，每单可在商机里单独改'

const tradePartyName = (item: TradePartyResponse): string => item.trade_party.account_name

const tradePartyMeta = (item: TradePartyResponse): string => {
  const city = item.trade_party.city?.trim() ?? ''
  return [city, `抬头${item.invoice_title_count}个`].filter(part => part !== '').join(' · ')
}

const tradePartyRowActions = (item: TradePartyResponse): ActionConfig[] => [
  {
    label: '设为默认',
    icon: Star,
    visible: props.canSetDefault && !item.is_default,
    handler: () => emit('set-default', item.id)
  },
  {
    label: '移除',
    icon: Trash2,
    destructive: true,
    separator: true,
    visible: props.canRemove,
    handler: () => emit('remove', item)
  }
]
</script>

<template>
  <ListCard
    title="交易主体"
    :items="tradeParties"
    :loading="Boolean(loading)"
    empty-text="暂无交易主体"
    :row-actions="tradePartyRowActions"
  >
    <template #titleHelp>
      <FieldHelpTip label="交易主体说明">
        {{ TITLE_HELP }}
      </FieldHelpTip>
    </template>

    <template #headerActions>
      <Button v-if="showAdd" variant="outline" size="sm" @click="emit('add')">
        <Plus class="w-4 h-4 mr-1" aria-hidden="true" />
        添加交易主体
      </Button>
    </template>

    <template #itemMain="{ item }">
      <div class="flex items-center gap-2 min-w-0">
        <Building2 class="w-4 h-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        <button
          v-if="canNavigate"
          type="button"
          class="font-medium text-primary truncate text-left hover:underline"
          @click.stop="emit('view-customer', item.trade_party.id)"
        >
          {{ tradePartyName(item) }}
        </button>
        <span v-else class="font-medium text-foreground truncate">{{ tradePartyName(item) }}</span>
      </div>
    </template>

    <template #itemMeta="{ item }">
      <span>{{ tradePartyMeta(item) }}</span>
    </template>

    <template #itemBadges="{ item }">
      <Badge v-if="item.is_default" variant="secondary" class="text-xs">
        <Star class="w-3 h-3 mr-1" aria-hidden="true" />
        默认
      </Badge>
    </template>

    <template #itemActions="{ item }">
      <Button
        v-if="canSetDefault && !item.is_default"
        variant="ghost"
        size="sm"
        :aria-label="`将 ${tradePartyName(item)} 设为默认交易主体`"
        @click.stop="emit('set-default', item.id)"
      >
        <Star class="w-4 h-4" aria-hidden="true" />
      </Button>
      <Button
        v-if="canRemove"
        variant="ghost"
        size="sm"
        class="text-danger hover:text-danger"
        :aria-label="`移除交易主体 ${tradePartyName(item)}`"
        @click.stop="emit('remove', item)"
      >
        <Trash2 class="w-4 h-4" aria-hidden="true" />
      </Button>
    </template>
  </ListCard>
</template>

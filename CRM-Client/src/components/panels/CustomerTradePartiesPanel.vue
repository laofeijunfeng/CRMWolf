<script setup lang="ts">
/**
 * CustomerTradePartiesPanel.vue - 客户「交易主体」卡片
 *
 * 桌面：一行一个主体——名称点开对方客户、「默认」徽标，第二行城市与抬头数；非默认项行尾用星标设为默认，可移除。
 * 移动端（< 768px）沿用分行皮肤与「···」行菜单。
 */
import { Building2, Plus, Star, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { DetailGroup, DetailIconButton, DetailRecordRow, DetailRowList, type DetailGroupState } from '@/components/ui/detail-sheet'
import FieldHelpTip from '@/components/crmwolf/FieldHelpTip.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { ActionConfig } from '@/components/crmwolf/tableRowActionTypes'
import type { TradePartyResponse } from '@/api/customer'

interface Props {
  tradeParties: TradePartyResponse[]
  state?: DetailGroupState
  showAdd?: boolean
  canSetDefault?: boolean
  canRemove?: boolean
  canNavigate?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  state: 'ready',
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
  'retry': []
}>()

const isMobile = useMobileViewport()

const TITLE_HELP = '商机赢单后，合同、回款、发票默认使用这里的默认主体，每单可在商机里单独改'

const tradePartyName = (item: TradePartyResponse): string => item.trade_party.account_name

const tradePartyMeta = (item: TradePartyResponse): string => {
  const city = item.trade_party.city?.trim() ?? ''
  return [city, `抬头 ${item.invoice_title_count} 个`].filter(part => part !== '').join(' · ')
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
  <DetailGroup
    title="交易主体"
    :count="tradeParties.length"
    :icon="Building2"
    tone="brand"
    :state="state"
    mobile-card
    empty-text="还没有交易主体"
    :action-label="showAdd ? '添加交易主体' : undefined"
    :action-icon="Plus"
    @action="emit('add')"
    @retry="emit('retry')"
  >
    <template #titleHelp>
      <FieldHelpTip label="交易主体说明">
        {{ TITLE_HELP }}
      </FieldHelpTip>
    </template>

    <DetailRowList
      :items="tradeParties"
      :loading="state === 'loading'"
      empty-text="还没有交易主体"
      unit="个交易主体"
      :row-actions="tradePartyRowActions"
    >
      <template #itemMain="{ item }">
        <DetailRecordRow
          v-if="!isMobile"
          :name="tradePartyName(item)"
          :icon="Building2"
          tone="brand"
          :sub="tradePartyMeta(item)"
        >
          <template v-if="canNavigate" #name>
            <Button variant="link" class="h-auto min-w-0 whitespace-normal p-0 text-left font-semibold" @click="emit('view-customer', item.trade_party.id)">
              {{ tradePartyName(item) }}
            </Button>
          </template>
          <template #badges>
            <Badge v-if="item.is_default" variant="status" data-tone="neutral">默认</Badge>
          </template>
          <template v-if="(canSetDefault && !item.is_default) || canRemove" #actions>
            <DetailIconButton
              v-if="canSetDefault && !item.is_default"
              :icon="Star"
              :label="`将 ${tradePartyName(item)} 设为默认交易主体`"
              tip="设为默认"
              @click="emit('set-default', item.id)"
            />
            <DetailIconButton v-if="canRemove" :icon="Trash2" :label="`移除交易主体 ${tradePartyName(item)}`" tip="移除" @click="emit('remove', item)" />
          </template>
        </DetailRecordRow>
        <div v-else class="flex items-center gap-2 min-w-0">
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

      <!-- 移动端沿用分行皮肤 -->
      <template v-if="isMobile" #itemMeta="{ item }">
        <span>{{ tradePartyMeta(item) }}</span>
      </template>

      <template v-if="isMobile" #itemBadges="{ item }">
        <Badge v-if="item.is_default" variant="secondary" class="text-xs">
          <Star class="w-3 h-3 mr-1" aria-hidden="true" />
          默认
        </Badge>
      </template>
    </DetailRowList>
  </DetailGroup>
</template>

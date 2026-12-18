<script setup lang="ts">
/**
 * CustomerTradePartiesPanel.vue - 客户「交易主体」面板
 *
 * 纸面抽屉骨架：DetailGroup（标题 · 计数 + 添加入口）+ DetailRowList + RelationRow。
 * 沿用发票抬头卡片的星标默认写法：默认项带「默认」标记，非默认项用星标按钮设为默认，可移除；
 * 移动端（< 768px）沿用分行皮肤与「···」行菜单。
 * 无障碍：所有图标按钮均有 aria-label
 */
import { Building2, Star, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { DetailGroup, DetailRowList, RelationRow } from '@/components/ui/detail-sheet'
import FieldHelpTip from '@/components/crmwolf/FieldHelpTip.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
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

const isMobile = useMobileViewport()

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
  <DetailGroup
    title="交易主体"
    :count="tradeParties.length"
    mobile-card
    :action-label="showAdd ? '添加交易主体' : undefined"
    @action="emit('add')"
  >
    <template #titleHelp>
      <FieldHelpTip label="交易主体说明">
        {{ TITLE_HELP }}
      </FieldHelpTip>
    </template>

    <DetailRowList
      :items="tradeParties"
      :loading="Boolean(loading)"
      empty-text="还没有交易主体"
      plain-rows
      :row-actions="tradePartyRowActions"
    >
      <template #itemMain="{ item }">
        <RelationRow v-if="!isMobile" :meta="tradePartyMeta(item)">
          <template #name>
            <span class="flex min-w-0 items-center gap-space-2">
              <Building2 class="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              <button
                v-if="canNavigate"
                type="button"
                class="min-w-0 font-medium text-primary truncate text-left hover:underline"
                @click="emit('view-customer', item.trade_party.id)"
              >
                {{ tradePartyName(item) }}
              </button>
              <span v-else class="font-medium text-foreground truncate">{{ tradePartyName(item) }}</span>
              <Badge v-if="item.is_default" variant="secondary" class="text-xs">
                <Star class="w-3 h-3 mr-1" aria-hidden="true" />
                默认
              </Badge>
            </span>
          </template>
          <template v-if="(canSetDefault && !item.is_default) || canRemove" #actions>
            <Button
              v-if="canSetDefault && !item.is_default"
              variant="ghost"
              size="icon"
              class="h-7 w-7"
              :aria-label="`将 ${tradePartyName(item)} 设为默认交易主体`"
              @click="emit('set-default', item.id)"
            >
              <Star class="w-4 h-4" aria-hidden="true" />
            </Button>
            <Button
              v-if="canRemove"
              variant="ghost"
              size="icon"
              class="h-7 w-7"
              :aria-label="`移除交易主体 ${tradePartyName(item)}`"
              @click="emit('remove', item)"
            >
              <Trash2 class="w-4 h-4" aria-hidden="true" />
            </Button>
          </template>
        </RelationRow>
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

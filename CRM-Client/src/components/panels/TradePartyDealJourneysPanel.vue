<script setup lang="ts">
/**
 * TradePartyDealJourneysPanel.vue - 「替其他客户签约的业务旅程」只读卡片
 *
 * 列出主商机当前把本客户选为交易主体的旅程。旅程仍属于各自客户，这里只读：
 * 没有新建、复制，点一行由客户详情原地打开旅程详情。
 * 技术栈：shadcn-vue + base.css 设计令牌
 */
import { Building2 } from 'lucide-vue-next'
import AmountText from '@/components/crmwolf/AmountText.vue'
import ListCard from '@/components/crmwolf/ListCard.vue'
import FieldHelpTip from '@/components/crmwolf/FieldHelpTip.vue'
import type { BusinessJourneyListItem } from '@/api/dealJourney'
import { dealJourneyPurchaseTypeLabel } from '@/utils/dealJourney'

interface Props {
  journeys: BusinessJourneyListItem[]
  loading?: boolean
}

withDefaults(defineProps<Props>(), {
  loading: false
})

const emit = defineEmits<{
  view: [journey: BusinessJourneyListItem]
}>()

const TITLE_HELP = '合同跟这家客户签、款由它付、发票开给它（商机里的「交易主体」）。旅程属于对应客户，这里只读，不能新建、复制或推进。'
</script>

<template>
  <ListCard
    title="替其他客户签约的业务旅程"
    :items="journeys"
    :loading="Boolean(loading)"
    row-interactive
    @row-click="emit('view', $event)"
  >
    <template #titleHelp>
      <FieldHelpTip label="替其他客户签约的业务旅程说明">
        {{ TITLE_HELP }}
      </FieldHelpTip>
    </template>

    <template #itemMain="{ item }">
      <div class="min-w-0">
        <div class="font-medium text-foreground truncate">
          {{ item.name }}
        </div>
        <div class="flex items-center gap-1.5 text-caption text-muted-foreground truncate">
          <Building2 class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>客户 {{ item.customer_name }}</span>
        </div>
      </div>
    </template>

    <template #itemMeta="{ item }">
      <span>{{ item.current_board_stage_label }}</span>
      <span> · </span>
      <AmountText :value="item.amount" size="sm" tone="primary" />
      <span v-if="dealJourneyPurchaseTypeLabel(item.purchase_type) !== null">
        · {{ dealJourneyPurchaseTypeLabel(item.purchase_type) }}
      </span>
    </template>
  </ListCard>
</template>

<script setup lang="ts">
/**
 * TradePartyDealJourneysPanel.vue - 「替其他客户签约的业务旅程」只读面板
 *
 * 列出主商机当前把本客户选为交易主体的旅程。旅程仍属于各自客户，这里只读：
 * 没有新建、复制，点一行由客户详情原地打开旅程详情。
 * 桌面：白卡（标题 · 计数 + 说明），一行一条旅程——名称、阶段 · 替某客户签约、合同与回款进度、金额；超过 2 条原地展开。
 * 移动端（< 768px）沿用分行皮肤。
 */
import { Briefcase, Building2 } from 'lucide-vue-next'
import { formatCurrency } from '@/utils/format'
import AmountText from '@/components/crmwolf/AmountText.vue'
import FieldHelpTip from '@/components/crmwolf/FieldHelpTip.vue'
import { DetailGroup, DetailRecordRow, DetailRowList } from '@/components/ui/detail-sheet'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { BusinessJourneyListItem } from '@/api/dealJourney'
import { dealJourneyPurchaseTypeLabel } from '@/utils/dealJourney'
import JourneyPaymentMetricsSection from '@/components/business-journey/JourneyPaymentMetricsSection.vue'
import { hasJourneyPaymentMetricsSection, resolveJourneyPaymentMetrics } from '@/components/business-journey/businessJourneyMetrics'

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

const isMobile = useMobileViewport()

const EMPTY_TEXT = '还没有业务旅程'

const TITLE_HELP = '合同跟这家客户签、款由它付、发票开给它（商机里的「交易主体」）。旅程属于对应客户，这里只读，不能新建、复制或推进。'

/** 没有合同、没有回款计划或没有查看权限时显示「-」。 */
const NONE_TEXT = '-'

const formatMetricAmount = (value: number | null): string =>
  value === null ? NONE_TEXT : formatCurrency(value)

const formatMetricProgress = (item: BusinessJourneyListItem): string => {
  const progress = resolveJourneyPaymentMetrics(item).paymentProgress
  return progress === null ? NONE_TEXT : `${progress}%`
}
</script>

<template>
  <DetailGroup
    class="min-w-0"
    title="替其他客户签约的业务旅程"
    :count="journeys.length"
    :icon="Briefcase"
    tone="success"
    :state="loading && journeys.length === 0 ? 'loading' : 'ready'"
    :empty-text="EMPTY_TEXT"
    mobile-card
  >
    <template #titleHelp>
      <FieldHelpTip label="替其他客户签约的业务旅程说明">
        {{ TITLE_HELP }}
      </FieldHelpTip>
    </template>

    <DetailRowList
      :items="journeys"
      :empty-text="EMPTY_TEXT"
      :loading="Boolean(loading)"
      unit="条业务旅程"
      row-interactive
      @row-click="emit('view', $event)"
    >
      <template #itemMain="{ item }">
        <!-- 只读、不可复制 -->
        <DetailRecordRow
          v-if="!isMobile"
          :name="item.name"
          :icon="Briefcase"
          tone="success"
          :amount="formatCurrency(item.amount)"
          chevron
        >
          <template #sub>
            <span>{{ item.current_board_stage_label }} · 替{{ item.customer_name }}签约，款由它付</span>
            <span v-if="hasJourneyPaymentMetricsSection(item)" data-testid="trade-journey-metrics">
              合同 {{ formatMetricAmount(resolveJourneyPaymentMetrics(item).contractAmount) }}
              · 待回款 {{ formatMetricAmount(resolveJourneyPaymentMetrics(item).remainingAmount) }}
              · 回款进度 {{ formatMetricProgress(item) }}
            </span>
          </template>
        </DetailRecordRow>
        <template v-else>
          <div class="min-w-0">
            <div class="font-medium text-foreground truncate">
              {{ item.name }}
            </div>
            <div class="flex items-center gap-1.5 text-caption text-muted-foreground truncate">
              <Building2 class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>客户 {{ item.customer_name }}</span>
            </div>
          </div>
          <div
            v-if="hasJourneyPaymentMetricsSection(item)"
            class="mt-1.5"
          >
            <JourneyPaymentMetricsSection :source="item" :label-prefix="item.name" />
          </div>
        </template>
      </template>

      <template v-if="isMobile" #itemMeta="{ item }">
        <span>{{ item.current_board_stage_label }}</span>
        <span> · </span>
        <AmountText :value="item.amount" size="sm" tone="primary" />
        <span v-if="dealJourneyPurchaseTypeLabel(item.purchase_type) !== null">
          · {{ dealJourneyPurchaseTypeLabel(item.purchase_type) }}
        </span>
      </template>
    </DetailRowList>
  </DetailGroup>
</template>

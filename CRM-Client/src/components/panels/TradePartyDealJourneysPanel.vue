<script setup lang="ts">
/**
 * TradePartyDealJourneysPanel.vue - 「替其他客户签约的业务旅程」只读面板
 *
 * 列出主商机当前把本客户选为交易主体的旅程。旅程仍属于各自客户，这里只读：
 * 没有新建、复制，点一行由客户详情原地打开旅程详情。
 * 桌面：DetailGroup（标题 · 计数 + 说明）+ 入口行 EntryRow（两行摘要：阶段 · 金额 · 客户 / 替某客户签约，款由它付）；
 * 移动端（< 768px）沿用分行皮肤。
 * 技术栈：shadcn-vue + base.css 设计令牌
 */
import { Briefcase, Building2 } from 'lucide-vue-next'
import { formatCurrency } from '@/utils/format'
import { Empty, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import AmountText from '@/components/crmwolf/AmountText.vue'
import FieldHelpTip from '@/components/crmwolf/FieldHelpTip.vue'
import { DetailGroup, DetailRowList, EntryRow } from '@/components/ui/detail-sheet'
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
    mobile-card
  >
    <template #titleHelp>
      <FieldHelpTip label="替其他客户签约的业务旅程说明">
        {{ TITLE_HELP }}
      </FieldHelpTip>
    </template>

    <!-- 桌面：入口行，两行摘要；只读、不可复制。首屏加载沿用列表骨架 -->
    <div v-if="!isMobile && !(loading && journeys.length === 0)" role="list">
      <EntryRow
        v-for="item in journeys"
        :key="item.id"
        :icon="Briefcase"
        :label="item.name"
        tone="success"
        :summary="`${item.current_board_stage_label} · ${formatCurrency(item.amount)} · ${item.customer_name}`"
        layout="flow"
        interactive
        @click="emit('view', item)"
      >
        <template #summary>
          <span class="trade-journey-summary">
            <span class="trade-journey-summary__line">
              {{ item.current_board_stage_label }} · {{ formatCurrency(item.amount) }} · {{ item.customer_name }}
            </span>
            <span class="trade-journey-summary__note">替{{ item.customer_name }}签约，款由它付</span>
            <span
              v-if="hasJourneyPaymentMetricsSection(item)"
              class="trade-journey-summary__metrics"
              data-testid="trade-journey-metrics"
            >
              合同 {{ formatMetricAmount(resolveJourneyPaymentMetrics(item).contractAmount) }}
              · 待回款 {{ formatMetricAmount(resolveJourneyPaymentMetrics(item).remainingAmount) }}
              · 回款进度 {{ formatMetricProgress(item) }}
            </span>
          </span>
        </template>
      </EntryRow>
      <Empty v-if="journeys.length === 0" density="compact" class="w-full min-h-0 flex-row justify-start gap-space-2 px-space-2 py-space-1 text-left" role="status">
        <EmptyHeader>
          <EmptyTitle>{{ EMPTY_TEXT }}</EmptyTitle>
        </EmptyHeader>
      </Empty>
    </div>

    <!-- 手机 / 首屏加载：沿用分行皮肤与骨架 -->
    <DetailRowList
      v-else
      :items="journeys"
      :empty-text="EMPTY_TEXT"
      :loading="Boolean(loading)"
      row-interactive
      plain-rows
      @row-click="emit('view', $event)"
    >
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
        <div
          v-if="hasJourneyPaymentMetricsSection(item)"
          class="mt-1.5"
        >
          <JourneyPaymentMetricsSection :source="item" :label-prefix="item.name" />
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
    </DetailRowList>
  </DetailGroup>
</template>

<style scoped lang="scss">
// 两行摘要：入口行的摘要格默认单行截断，这里放两行，第二行小字说明签约关系
.trade-journey-summary {
  display: flex;
  flex-direction: column;
  min-width: 0;
  white-space: normal;
}

.trade-journey-summary__line,
.trade-journey-summary__note {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

// 第一行「阶段 · 金额 · 客户」是前景色（图 70 .l1）
.trade-journey-summary__line {
  color: hsl(var(--foreground));
  font-weight: 500;
}

.trade-journey-summary__note {
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
}

.trade-journey-summary__metrics {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
}
</style>

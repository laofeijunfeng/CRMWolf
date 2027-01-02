<script setup lang="ts">
/**
 * DealJourneysPanel.vue - 客户「业务旅程」页签里的清单
 *
 * 桌面：一张不带标题行的白卡，一行一条旅程——名称、阶段 · 进度、金额、复制商机；超过 2 条原地展开。
 * 「新建商机」在页签条右端（宿主放）。移动端（< 768px）沿用子面板卡片皮肤（标题 · 计数 + 行内「复制」按钮）。
 */
import { nextTick, watch } from 'vue'
import { Briefcase, Copy, Plus } from 'lucide-vue-next'
import { formatCurrency } from '@/utils/format'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import AmountText from '@/components/crmwolf/AmountText.vue'
import { DetailGroup, DetailIconButton, DetailRecordRow, DetailRowList } from '@/components/ui/detail-sheet'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { DealJourney } from '@/api/dealJourney'
import { dealJourneyPurchaseTypeLabel } from '@/utils/dealJourney'

interface Props {
  customerId: string
  journeys: DealJourney[]
  showAdd?: boolean
  canCopy?: boolean
  highlightedJourneyId?: string | null
  restoreFocusJourneyId?: string | null
}

const props = withDefaults(defineProps<Props>(), {
  showAdd: false,
  canCopy: false,
  highlightedJourneyId: null,
  restoreFocusJourneyId: null
})

const emit = defineEmits<{
  add: []
  view: [journeyPublicId: string]
  copy: [journey: DealJourney]
}>()

const isMobile = useMobileViewport()

const EMPTY_TEXT = '还没有业务旅程'

const handleAdd = (): void => {
  emit('add')
}

const handleView = (journey: DealJourney): void => {
  emit('view', journey.public_id)
}

const handleCopy = (journey: DealJourney): void => {
  emit('copy', journey)
}

watch(
  () => props.restoreFocusJourneyId,
  async (journeyId): Promise<void> => {
    if (journeyId === undefined || journeyId === null || journeyId === '') return
    await nextTick()
    const row = document.querySelector(`[data-list-card-row-id="${journeyId}"]`)
    if (row instanceof HTMLElement) row.focus()
  },
  { immediate: true }
)
</script>

<template>
  <DetailGroup
    class="min-w-0"
    title="业务旅程"
    :count="journeys.length"
    mobile-card
    :show-head="isMobile"
  >
    <template #action>
      <Tooltip v-if="showAdd">
        <TooltipTrigger as-child>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label="添加商机"
            @click="handleAdd"
          >
            <Plus class="w-4 h-4" aria-hidden="true" />
          </Button>
        </TooltipTrigger>
        <TooltipContent>添加商机</TooltipContent>
      </Tooltip>
    </template>

    <DetailRowList
      :items="journeys"
      :empty-text="EMPTY_TEXT"
      unit="条业务旅程"
      row-interactive
      :highlighted-item-id="highlightedJourneyId"
      @row-click="handleView"
    >
      <template #itemMain="{ item }">
        <DetailRecordRow
          v-if="!isMobile"
          :name="item.name"
          :icon="Briefcase"
          tone="success"
          :sub="`${item.current_board_stage_label} · 进度 ${item.cumulative_progress_percent}%`"
          :amount="formatCurrency(item.amount)"
          chevron
        >
          <template v-if="canCopy && item.primary_opportunity !== null" #actions>
            <DetailIconButton
              :icon="Copy"
              :label="`复制 ${item.name} 的商机`"
              tip="复制商机"
              data-testid="copy-customer-journey-opportunity"
              @click="handleCopy(item)"
            />
          </template>
        </DetailRecordRow>
        <span v-else class="font-medium text-foreground truncate">
          {{ item.name }}
        </span>
      </template>

      <!-- 移动端沿用分行皮肤与行内复制 -->
      <template v-if="isMobile" #itemMeta="{ item }">
        <span>{{ item.current_board_stage_label }}</span>
        <span> · </span>
        <AmountText :value="item.amount" size="sm" tone="primary" />
        <span v-if="dealJourneyPurchaseTypeLabel(item.purchase_type) !== null">
          · {{ dealJourneyPurchaseTypeLabel(item.purchase_type) }}
        </span>
      </template>

      <template v-if="isMobile" #itemActions="{ item }">
        <Button
          v-if="canCopy && item.primary_opportunity !== null"
          type="button"
          variant="ghost"
          size="sm"
          class="h-7 px-2 text-muted-foreground hover:text-foreground"
          data-testid="copy-customer-journey-opportunity"
          @click.stop="handleCopy(item)"
        >
          <Copy class="w-3.5 h-3.5 mr-1" aria-hidden="true" />
          复制
        </Button>
      </template>
    </DetailRowList>
  </DetailGroup>
</template>

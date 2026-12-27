<script setup lang="ts">
/**
 * DealJourneysPanel.vue - 业务旅程面板组件
 *
 * 桌面（v2 纸面抽屉）：不画分组标题——这一段就是页签里的清单，入口行直接排开
 * （图标片 + 名称 + 阶段 · 金额 · 进度 + 复制 + 箭头）；「新建商机」在页签条右端（宿主放）。
 * 移动端（< 768px）沿用子面板卡片皮肤（标题 · 计数 + 行内「复制」按钮）。
 * 技术栈：shadcn-vue + base.css 设计令牌
 */
import { computed, nextTick, ref, watch } from 'vue'
import { Briefcase, Copy, Plus } from 'lucide-vue-next'
import { formatCurrency } from '@/utils/format'
import { Button } from '@/components/ui/button'
import { Empty, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import AmountText from '@/components/crmwolf/AmountText.vue'
import { DetailGroup, DetailRowList, EntryRow } from '@/components/ui/detail-sheet'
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

/** 高亮行必须留在 DOM 里才能恢复焦点：有高亮旅程时不折叠 */
const collapse = computed<number | false>(() => (props.highlightedJourneyId !== null && props.highlightedJourneyId !== '' ? false : 4))

// 桌面入口行的折叠（默认 4 行 + 「还有 N 个」）；手机由 DetailRowList 自己处理
const expanded = ref(false)
const visibleJourneys = computed<DealJourney[]>(() => {
  if (collapse.value === false || expanded.value || props.journeys.length <= collapse.value) return props.journeys
  return props.journeys.slice(0, collapse.value)
})
const hiddenCount = computed<number>(() => props.journeys.length - visibleJourneys.value.length)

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

    <!-- 桌面（图 70）：入口行 = 图标片 + 名称（占一半）+ 阶段（500 前景）· 金额 · 进度 + 复制（仅有主商机时）+ 箭头 -->
    <template v-if="!isMobile">
      <EntryRow
        v-for="journey in visibleJourneys"
        :key="journey.id"
        :icon="Briefcase"
        :label="journey.name"
        tone="success"
        :summary="`${journey.current_board_stage_label} · ${formatCurrency(journey.amount)} · 进度 ${journey.cumulative_progress_percent}%`"
        layout="flow"
        interactive
        :highlighted="journey.id === highlightedJourneyId"
        :data-list-card-row-id="journey.id"
        @click="handleView(journey)"
      >
        <template #summary>
          <span class="journey-row__stage">{{ journey.current_board_stage_label }}</span>
          <span> · {{ formatCurrency(journey.amount) }} · 进度 {{ journey.cumulative_progress_percent }}%</span>
        </template>
        <template v-if="canCopy && journey.primary_opportunity !== null" #actions>
          <Tooltip>
            <TooltipTrigger as-child>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                data-testid="copy-customer-journey-opportunity"
                :aria-label="`复制 ${journey.name} 的商机`"
                @click="handleCopy(journey)"
              >
                <Copy class="w-4 h-4" aria-hidden="true" />
              </Button>
            </TooltipTrigger>
            <TooltipContent>复制商机</TooltipContent>
          </Tooltip>
        </template>
      </EntryRow>
      <Button
        v-if="hiddenCount > 0"
        type="button"
        variant="ghost"
        class="self-start"
        data-testid="deal-journeys-more"
        @click="expanded = true"
      >
        还有 {{ hiddenCount }} 个
      </Button>
      <Empty v-if="journeys.length === 0" density="compact" class="w-full min-h-0 flex-row justify-start gap-space-2 px-space-2 py-space-1 text-left" role="status">
        <EmptyHeader>
          <EmptyTitle class="text-body-strong font-semibold">{{ EMPTY_TEXT }}</EmptyTitle>
        </EmptyHeader>
      </Empty>
    </template>

    <!-- 移动端（< 768px）沿用分行皮肤与行内复制 -->
    <DetailRowList
      v-else
      :items="journeys"
      :empty-text="EMPTY_TEXT"
      row-interactive
      plain-rows
      :collapse="collapse"
      :highlighted-item-id="highlightedJourneyId"
      @row-click="handleView"
    >
      <template #itemMain="{ item }">
        <span class="font-medium text-foreground truncate">
          {{ item.name }}
        </span>
      </template>

      <template #itemMeta="{ item }">
        <span>{{ item.current_board_stage_label }}</span>
        <span> · </span>
        <AmountText :value="item.amount" size="sm" tone="primary" />
        <span v-if="dealJourneyPurchaseTypeLabel(item.purchase_type) !== null">
          · {{ dealJourneyPurchaseTypeLabel(item.purchase_type) }}
        </span>
      </template>

      <template #itemActions="{ item }">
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

<style scoped lang="scss">
// 摘要里的阶段是前景色 500，其余保持次要色（设计稿 .jgrow__sum .num）
.journey-row__stage {
  color: hsl(var(--foreground));
  font-weight: 500;
}
</style>

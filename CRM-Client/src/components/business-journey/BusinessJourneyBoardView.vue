<script setup lang="ts">
import { computed } from 'vue'
import { RefreshCw, UserRound } from 'lucide-vue-next'
import { AmountText, DataViewStatePanel, StatusBadge, type DataViewState } from '@/components/crmwolf'
import FeedbackAlert from '@/components/crmwolf/FeedbackAlert.vue'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent } from '@/components/ui/card'
import { Empty, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Skeleton } from '@/components/ui/skeleton'
import type {
  BusinessJourneyBoardCard,
  BusinessJourneyBoardResponse
} from '@/schemas/dealJourney'
import { isBusinessJourneyEndStage } from './businessJourneyStagePresentation'
import { DEAL_JOURNEY_BOARD_STAGE_LABELS } from '@/utils/dealJourney'
import type { FeedbackError } from '@/types/feedback'

interface Props {
  board: BusinessJourneyBoardResponse | null
  loading?: boolean
  errorMessage?: string
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  errorMessage: ''
})

const emit = defineEmits<{
  retry: []
  'row-click': [payload: { customerId: string; journeyPublicId: string }]
}>()
const columns = computed(() => props.board?.columns ?? [])
const hasBoardData = computed(() => props.board !== null)
const viewState = computed<DataViewState>(() => {
  if (hasBoardData.value) return 'ready'
  return props.loading ? 'loading' : 'error'
})

const getStageAge = (value: string | null | undefined): string => {
  if (value === null || value === undefined || value === '') return '-'
  const start = new Date(value)
  if (Number.isNaN(start.getTime())) return '-'
  const days = Math.max(Math.floor((Date.now() - start.getTime()) / 86400000), 0)
  if (days === 0) return '今天'
  return `${days}天`
}

// 新鲜度：0–7 天无色，8–15 天警告，≥16 天危险；结束态不计
const getStageAgeTone = (card: BusinessJourneyBoardCard): 'warning' | 'danger' | undefined => {
  if (isBusinessJourneyEndStage(card.current_board_stage)) return undefined
  const value = card.last_event_at
  if (value === null || value === undefined || value === '') return undefined
  const start = new Date(value)
  if (Number.isNaN(start.getTime())) return undefined
  const days = Math.max(Math.floor((Date.now() - start.getTime()) / 86400000), 0)
  if (days <= 7) return undefined
  if (days <= 15) return 'warning'
  return 'danger'
}

const shouldShowStageAge = (card: BusinessJourneyBoardCard): boolean =>
  !isBusinessJourneyEndStage(card.current_board_stage)

const getEndStageLabel = (card: BusinessJourneyBoardCard): string =>
  card.current_board_stage === 'approval_rejected'
    ? `${DEAL_JOURNEY_BOARD_STAGE_LABELS.approval_rejected} · 0%`
    : DEAL_JOURNEY_BOARD_STAGE_LABELS[card.current_board_stage]

type BoardCard = BusinessJourneyBoardCard

const shouldShowOpportunityStage = (card: BoardCard): boolean =>
  ['early_communication', 'active_progress', 'closing_soon'].includes(card.current_board_stage)

const getWinProbability = (card: BoardCard): string => {
  const value = card.primary_opportunity?.win_probability
  return value === null || value === undefined ? '-' : `${value}%`
}

const emitRowClick = (card: BoardCard): void => {
  emit('row-click', {
    customerId: card.customer_id,
    journeyPublicId: card.public_id
  })
}

const cardKey = (card: BoardCard): string => card.public_id

// 已有看板数据时保留旧数据，刷新失败只在顶部给出可重试提示；无数据时由 DataViewStatePanel 承担错误态
const inlineError = computed<FeedbackError | null>(() =>
  props.errorMessage && hasBoardData.value
    ? { title: props.errorMessage, description: '', retryable: true }
    : null
)

const cardAriaLabel = (card: BoardCard): string => `查看业务旅程：${card.journey_name}`
</script>

<template>
  <div class="business-board-view">
    <FeedbackAlert :error="inlineError" density="compact" @retry="emit('retry')" />

    <div
      v-if="loading && hasBoardData"
      class="business-board-refreshing"
      role="status"
      aria-live="polite"
    >
      <RefreshCw class="refreshing-icon spinning" aria-hidden="true" />
      <span>正在刷新，当前显示上次成功加载的数据</span>
    </div>

    <Card class="business-board-surface">
      <CardContent class="business-board-surface-content">
        <div class="business-board-scroll">
          <DataViewStatePanel
            class="h-full"
            :state="viewState"
            :error-title="errorMessage || '旅程看板暂时无法加载'"
            error-description="请检查网络连接后重试。"
            @retry="emit('retry')"
          >
            <template #loading>
              <div class="business-board-skeleton" aria-label="旅程看板加载中">
                <section v-for="index in 5" :key="index" class="business-board-column">
                  <Skeleton class="h-8 w-24" />
                  <Skeleton class="h-28 w-full" />
                  <Skeleton class="h-28 w-full" />
                  <Skeleton class="h-28 w-full" />
                </section>
              </div>
            </template>

          <div class="business-board-columns">
            <section
              v-for="column in columns"
              :key="column.key"
              class="business-board-column"
            >
              <header class="column-header">
                <h2>{{ column.title }}</h2>
                <Badge variant="status" data-tone="neutral">
                  {{ column.count }}
                </Badge>
              </header>

              <div class="column-card-list">
                <Card
                  v-for="card in column.cards"
                  :key="cardKey(card)"
                  class="journey-card"
                  role="button"
                  tabindex="0"
                  :aria-label="cardAriaLabel(card)"
                  @click="emitRowClick(card)"
                  @keydown.enter.prevent="emitRowClick(card)"
                  @keydown.space.prevent="emitRowClick(card)"
                >
                  <CardContent class="journey-card-content">
                    <div class="journey-card-topline">
                      <span class="journey-customer">{{ card.customer_name ?? '-' }}</span>
                      <template v-if="shouldShowStageAge(card)">
                        <Badge
                          v-if="getStageAgeTone(card)"
                          variant="status"
                          class="journey-age"
                          :data-tone="getStageAgeTone(card)"
                        >
                          {{ getStageAge(card.last_event_at) }}
                        </Badge>
                        <span v-else class="journey-age journey-age--plain">
                          {{ getStageAge(card.last_event_at) }}
                        </span>
                      </template>
                    </div>

                    <div class="journey-title">{{ card.journey_name }}</div>

                    <div class="journey-main-metric">
                      <AmountText :value="card.amount" size="lg" tone="default" />
                    </div>

                    <div class="journey-tag-row">
                      <StatusBadge
                        v-if="isBusinessJourneyEndStage(card.current_board_stage)"
                        type="businessJourney"
                        :status="card.current_board_stage"
                        :label="getEndStageLabel(card)"
                        size="small"
                        class="journey-info-tag"
                      />
                      <Badge
                        v-if="shouldShowOpportunityStage(card)"
                        variant="status"
                        class="journey-info-tag"
                        data-tone="neutral"
                      >
                        赢率 {{ getWinProbability(card) }}
                      </Badge>
                      <Badge
                        variant="status"
                        class="journey-info-tag"
                        data-tone="neutral"
                      >
                        <UserRound class="tag-icon" aria-hidden="true" />
                        {{ card.owner?.name ?? '-' }}
                      </Badge>
                    </div>

                  </CardContent>
                </Card>

                <Empty v-if="column.cards.length === 0" density="compact" class="column-empty" role="status">
                  <EmptyHeader>
                    <EmptyTitle>暂无旅程</EmptyTitle>
                  </EmptyHeader>
                </Empty>
              </div>
            </section>
          </div>
          </DataViewStatePanel>
        </div>
      </CardContent>
    </Card>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.business-board-view {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
  gap: $space-3;
  padding: $space-3; // 与图表视图 .journey-chart 同一内缩
}

.business-board-refreshing {
  display: flex;
  align-items: center;
  gap: $space-2;
  min-height: 40px;
  padding: 0 $space-3;
  border-radius: var(--radius-md);
  font-size: var(--font-size-caption);
}

.business-board-refreshing {
  color: hsl(var(--muted-foreground));
  background: hsl(var(--muted));
}

.refreshing-icon {
  width: var(--icon-sm);
  height: var(--icon-sm);
  flex-shrink: 0;
}

.business-board-surface {
  flex: 1;
  min-height: 0;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  box-shadow: none;
}

.business-board-surface-content {
  display: flex;
  height: 100%;
  min-height: 0;
  padding: 0;
}

.business-board-scroll {
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow-x: auto;
  overflow-y: hidden;
  padding-bottom: $space-2;
}

.business-board-columns,
.business-board-skeleton {
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: minmax(280px, 320px);
  align-items: start;
  gap: $space-3;
  height: 100%;
  min-height: 100%;
}

.business-board-column {
  display: flex;
  flex-direction: column;
  height: auto;
  max-height: 100%;
  min-height: 0;
  overflow: hidden;
  border: 0;
  border-radius: var(--radius-xl);
  background: var(--surface-segmented);
}

.column-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-2;
  padding: $space-3;
  border: 0;
  background: transparent;
  flex-shrink: 0;
}

.column-header h2 {
  margin: 0;
  color: hsl(var(--foreground));
  font-size: var(--font-size-body-strong);
  line-height: 1.35;
  font-weight: 700;
}

.column-card-list {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: $space-2;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: $space-2;
}

.journey-card {
  flex-shrink: 0;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-lg);
  background: hsl(var(--card));
  box-shadow: var(--shadow-1);
  cursor: pointer;
  transition: border-color var(--duration-base) var(--ease-standard), box-shadow var(--duration-base) var(--ease-standard);
}

.journey-card:hover {
  box-shadow: var(--shadow-2);
}

.journey-card:focus-visible {
  border-color: hsl(var(--ring-input));
  box-shadow: var(--shadow-2);
}

.journey-card-content {
  display: flex;
  flex-direction: column;
  gap: $space-2;
  padding: $space-3;
}

.journey-card-topline,
.journey-tag-row {
  display: flex;
  align-items: center;
}

.journey-card-topline {
  justify-content: space-between;
  gap: $space-2;
}

.journey-age {
  flex-shrink: 0;
  font-size: var(--font-size-caption);
  font-weight: 600;
  line-height: 1.25;
}

.journey-age--plain {
  color: hsl(var(--muted-foreground));
  font-weight: 400;
}

.journey-title {
  color: hsl(var(--foreground));
  text-align: left;
  font-size: var(--font-size-body);
  line-height: 1.4;
  font-weight: 700;
}

.journey-customer {
  min-width: 0;
  overflow: hidden;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-control-sm);
  line-height: 1.35;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.journey-main-metric {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.journey-main-metric span {
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
}

.journey-tag-row {
  flex-wrap: wrap;
  gap: 8px;
}

.journey-info-tag {
  display: inline-flex;
  align-items: center;
  min-width: 0;
  max-width: 100%;
  gap: 5px;
  border: 0;
  font-size: var(--font-size-caption);
  font-weight: 500;
  line-height: 1.35;
}

.tag-icon {
  width: var(--icon-xs);
  height: var(--icon-xs);
  flex-shrink: 0;
}

.column-empty {
  min-height: 96px;
  border-radius: var(--radius-md);
  background: hsl(var(--card) / 0.64);
}

.spinning {
  animation: business-board-spin 0.8s linear infinite;
}

@keyframes business-board-spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

@media (max-width: 900px) {
  .business-board-columns,
  .business-board-skeleton {
    grid-auto-columns: minmax(272px, 88vw);
  }
}
</style>

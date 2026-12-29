<script setup lang="ts">
// 活动记录确认卡正文：事实、类型、已改行、和上次跟进相比、依据
import { computed } from 'vue'
import { ChevronRight } from 'lucide-vue-next'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import ActivityMarkdownContent from '@/components/ActivityMarkdownContent.vue'
import SegmentedChoiceControl from '@/components/crmwolf/SegmentedChoiceControl.vue'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'

import { useInjectedAgentInteraction } from './useAgentInteractionState'

const {
  activityChangeSummary,
  activityChangedFacts,
  activityChangedKeys,
  activityComparisonChange,
  activityComparisonCurrent,
  activityComparisonDate,
  activityComparisonPrevious,
  activityContextStatus,
  activityDealJourneyFact,
  activityEvidenceLines,
  activityEvidenceQuote,
  activityFactUnchanged,
  activityHistory,
  activityHistoryHeadingRef,
  activityIgnoredNoise,
  activityKindFact,
  activityLegacyContext,
  activityNotices,
  activityOpportunity,
  activitySourceFolded,
  activityTimeFact,
  basisOpen,
  block,
  controlsDisabled,
  isActive,
  journeyEditorOpen,
  journeyOptionsVisible,
  journeyTileOptions,
  journeyTileValue,
  kindEditorOpen,
  kindOptionsVisible,
  kindTileOptions,
  kindTileValue,
  openActivityComparison,
  reviseActivityKind,
  reviseDealJourney,
  showActivityBasis,
  showActivityHistory,
  showActivityOrganizingBasis
} = useInjectedAgentInteraction()

const customerFact = computed(() => activityFactUnchanged('customer'))
const communicationTimeFact = computed(() => activityFactUnchanged('communication_time'))
const participantsFact = computed(() => activityFactUnchanged('participants'))
const summaryFact = computed(() => activityFactUnchanged('summary'))
const nextActionFact = computed(() => activityFactUnchanged('next_action'))
const commitmentFact = computed(() => activityFactUnchanged('customer_commitment'))
const EMPTY_NEXT_ACTION_VALUE = '未填写（本次不自动生成跟进待办）'
const isNextActionEmpty = computed(() => (nextActionFact.value?.value ?? '').trim() === EMPTY_NEXT_ACTION_VALUE)
const followTimeFact = computed(() => activityFactUnchanged('next_follow_time'))
const metaVisible = computed(() => Boolean(
  commitmentFact.value || nextActionFact.value || followTimeFact.value
))
const peopleVisible = computed(() => Boolean(communicationTimeFact.value || participantsFact.value))
const kindChanged = computed(() => activityChangedKeys.value.has('activity_kind'))
// 改动集中的行排在未改行下方；类型行改动时整块下移，选项编辑器跟着走。
const kindSectionClass = computed(() => (kindChanged.value ? 'order-10' : ''))
const dealJourneyChanged = computed(() => activityChangedKeys.value.has('deal_journey'))
const dealJourneySectionClass = computed(() => (dealJourneyChanged.value ? 'order-10' : ''))
// 「和上次跟进相比」只展示服务端核对过的那一条变化；旧卡只有说明文字时照旧显示说明。
const showActivityComparison = computed(() => Boolean(activityComparisonChange.value || activityChangeSummary.value))
const evidenceParts = computed(() => {
  const parts: string[] = []
  if ((activityEvidenceQuote.value?.value ?? '') !== '') parts.push(`依据原话：「${activityEvidenceQuote.value?.value ?? ''}」`)
  const kindBasis = activitySourceFolded.value
  if (kindBasis !== '' && activityKindFact.value !== undefined) parts.push(`类型依据：${kindBasis}`)
  return parts
})
</script>

<template>
  <div class="grid min-w-0 gap-space-3 px-space-4 pb-space-4 pt-space-3">
    <section class="grid min-w-0 gap-space-3" data-activity-group="write">
      <p
        v-if="customerFact"
        class="m-0 flex flex-wrap items-center gap-space-1 text-body"
        data-activity-customer
      >
        <b class="font-medium text-foreground">{{ customerFact.value }}</b>
        <span class="text-muted-foreground" aria-hidden="true">/</span>
        <span class="text-muted-foreground">客户活动</span>
      </p>
      <!-- 时间与参与人：确认前能核对这次沟通发生在何时、和谁。 -->
      <dl
        v-if="peopleVisible"
        class="m-0 grid gap-space-1 border-t border-hairline pt-space-3"
        data-activity-people
      >
        <div
          v-if="communicationTimeFact"
          class="grid grid-cols-[72px_minmax(0,1fr)] gap-x-space-3 max-[639px]:grid-cols-[minmax(0,1fr)]"
          data-activity-prop="communication_time"
        >
          <dt class="text-caption leading-[var(--line-height-body)] text-muted-foreground">时间</dt>
          <dd class="m-0 min-w-0 text-body text-foreground [overflow-wrap:anywhere]">
            {{ communicationTimeFact.value }}<span v-if="communicationTimeFact.status_label" class="text-muted-foreground">（{{ communicationTimeFact.status_label }}）</span>
          </dd>
        </div>
        <div
          v-if="participantsFact"
          class="grid grid-cols-[72px_minmax(0,1fr)] gap-x-space-3 max-[639px]:grid-cols-[minmax(0,1fr)]"
          data-activity-prop="participants"
        >
          <dt class="text-caption leading-[var(--line-height-body)] text-muted-foreground">参与人</dt>
          <dd class="m-0 min-w-0 text-body text-foreground [overflow-wrap:anywhere]">{{ participantsFact.value }}</dd>
        </div>
      </dl>
      <div v-if="summaryFact" data-activity-summary>
        <ActivityMarkdownContent :content="summaryFact.value" />
      </div>
      <dl
        v-if="metaVisible"
        class="m-0 grid gap-space-1 border-t border-hairline pt-space-3"
        data-activity-meta
      >
        <div
          v-if="commitmentFact"
          class="grid grid-cols-[72px_minmax(0,1fr)] gap-x-space-3 max-[639px]:grid-cols-[minmax(0,1fr)]"
          data-activity-prop="customer_commitment"
        >
          <dt class="text-caption leading-[var(--line-height-body)] text-muted-foreground">客户承诺</dt>
          <dd class="m-0 min-w-0 text-body text-foreground [overflow-wrap:anywhere]">{{ commitmentFact.value }}</dd>
        </div>
        <div
          v-if="nextActionFact"
          class="grid grid-cols-[72px_minmax(0,1fr)] gap-x-space-3 max-[639px]:grid-cols-[minmax(0,1fr)]"
          data-activity-prop="next_action"
          :data-activity-next-action-empty="isNextActionEmpty ? 'true' : undefined"
        >
          <dt class="text-caption leading-[var(--line-height-body)] text-muted-foreground">下一步</dt>
          <dd
            class="m-0 min-w-0 text-body [overflow-wrap:anywhere]"
            :class="isNextActionEmpty ? 'text-muted-foreground' : 'text-foreground'"
          >{{ nextActionFact.value }}</dd>
        </div>
        <div
          v-if="followTimeFact"
          class="grid grid-cols-[72px_minmax(0,1fr)] gap-x-space-3 max-[639px]:grid-cols-[minmax(0,1fr)]"
          data-activity-prop="next_follow_time"
        >
          <dt class="text-caption leading-[var(--line-height-body)] text-muted-foreground">跟进时间</dt>
          <dd class="m-0 min-w-0 text-body text-foreground [overflow-wrap:anywhere]">
            <span data-activity-time-value>{{ followTimeFact.value }}</span><span v-if="followTimeFact.status_label" class="text-muted-foreground">（{{ followTimeFact.status_label }}）</span>
          </dd>
        </div>
      </dl>
    </section>

    <!-- 本次改动：未改字段在上，刚改的集中排在下方，旧值划掉。 -->
    <section
      v-if="activityChangedFacts.length > 0"
      class="grid min-w-0 gap-space-1 border-t border-hairline pt-space-2"
      data-activity-changed
    >
      <h3 class="m-0 text-caption font-semibold text-foreground">本次改动</h3>
      <dl class="m-0 grid gap-space-1">
        <div
          v-for="fact in activityChangedFacts"
          :key="fact.key"
          class="grid grid-cols-[72px_minmax(0,1fr)] gap-x-space-3 max-[639px]:grid-cols-[minmax(0,1fr)]"
          :data-activity-changed-prop="fact.key"
        >
          <dt class="flex flex-wrap items-center gap-space-1 text-caption leading-[var(--line-height-body)] text-muted-foreground">
            {{ fact.label }}
            <StatusBadge status="已改" type="agentFact" size="small" />
          </dt>
          <dd class="m-0 grid min-w-0 gap-space-1 text-body [overflow-wrap:anywhere]">
            <span class="text-muted-foreground line-through" :data-activity-previous-value="fact.key">{{ fact.previous_value }}</span>
            <span :class="fact.key === 'next_action' && fact.value.trim() === EMPTY_NEXT_ACTION_VALUE ? 'text-muted-foreground' : 'font-medium text-foreground'">{{ fact.value }}</span>
          </dd>
        </div>
      </dl>
    </section>

    <section
      v-if="activityDealJourneyFact"
      class="grid min-w-0 gap-space-2 rounded-md bg-muted p-space-3"
      :class="dealJourneySectionClass"
      data-activity-group="deal_journey"
    >
      <dl class="m-0">
        <div
          class="grid grid-cols-[72px_minmax(0,1fr)] gap-x-space-3 max-[639px]:grid-cols-[minmax(0,1fr)]"
          data-activity-prop="deal_journey"
        >
          <dt class="text-caption leading-[var(--line-height-body)] text-muted-foreground">绑定旅程</dt>
          <dd class="m-0 min-w-0">
            <div class="flex flex-wrap items-center gap-space-2">
              <span
                v-if="dealJourneyChanged"
                class="text-body text-muted-foreground line-through"
                data-activity-previous-value="deal_journey"
              >{{ activityDealJourneyFact.previous_value }}</span>
              <span class="text-body font-medium text-foreground [overflow-wrap:anywhere]">{{ activityDealJourneyFact.value }}</span>
              <StatusBadge
                v-if="dealJourneyChanged"
                status="已改"
                type="agentFact"
                size="small"
              />
              <StatusBadge
                v-else-if="activityDealJourneyFact.status_label"
                :status="activityDealJourneyFact.status_label"
                type="agentFact"
                size="small"
              />
              <Button
                v-if="isActive && (activityDealJourneyFact.options?.length ?? 0) > 0"
                type="button"
                variant="link"
                size="sm"
                class="justify-start px-0 max-[767px]:min-h-touch-target"
                :disabled="controlsDisabled"
                data-activity-journey-toggle
                @click="journeyEditorOpen = !journeyEditorOpen"
              >
                {{ journeyEditorOpen ? '收起' : '改选 ▾' }}
              </Button>
            </div>
          </dd>
        </div>
      </dl>
      <div
        v-if="journeyOptionsVisible"
        class="grid gap-space-2"
        data-activity-journey-editor
      >
        <span :id="`${block.id}-journey-editor`" class="text-caption font-medium text-foreground">选择绑定旅程</span>
        <SegmentedChoiceControl
          :model-value="journeyTileValue"
          :options="journeyTileOptions"
          :disabled="controlsDisabled"
          :labelled-by="`${block.id}-journey-editor`"
          :id-prefix="`${block.id}-journey`"
          wrap
          class="[--segmented-choice-columns:1] sm:[--segmented-choice-columns:2]"
          @update:model-value="reviseDealJourney"
        />
      </div>
    </section>

    <section
      v-if="activityKindFact"
      class="grid min-w-0 gap-space-2 rounded-md bg-muted p-space-3"
      :class="kindSectionClass"
      data-activity-group="activity_kind"
    >
      <dl class="m-0">
        <div
          class="grid grid-cols-[72px_minmax(0,1fr)] gap-x-space-3 max-[639px]:grid-cols-[minmax(0,1fr)]"
          data-activity-prop="activity_kind"
        >
          <dt class="text-caption leading-[var(--line-height-body)] text-muted-foreground">活动类型</dt>
          <dd class="m-0 min-w-0">
            <div class="flex flex-wrap items-center gap-space-2">
              <span
                v-if="kindChanged"
                class="text-body text-muted-foreground line-through"
                data-activity-previous-value="activity_kind"
              >{{ activityKindFact.previous_value }}</span>
              <span class="text-body font-medium text-foreground">{{ activityKindFact.value }}</span>
              <StatusBadge
                v-if="kindChanged"
                status="已改"
                type="agentFact"
                size="small"
              />
              <StatusBadge
                v-else-if="activityKindFact.status_label && !activityHistory"
                :status="activityKindFact.status_label"
                type="agentFact"
                size="small"
              />
              <Button
                v-if="(activityKindFact.options?.length ?? 0) > 0 && activityKindFact.status_label !== '未识别 · 需要确认' && isActive"
                type="button"
                variant="link"
                size="sm"
                class="justify-start px-0"
                @click="kindEditorOpen = !kindEditorOpen"
              >
                {{ kindEditorOpen ? '收起类型选项' : '修改活动类型' }}
              </Button>
            </div>
            <p
              v-if="activityKindFact.source && activityKindFact.status_label === '未识别 · 需要确认'"
              class="m-0 text-caption text-muted-foreground"
              data-agent-ui-kind-evidence
            >{{ activityKindFact.source }}</p>
          </dd>
        </div>
      </dl>
      <div
        v-if="kindOptionsVisible(activityKindFact)"
        class="grid gap-space-2"
      >
        <span :id="`${block.id}-kind-editor`" class="text-caption font-medium text-foreground">选择活动类型</span>
        <SegmentedChoiceControl
          :model-value="kindTileValue(activityKindFact)"
          :options="kindTileOptions(activityKindFact.options)"
          :disabled="controlsDisabled"
          :labelled-by="`${block.id}-kind-editor`"
          :id-prefix="`${block.id}-kind`"
          wrap
          class="[--segmented-choice-columns:2] sm:[--segmented-choice-columns:3]"
          @update:model-value="reviseActivityKind"
        />
      </div>
      <p
        v-if="kindOptionsVisible(activityKindFact) && activityKindFact.status_label !== '未识别 · 需要确认'"
        class="m-0 text-caption text-muted-foreground"
        data-agent-ui-kind-family-hint
      >如需切换为会议纪要或普通跟进，请取消后重新发送。</p>
    </section>

    <p
      v-if="isActive"
      class="m-0 rounded-md border border-hairline bg-surface-inset px-space-3 py-space-2 text-caption leading-[var(--line-height-body)] text-muted-foreground order-10 [overflow-wrap:anywhere]"
      data-activity-optional-next-step-hint
    >
      说明：下一步为选填，未填写也可直接保存；若你在原话里提到了下一步计划，仍会自动生成待办提醒。确认写入后，后台将自动提炼更新该客户的「客户长期笔记」。
    </p>

    <section
      v-if="showActivityComparison"
      class="grid gap-space-1 border-t border-hairline pt-space-2 order-20"
      data-activity-change
      data-activity-group="comparison"
    >
      <h3 class="m-0 text-caption font-semibold text-foreground" data-activity-comparison-heading>
        和上次跟进{{ activityComparisonDate ? `（${activityComparisonDate.value}）` : '' }}相比
      </h3>
      <dl v-if="activityComparisonChange" class="m-0">
        <div class="grid grid-cols-[72px_minmax(0,1fr)] gap-x-space-3 max-[639px]:grid-cols-[minmax(0,1fr)]">
          <dt class="text-caption leading-[var(--line-height-body)] text-muted-foreground">变化</dt>
          <dd class="m-0 grid min-w-0 gap-space-1">
            <span class="text-body text-foreground">{{ activityComparisonChange.value }}</span>
            <p v-if="activityComparisonChange.source" class="m-0 text-caption text-muted-foreground">{{ activityComparisonChange.source }}</p>
          </dd>
        </div>
      </dl>
      <p v-else-if="activityChangeSummary" class="m-0 text-body text-foreground">{{ activityChangeSummary.value }}</p>
      <Button
        type="button"
        variant="link"
        size="sm"
        class="justify-start px-0"
        data-activity-comparison-link
        @click="openActivityComparison"
      >
        查看对比依据
      </Button>
    </section>

    <p
      v-if="evidenceParts.length > 0"
      class="m-0 border-t border-hairline pt-space-2 text-caption text-muted-foreground order-20 [overflow-wrap:anywhere]"
      data-activity-evidence
    >{{ evidenceParts.join(' · ') }}</p>

    <Collapsible
      v-if="showActivityBasis"
      v-model:open="basisOpen"
      class="grid gap-0 border-t border-hairline pt-space-1 order-20"
      data-activity-basis
      data-activity-group="context"
    >
      <CollapsibleTrigger as-child>
        <button
          type="button"
          class="flex min-h-[var(--control-h-lg)] max-[767px]:min-h-touch-target w-full items-center gap-space-2 text-left text-caption text-muted-foreground transition-colors hover:text-foreground"
        >
          <ChevronRight
            class="size-icon-sm shrink-0 transition-transform"
            :class="basisOpen ? 'rotate-90' : ''"
            aria-hidden="true"
          />
          查看参考与依据
        </button>
      </CollapsibleTrigger>
      <CollapsibleContent :inert="!basisOpen">
        <div class="grid gap-space-2 pb-space-2">
          <section v-if="showActivityHistory" class="grid gap-space-2">
            <h3
              ref="activityHistoryHeadingRef"
              class="m-0 text-caption font-semibold text-foreground"
              tabindex="-1"
              data-activity-history-heading
            >历史对比</h3>
            <div v-if="activityComparisonPrevious" class="grid gap-space-1 rounded-md bg-muted px-space-3 py-space-2" data-activity-comparison-previous>
              <h4 class="m-0 text-caption font-medium text-foreground">此前</h4>
              <p class="m-0 text-body text-foreground">{{ activityComparisonPrevious.value }}</p>
              <p v-if="activityComparisonPrevious.source" class="m-0 text-caption text-muted-foreground">{{ activityComparisonPrevious.source }}</p>
            </div>
            <div v-if="activityComparisonCurrent" class="grid gap-space-1 rounded-md bg-muted px-space-3 py-space-2" data-activity-comparison-current>
              <h4 class="m-0 text-caption font-medium text-foreground">本次</h4>
              <p class="m-0 text-body text-foreground">{{ activityComparisonCurrent.value }}</p>
              <p v-if="activityComparisonCurrent.source" class="m-0 text-caption text-muted-foreground">{{ activityComparisonCurrent.source }}</p>
            </div>
            <p v-if="activityContextStatus" class="m-0 text-caption text-muted-foreground">{{ activityContextStatus.value }}</p>
            <div v-if="activityLegacyContext || activityEvidenceLines.length > 0" class="grid gap-space-1">
              <h4 class="m-0 text-caption font-medium text-foreground">历史参考背景</h4>
              <p v-if="activityLegacyContext" class="m-0 text-body text-foreground">{{ activityLegacyContext.source || activityLegacyContext.value }}</p>
              <p v-for="line in activityEvidenceLines" :key="line" class="m-0 text-body text-foreground">{{ line }}</p>
            </div>
            <ul v-if="activityNotices.length > 0" class="m-0 grid list-none gap-space-1 p-0">
              <li v-for="notice in activityNotices" :key="notice.key" class="text-caption text-muted-foreground">{{ notice.value }}</li>
            </ul>
          </section>
          <section v-if="activityOpportunity" class="grid gap-space-1" data-activity-opportunity>
            <h3 class="m-0 text-caption font-semibold text-foreground">参考商机</h3>
            <p class="m-0 text-body text-foreground">{{ activityOpportunity.value }}</p>
            <p class="m-0 text-caption text-muted-foreground">本次仅记录客户活动，不修改商机阶段。</p>
          </section>
          <Collapsible
            v-if="showActivityOrganizingBasis"
            v-slot="{ open }"
            class="grid gap-0 border-t border-hairline pt-space-1"
            data-activity-organizing-basis
          >
            <CollapsibleTrigger as-child>
              <button
                type="button"
                class="flex min-h-[var(--control-h-lg)] max-[767px]:min-h-touch-target w-full items-center gap-space-2 text-left text-caption text-muted-foreground transition-colors hover:text-foreground"
              >
                <ChevronRight
                  class="size-icon-sm shrink-0 transition-transform"
                  :class="open ? 'rotate-90' : ''"
                  aria-hidden="true"
                />
                整理依据
              </button>
            </CollapsibleTrigger>
            <CollapsibleContent :inert="!open">
              <div class="grid gap-space-2 pb-space-1">
                <div v-if="activityTimeFact?.source" class="grid gap-space-1">
                  <h4 class="m-0 text-caption font-medium text-foreground">日期原话</h4>
                  <p class="m-0 text-body text-foreground">{{ activityTimeFact.source }}</p>
                </div>
                <p v-if="activityIgnoredNoise" class="m-0 text-caption text-muted-foreground" data-activity-ignored-noise>{{ activityIgnoredNoise.value }}</p>
              </div>
            </CollapsibleContent>
          </Collapsible>
        </div>
      </CollapsibleContent>
    </Collapsible>
  </div>
</template>

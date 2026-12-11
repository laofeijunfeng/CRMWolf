<script setup lang="ts">
// 活动记录确认卡正文：事实、类型、依据
import { ChevronRight } from 'lucide-vue-next'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import ActivityMarkdownContent from '@/components/ActivityMarkdownContent.vue'
import SegmentedChoiceControl from '@/components/crmwolf/SegmentedChoiceControl.vue'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'

import { useInjectedAgentInteraction } from './useAgentInteractionState'

const {
  activityChangeSummary,
  activityComparisonCurrent,
  activityComparisonPrevious,
  activityContextStatus,
  activityEvidenceLines,
  activityFact,
  activityHistory,
  activityHistoryHeadingRef,
  activityIgnoredNoise,
  activityKindFact,
  activityLegacyContext,
  activityNotices,
  activityOpportunity,
  activityScoreFact,
  activityScoreReason,
  activitySourceFolded,
  activityTimeFact,
  basisOpen,
  block,
  confirmationEdit,
  controlsDisabled,
  isActive,
  kindEditorOpen,
  kindOptionsVisible,
  kindTileOptions,
  kindTileValue,
  openActivityComparison,
  reviseActivityKind,
  showActivityBasis,
  showActivityHistory,
  showActivityOrganizingBasis
} = useInjectedAgentInteraction()
</script>

<template>
  <div class="grid min-w-0 gap-space-3 px-space-4 pb-space-4 pt-space-3">
    <section class="grid min-w-0 gap-space-3" data-activity-group="write">
      <p
        v-if="activityFact('customer')"
        class="m-0 flex flex-wrap items-center gap-space-1 text-body"
        data-activity-customer
      >
        <b class="font-medium text-foreground">{{ activityFact('customer')?.value }}</b>
        <span class="text-muted-foreground" aria-hidden="true">/</span>
        <span class="text-muted-foreground">客户活动</span>
      </p>
      <div v-if="activityFact('summary')" data-activity-summary>
        <ActivityMarkdownContent :content="activityFact('summary')?.value ?? ''" />
      </div>
      <dl
        v-if="activityFact('next_action') || activityFact('customer_commitment') || activityFact('next_follow_time')"
        class="m-0 grid gap-space-1 border-t border-hairline pt-space-3"
        data-activity-meta
      >
        <div
          v-if="activityFact('customer_commitment')"
          class="grid grid-cols-[72px_minmax(0,1fr)] gap-x-space-3 max-[639px]:grid-cols-[minmax(0,1fr)]"
          data-activity-prop="customer_commitment"
        >
          <dt class="text-caption leading-[var(--line-height-body)] text-muted-foreground">客户承诺</dt>
          <dd class="m-0 min-w-0 text-body text-foreground [overflow-wrap:anywhere]">{{ activityFact('customer_commitment')?.value }}</dd>
        </div>
        <div
          v-if="activityFact('next_action')"
          class="grid grid-cols-[72px_minmax(0,1fr)] gap-x-space-3 max-[639px]:grid-cols-[minmax(0,1fr)]"
          data-activity-prop="next_action"
        >
          <dt class="text-caption leading-[var(--line-height-body)] text-muted-foreground">下一步</dt>
          <dd class="m-0 min-w-0 text-body text-foreground [overflow-wrap:anywhere]">{{ activityFact('next_action')?.value }}</dd>
        </div>
        <div
          v-if="activityFact('next_follow_time')"
          class="grid grid-cols-[72px_minmax(0,1fr)] gap-x-space-3 max-[639px]:grid-cols-[minmax(0,1fr)]"
          data-activity-prop="next_follow_time"
        >
          <dt class="text-caption leading-[var(--line-height-body)] text-muted-foreground">跟进时间</dt>
          <dd class="m-0 min-w-0 text-body text-foreground [overflow-wrap:anywhere]">
            <span data-activity-time-value>{{ activityFact('next_follow_time')?.value }}</span><span v-if="activityTimeFact?.status_label" class="text-muted-foreground">（{{ activityTimeFact.status_label }}）</span>
          </dd>
        </div>
      </dl>
    </section>
    <section
      v-if="activityKindFact"
      class="grid min-w-0 gap-space-2 rounded-md bg-muted p-space-3"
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
              <span class="text-body font-medium text-foreground">{{ activityKindFact.value }}</span>
              <StatusBadge
                v-if="activityKindFact.status_label && !activityHistory"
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
        v-if="kindOptionsVisible(activityKindFact) && confirmationEdit && activityKindFact.status_label !== '未识别 · 需要确认'"
        class="m-0 text-caption text-muted-foreground"
        data-agent-ui-kind-family-hint
      >会议和跟进之间换类型需要重新整理内容，请点下方“修改内容”。</p>
    </section>
    <section v-if="activityChangeSummary" class="grid gap-space-1" data-activity-change>
      <p class="m-0 text-body text-foreground">{{ activityChangeSummary.value }}</p>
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
    <Collapsible
      v-if="showActivityBasis"
      v-model:open="basisOpen"
      class="grid gap-0 border-t border-hairline pt-space-1"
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
            data-activity-score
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
                内容评分与整理依据
              </button>
            </CollapsibleTrigger>
            <CollapsibleContent :inert="!open">
              <div class="grid gap-space-2 pb-space-1">
                <div v-if="activityScoreFact || activityScoreReason" class="grid gap-space-1">
                  <h4 v-if="activityScoreFact" class="m-0 text-caption font-medium text-foreground">内容评分：{{ activityScoreFact.value }}</h4>
                  <p v-if="activityScoreReason" class="m-0 text-body text-foreground">{{ activityScoreReason.value }}</p>
                </div>
                <div v-if="activityTimeFact?.source" class="grid gap-space-1">
                  <h4 class="m-0 text-caption font-medium text-foreground">日期原话</h4>
                  <p class="m-0 text-body text-foreground">{{ activityTimeFact.source }}</p>
                </div>
                <div v-if="activitySourceFolded" class="grid gap-space-1">
                  <h4 class="m-0 text-caption font-medium text-foreground">类型来源</h4>
                  <p class="m-0 text-body text-foreground">{{ activitySourceFolded }}</p>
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

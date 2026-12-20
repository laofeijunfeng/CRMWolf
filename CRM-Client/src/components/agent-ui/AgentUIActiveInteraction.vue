<script setup lang="ts">
// 通用卡片：标题行 + 正文 + 底部操作区
import { AlertCircle, Info } from 'lucide-vue-next'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import SegmentedChoiceControl from '@/components/crmwolf/SegmentedChoiceControl.vue'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import AgentUIBanner from './AgentUIBanner.vue'

import AgentUIActivityConfirmationBody from './AgentUIActivityConfirmationBody.vue'
import AgentUIChoiceBody from './AgentUIChoiceBody.vue'
import AgentUIFieldForm from './AgentUIFieldForm.vue'
import AgentUIInteractionFooter from './AgentUIInteractionFooter.vue'
import { useInjectedAgentInteraction } from './useAgentInteractionState'

const {
  activityHistory,
  activityQuality,
  activityTitle,
  activityWaitingLabel,
  block,
  canCancel,
  canDefer,
  cancelReasons,
  cancelReasonsOpen,
  cancelReasonsRef,
  confirmationDisabledHint,
  controlsDisabled,
  disabled,
  emit,
  interactionRef,
  isActive,
  isActivityConfirmation,
  isGenericConfirmation,
  kindEditorOpen,
  kindOptionsVisible,
  kindTileOptions,
  kindTileValue,
  locked,
  notice,
  openableSubject,
  readonly,
  retryNoticeChoice,
  reviseActivityKind,
  showsChoiceOptions,
  stateStatus,
  gateStageLabel,
  subject,
  submitConfirmationCancel,
  submitsOnOptionClick,
  submittedTextField,
  submitting
} = useInjectedAgentInteraction()
</script>

<template>
  <section
    ref="interactionRef"
    class="agent-ui-interaction grid min-w-0 gap-0 overflow-hidden rounded-lg border border-hairline bg-card text-foreground shadow-1"
    :data-state="readonly ? 'readonly' : undefined"
    :aria-labelledby="`${block.id}-prompt`"
    :aria-busy="submitting"
  >
    <header class="flex items-start justify-between gap-space-3 px-space-4 pt-space-4">
      <div v-if="isActivityConfirmation" class="grid min-w-0 gap-space-1">
        <h2
          :id="`${block.id}-prompt`"
          class="m-0 min-w-0 text-body [overflow-wrap:anywhere]"
          :class="readonly ? 'font-medium text-muted-foreground' : 'font-semibold text-foreground'"
        >{{ activityTitle }}</h2>
        <!-- 冻结说明与质量行：确认前只说明将执行什么，内容不再变。 -->
        <p
          v-if="!activityHistory"
          class="m-0 text-caption text-muted-foreground"
          data-agent-ui-activity-frozen
        >以下内容已冻结，不会再变。<template v-if="activityQuality"> · {{ activityQuality }}</template></p>
      </div>
      <div v-else class="grid min-w-0 gap-space-1">
        <p
          :id="`${block.id}-prompt`"
          class="m-0 min-w-0 text-body [overflow-wrap:anywhere]"
          :class="readonly ? 'font-medium text-muted-foreground' : 'font-semibold text-foreground'"
        >{{ block.prompt }}</p>
        <p v-if="subject" class="m-0 min-w-0 text-body text-muted-foreground [overflow-wrap:anywhere]" data-agent-ui-subject>
          客户：<Button
            v-if="openableSubject"
            type="button"
            variant="link"
            class="h-auto p-0 align-baseline"
            :aria-label="`打开${openableSubject.display_name}详情`"
            @click="emit('open-entity', openableSubject)"
          >{{ openableSubject.display_name }}</Button><span v-else class="text-foreground">{{ subject.display_name }}</span>
        </p>
      </div>
      <StatusBadge
        class="shrink-0"
        :status="isActivityConfirmation ? (activityHistory ? 'history' : 'pending') : stateStatus"
        type="agentInteraction"
        size="small"
        :label="isActivityConfirmation ? activityWaitingLabel : gateStageLabel"
        :data-agent-ui-gate-stage="block.gate_stage ?? undefined"
      />
    </header>

    <AgentUIActivityConfirmationBody v-if="isActivityConfirmation" />

    <div v-else class="grid min-w-0 gap-space-3 px-space-4 pb-space-4 pt-space-3">
      <div v-if="block.facts.length > 0" class="grid gap-space-3" data-agent-ui-confirmation-facts>
        <section v-for="group in ['write', 'activity_kind', 'context', 'score']" :key="group" class="grid gap-space-2">
          <template v-if="block.facts.some(fact => (fact.group ?? 'write') === group)">
            <div :class="group === 'write' ? 'grid grid-cols-1 gap-x-space-3 gap-y-space-2 sm:grid-cols-2' : 'grid gap-x-space-3 gap-y-space-2'">
              <div
                v-for="fact in block.facts.filter(item => (item.group ?? 'write') === group)"
                :key="fact.key"
                class="grid min-w-0 content-start gap-space-1"
                :data-agent-ui-fact="fact.key"
              >
                <dt class="m-0 flex flex-wrap items-center justify-between gap-space-1 text-caption text-muted-foreground">
                  {{ fact.label }}
                  <StatusBadge v-if="fact.status_label" :status="fact.status_label" type="agentFact" size="small" />
                </dt>
                <Tooltip>
                  <TooltipTrigger as-child>
                    <dd class="m-0 truncate text-body font-medium text-foreground">{{ fact.value }}</dd>
                  </TooltipTrigger>
                  <TooltipContent>{{ fact.value }}</TooltipContent>
                </Tooltip>
                <p v-if="fact.source" class="m-0 text-caption text-muted-foreground">{{ fact.source }}</p>
                <Button
                  v-if="(fact.options?.length ?? 0) > 0 && fact.status_label !== '未识别 · 需要确认' && isActive"
                  type="button"
                  variant="link"
                  size="sm"
                  class="justify-start px-0"
                  @click="kindEditorOpen = !kindEditorOpen"
                >
                  {{ kindEditorOpen ? '收起类型选项' : '修改活动类型' }}
                </Button>
                <div v-if="kindOptionsVisible(fact)" class="grid gap-space-2 rounded-md border border-border bg-background p-space-3">
                  <span class="text-caption font-medium text-foreground">选择活动类型</span>
                  <SegmentedChoiceControl
                    :model-value="kindTileValue(fact)"
                    :options="kindTileOptions(fact.options)"
                    :disabled="controlsDisabled"
                    wrap
                    class="[--segmented-choice-columns:2] sm:[--segmented-choice-columns:3]"
                    @update:model-value="reviseActivityKind"
                  />
                </div>
              </div>
            </div>
          </template>
        </section>
      </div>

      <!-- 卡片级提示只由宿主挂在活动类型选择卡上（见 SalesAssistantChat.cardNoticeKey），所以只出现在通用卡片里。 -->
      <AgentUIBanner
        v-if="notice?.kind === 'failed'"
        tone="neutral"
        :icon="Info"
        role="status"
        title="刚才网络不稳定，这条还没有保存"
        data-agent-ui-card-notice="failed"
      >
        <template #actions>
          <Button
            type="button"
            variant="outline"
            size="sm"
            :disabled="disabled === true || locked === true || submitting"
            @click="retryNoticeChoice"
          >
            重新提交
          </Button>
        </template>
      </AgentUIBanner>
      <AgentUIBanner
        v-else-if="notice?.kind === 'invalid'"
        tone="danger"
        :icon="AlertCircle"
        title="请从卡片给出的活动类型中选择。"
        data-agent-ui-card-notice="invalid"
      />
      <AgentUIBanner
        v-else-if="notice?.kind === 'expired'"
        tone="neutral"
        :icon="Info"
        role="status"
        :title="block.business_action === 'bi_clarify' ? '这个口径选择已过期，请重新说明口径' : '已在别处处理，已刷新'"
        data-agent-ui-card-notice="expired"
      />

      <div v-if="isGenericConfirmation && confirmationDisabledHint" class="text-caption text-muted-foreground">
        {{ confirmationDisabledHint }}
      </div>

      <template v-if="showsChoiceOptions && block.interaction_type === 'choice'">
        <AgentUIChoiceBody />
      </template>

      <p
        v-else-if="submittedTextField !== null"
        class="m-0 text-body text-foreground [overflow-wrap:anywhere]"
        data-agent-ui-submitted-text
      >
        <span class="font-medium text-muted-foreground">{{ submittedTextField.label }}：</span>{{ submittedTextField.value }}
      </p>

      <div v-else-if="block.interaction_type === 'choice' || block.interaction_type === 'confirmation'" class="hidden"></div>

      <AgentUIFieldForm v-else-if="!(readonly && (block.interaction_type === 'text_input' || block.interaction_type === 'form'))" />
      <!-- 表单级校验原因由服务端给出；字段级错误仍贴在各自输入框下。 -->
      <p
        v-if="(block.interaction_type === 'form' || block.interaction_type === 'text_input') && block.hint"
        class="m-0 text-caption text-muted-foreground"
        data-agent-ui-form-hint
      >
        {{ block.hint }}
      </p>
    </div>

    <div
      v-if="cancelReasons.length > 0"
      v-show="cancelReasonsOpen"
      :id="`${block.id}-cancel-reasons`"
      ref="cancelReasonsRef"
      class="grid gap-space-2 border-t border-hairline px-space-4 py-space-3"
      role="group"
      :aria-labelledby="`${block.id}-cancel-reasons-label`"
    >
      <p :id="`${block.id}-cancel-reasons-label`" class="m-0 text-body font-medium text-foreground">取消原因（选填）</p>
      <div class="flex flex-wrap gap-space-2">
        <Button
          v-for="reason in cancelReasons"
          :key="reason.value"
          type="button"
          variant="outline"
          class="max-sm:min-h-touch-target"
          :disabled="controlsDisabled || reason.disabled"
          @click="submitConfirmationCancel(reason.value)"
        >
          {{ reason.label }}
        </Button>
        <Button type="button" variant="ghost" class="max-sm:min-h-touch-target" :disabled="controlsDisabled" @click="submitConfirmationCancel()">
          跳过原因
        </Button>
      </div>
    </div>

    <AgentUIInteractionFooter v-if="(isActivityConfirmation && showsChoiceOptions) || isGenericConfirmation || canCancel || canDefer || (!isActivityConfirmation && isActive && !submitsOnOptionClick)" />
  </section>
</template>

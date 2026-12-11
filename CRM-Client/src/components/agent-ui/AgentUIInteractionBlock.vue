<script setup lang="ts">
import { provide } from 'vue'

import type { EntityRef, JsonObject } from '@/schemas/agent-contracts'

import AgentUIActiveInteraction from './AgentUIActiveInteraction.vue'
import AgentUICollapsedInteraction from './AgentUICollapsedInteraction.vue'
import AgentUICompactTaskInteraction from './AgentUICompactTaskInteraction.vue'
import AgentUIDispositionInteraction from './AgentUIDispositionInteraction.vue'
import AgentUIUnknownCommitInteraction from './AgentUIUnknownCommitInteraction.vue'
import type { InteractionNotice } from './interactionNotice'
import { AGENT_INTERACTION_KEY, useAgentInteractionState, type InteractionBlock } from './useAgentInteractionState'

const props = defineProps<{
  block: InteractionBlock
  disabled?: boolean
  locked?: boolean
  grouped?: boolean
  notice?: InteractionNotice | null
  unknownCommit?: boolean | undefined
  reconciling?: boolean | undefined
}>()

const emit = defineEmits<{
  submit: [actionId: string, values: JsonObject]
  'open-entity': [entityRef: EntityRef]
  reconcile: []
}>()

const state = useAgentInteractionState(props, emit)
provide(AGENT_INTERACTION_KEY, state)
const { interactionView } = state
</script>

<template>
  <Transition name="agent-interaction-converge" mode="out-in">
    <!-- UNKNOWN_COMMIT_RESULT：写入结果未知边界，禁止展示成功态或确认写入按钮 -->
    <AgentUIUnknownCommitInteraction v-if="unknownCommit === true" key="unknown" />
    <!-- 待办任务：列表单行 -->
    <AgentUICompactTaskInteraction v-else-if="interactionView === 'compact-task'" key="compact-task" />
    <!-- 历史跟进任务 -->
    <AgentUIDispositionInteraction v-else-if="interactionView === 'disposition'" key="follow-up-disposition" />
    <!-- 所有非 ACTIVE 交互（含 confirm_activity_write / 选择 / 确认 / 建档表单）：原地收敛为单行只读摘要条 -->
    <AgentUICollapsedInteraction v-else-if="interactionView === 'collapsed'" key="collapsed" />
    <!-- 通用卡片：标题行 + 正文 + 底部操作区 -->
    <AgentUIActiveInteraction v-else key="active" />
  </Transition>
</template>

<style scoped>
.agent-interaction-converge-leave-active {
  transition: opacity var(--duration-base) var(--ease-standard);
}

.agent-interaction-converge-leave-to {
  opacity: 0;
}

.agent-interaction-converge-enter-active {
  transition:
    opacity var(--duration-base) var(--ease-standard),
    transform var(--duration-base) var(--ease-standard);
}

.agent-interaction-converge-enter-from {
  opacity: 0;
  transform: translateY(4px);
}
</style>

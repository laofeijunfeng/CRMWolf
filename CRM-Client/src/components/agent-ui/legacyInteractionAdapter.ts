import type { JsonObject } from '@/schemas/agent-contracts'

import type { InteractionBlock } from './useAgentInteractionState'

/**
 * 旧快照交互 → Catalog 视图的唯一映射点。
 *
 * 历史消息里的 interaction 块可能来自更早的服务端版本：business_action 已下线、presentation 缺省、
 * 仍用旧的取消入参。这里只看块本身的冻结字段做判定，不认识的业务动作一律按通用形态渲染：
 * 非 ACTIVE → 收敛只读摘要，永不留白；结构不合法的块已在 RenderableAgentUIEnvelopeSchema 降级为提示。
 */
export type InteractionView = 'compact-task' | 'disposition' | 'collapsed' | 'active'
export type InteractionBody = 'activity-confirmation' | 'entity-customer-choice' | InteractionBlock['interaction_type']

export interface InteractionDescriptor {
  view: InteractionView
  body: InteractionBody
  readOnly: boolean
}

export function describeInteraction(block: InteractionBlock): InteractionDescriptor {
  return {
    view: interactionView(block),
    body: interactionBody(block),
    readOnly: block.state === 'READ_ONLY'
  }
}

function interactionView(block: InteractionBlock): InteractionView {
  if (block.presentation === 'COMPACT_TASK_COMPLETION') return 'compact-task'
  if (block.presentation === 'OPEN_FOLLOW_UP_DISPOSITION') return 'disposition'
  return block.state === 'ACTIVE' ? 'active' : 'collapsed'
}

function interactionBody(block: InteractionBlock): InteractionBody {
  if (block.business_action === 'confirm_activity_write') return 'activity-confirmation'
  if (
    block.interaction_type === 'choice'
    && block.business_action === 'select_customer'
    && block.options.some(option => option.value === 'new_customer')
  ) return 'entity-customer-choice'
  return block.interaction_type
}

/** 取消入参：旧的签名跟进内容提问仍用它当时的 resolver，其余走通用 choice=cancel。 */
export function interactionCancelValues(block: InteractionBlock): JsonObject {
  return block.business_action === 'provide_follow_up_content' ? { cancel: true } : { choice: 'cancel' }
}

const KIND_HINT_PREFIX = '原文提到：'

/** 「原文提到：电话、拜访」形态的类型提示拆成渠道列表；其他写法返回空，由调用方原样展示 hint。 */
export function parseKindHintChannels(hint: string | null | undefined): string[] {
  if (hint == null || !hint.startsWith(KIND_HINT_PREFIX)) return []
  return hint.slice(KIND_HINT_PREFIX.length).split('、').map(part => part.trim()).filter(part => part !== '')
}

/** 建档表单收敛后的提示语以「已提交」开头即视为已完成。 */
export function isSubmittedEntityFormSummary(block: InteractionBlock): boolean {
  return block.prompt.startsWith('已提交')
}

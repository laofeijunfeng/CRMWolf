import { ref } from 'vue'

import type { InteractionNotice } from '@/components/agent-ui/interactionNotice'
import type { TaskWaiting } from '@/schemas/assistant-contracts'

import type { InteractionBlock } from './replyLabel'

/** 同一个等待点：服务端签发的每个字段都一致，旧卡片的提交才算数。 */
export const isSameWait = (source: TaskWaiting, current?: TaskWaiting | null): boolean =>
  current != null && source.type === current.type && source.question_id === current.question_id
  && source.action_id === current.action_id && source.expected_version === current.expected_version
  && source.field === current.field && source.form_revision === current.form_revision

/** 只有活动类型卡能在卡片上展示提交结果提示；键是它的 action_id。 */
export const cardNoticeKey = (source: TaskWaiting | null): string | null => (
  source?.type === 'ACTIVITY_KIND' && typeof source.action_id === 'string' ? source.action_id : null
)

/** 宿主侧的卡片状态：提交中锁住的动作，以及服务端卡片自身表达不了的提交结果提示。 */
// eslint-disable-next-line @typescript-eslint/explicit-function-return-type, @typescript-eslint/explicit-module-boundary-types -- 返回结构即契约，由调用方解构推断
export function useInteractionCardState() {
  const heldActionIds = ref<ReadonlySet<string>>(new Set())
  const holdAction = (actionId: string | null): void => {
    if (actionId === null || heldActionIds.value.has(actionId)) return
    heldActionIds.value = new Set([...heldActionIds.value, actionId])
  }
  const releaseAction = (actionId: string | null): void => {
    if (actionId === null || !heldActionIds.value.has(actionId)) return
    const next = new Set(heldActionIds.value)
    next.delete(actionId)
    heldActionIds.value = next
  }

  /** Submission outcome per card (submit_action_id) that the server card cannot express. */
  const interactionNotices = ref<Record<string, InteractionNotice>>({})
  const clearCardNotice = (key: string): void => {
    if (interactionNotices.value[key] === undefined) return
    const next: Record<string, InteractionNotice> = {}
    for (const [entryKey, notice] of Object.entries(interactionNotices.value)) {
      if (entryKey !== key) next[entryKey] = notice
    }
    interactionNotices.value = next
  }
  /** 服务端确认未保存的同一选择再次提交时沿用原 client_request_id，服务端永远不会写两次。 */
  const reusableRequestId = (block: InteractionBlock, choice: string): string | null => {
    const notice = interactionNotices.value[block.submit_action_id ?? block.interaction_id]
    return notice?.kind === 'failed' && notice.choice === choice ? notice.clientRequestId : null
  }

  return { heldActionIds, holdAction, releaseAction, interactionNotices, clearCardNotice, reusableRequestId }
}

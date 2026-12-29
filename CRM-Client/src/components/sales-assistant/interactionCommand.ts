import type { SubmitAssistantInput } from '@/api/assistant'
import type { JsonObject } from '@/schemas/agent-contracts/common'
import { AssistantRejectReasonSchema, type TaskWaiting } from '@/schemas/assistant-contracts'

import type { InteractionBlock } from './replyLabel'

export interface InteractionCommand {
  input: SubmitAssistantInput
  /** 发送前锁住卡片；没能开始发送时由宿主释放。 */
  hold: boolean
  /** 单选卡的已选值：服务端确认未保存后重选同一项可沿用上次的 client_request_id。 */
  pickedChoice: string | null
}

const send = (input: SubmitAssistantInput, hold = false): InteractionCommand => ({ input, hold, pickedChoice: null })

/**
 * 卡片提交值 → 助手命令。纯函数：只看冻结的卡片与签发它的等待点，不写 CRM、不读宿主状态。
 * 不构成合法命令的提交返回 null；边界选择、等待点核对与处置卡结算中的拦截由宿主在调用前完成。
 */
export function resolveInteractionCommand(block: InteractionBlock, source: TaskWaiting, values: JsonObject): InteractionCommand | null {
  const choice = typeof values['choice'] === 'string' ? values['choice'] : ''
  if (block.business_action === 'settle_follow_up_disposition') {
    const choices = values['choices']
    if (!Array.isArray(choices) || !choices.every((item): item is string => typeof item === 'string')) return null
    const suppressWeek = values['suppress_week']
    if (suppressWeek !== undefined && typeof suppressWeek !== 'boolean') return null
    return send({ kind: 'submit_field', choices, ...(suppressWeek !== undefined ? { suppress_week: suppressWeek } : {}) })
  }
  // 「修改内容」 is retired: no command maps to it any more, and an old client's click is not a command.
  if (choice === 'request_edit') return null
  if (typeof values['revise_activity_kind'] === 'string') {
    // 行内改类型只换元数据：回带确认卡的 form_revision，服务端据此拒绝过期的卡。
    const formRevision = block.form_revision
    if (formRevision == null) return null
    return send({ kind: 'revise_confirmation_metadata', choice: values['revise_activity_kind'], form_revision: formRevision })
  }
  if (typeof values['revise_deal_journey'] === 'string') {
    // 行内改选绑定旅程只换元数据：回带确认卡的 form_revision，服务端据此拒绝过期的卡。
    const formRevision = block.form_revision
    if (formRevision == null) return null
    return send({ kind: 'revise_confirmation_metadata', choice: values['revise_deal_journey'], form_revision: formRevision })
  }
  if (block.interaction_type === 'confirmation') {
    if (choice === 'confirm') return send({ kind: 'confirm', choice: 'confirm' })
    if (choice !== 'cancel') return null
    const reason = AssistantRejectReasonSchema.safeParse(values['reason'])
    return send({ kind: 'confirm', choice: 'reject', ...(reason.success ? { reason: reason.data } : {}) })
  }
  if (block.interaction_type === 'choice') {
    if (choice !== '') return { input: { kind: 'submit_field', choice }, hold: false, pickedChoice: choice }
    const typed = typeof values['text'] === 'string' ? values['text'].trim() : ''
    return typed === '' ? null : send({ kind: 'submit_field', text: typed }, true)
  }
  if (block.interaction_type === 'text_input') {
    const answer = typeof values['text'] === 'string' ? values['text'].trim() : ''
    return answer === '' ? null : send({ kind: 'submit_field', text: answer }, true)
  }
  if (block.business_action === 'provide_follow_up_content' && values['cancel'] === true) return send({ kind: 'cancel' })
  if (source.type === 'ENTITY_FORM') {
    const formRevision = source.form_revision
    if (formRevision == null) return null
    const onlyChoice = Object.keys(values).length === 1 && (choice === 'cancel' || choice === 'defer')
    return send(onlyChoice
      ? { kind: 'submit_form', form_revision: formRevision, choice }
      : { kind: 'submit_form', form_revision: formRevision, values })
  }
  if (source.type === 'PROPOSAL_FORM' || source.type === 'CONFIRMATION_EDIT') {
    const formRevision = source.form_revision
    if (formRevision == null) return null
    // Cancelling a proposal form backs out of the form; it does not edit the activity.
    if (choice === 'cancel' && Object.keys(values).length === 1) {
      return send({ kind: 'submit_form', form_revision: formRevision, choice: 'cancel' })
    }
    if (source.type === 'PROPOSAL_FORM') return send({ kind: 'submit_form', form_revision: formRevision, values })
    const editValues = { ...values }
    // The coordinator accepts newline text and converts it to canonical participant lists.
    for (const key of ['internal_participants', 'customer_participants']) {
      const raw = editValues[key]
      if (typeof raw === 'string') {
        editValues[key] = raw.split(/\r\n?|\n/).map((line) => line.trim()).filter(Boolean).join('\n')
      }
    }
    return send({ kind: 'submit_form', form_revision: formRevision, values: editValues })
  }
  const fieldKey = block.fields[0]?.key
  const raw = fieldKey === undefined ? values['text'] : values[fieldKey]
  const answer = typeof raw === 'string' ? raw.trim() : ''
  return answer === '' ? null : send({ kind: 'submit_field', text: answer })
}

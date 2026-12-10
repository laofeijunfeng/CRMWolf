import { z } from 'zod'
import type { CustomerActivityCreate } from '@/api/customerActivity'

/** Validation shared by `FollowUpFormDialog` and the 客户动态 inline composer. */
export const FollowUpFormSchema = z.object({
  method: z.string().min(1, '请选择活动类型'),
  content: z.string().min(1, '请输入活动内容').max(20000, '内容不能超过20000字'),
  next_follow_time: z.string().optional(),
  next_action: z.string().max(200, '动作不能超过200字').optional()
})

export type FollowUpFormValues = z.infer<typeof FollowUpFormSchema>

export const FOLLOW_UP_FORM_EMPTY_VALUES: FollowUpFormValues = {
  method: '',
  content: '',
  next_follow_time: '',
  next_action: ''
}

export const FOLLOW_UP_METHOD_OPTIONS: { value: string; label: string }[] = [
  { value: 'PHONE_FOLLOW_UP', label: '电话' },
  { value: 'WECHAT_FOLLOW_UP', label: '微信' },
  { value: 'VISIT_FOLLOW_UP', label: '拜访' },
  { value: 'EMAIL_FOLLOW_UP', label: '邮件' },
  { value: 'ONLINE_MEETING', label: '线上会议' },
  { value: 'OFFLINE_MEETING', label: '线下会议' },
  { value: 'OTHER_FOLLOW_UP', label: '其他' }
]

function toOptionalText(value: string | undefined): string | null {
  const normalizedValue = value?.trim()
  return normalizedValue === undefined || normalizedValue.length === 0 ? null : normalizedValue
}

export function toFollowUpActivityPayload(values: FollowUpFormValues): CustomerActivityCreate {
  const nextFollowTime = toOptionalText(values.next_follow_time)
  return {
    activity_kind: values.method,
    source_content: values.content,
    next_follow_time: nextFollowTime,
    next_follow_time_source: nextFollowTime === null ? null : 'USER',
    next_action: toOptionalText(values.next_action)
  }
}

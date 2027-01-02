import type {
  FollowUpTaskBusinessType,
  FollowUpTaskItem,
  FollowUpTaskLinkedEntityType,
  TodoAssigneeCandidatesResponse,
} from '@/api/followUpTask'
export type TodoDueTone = 'overdue' | 'today' | 'soon' | 'future' | 'closed' | 'empty'

export interface TodoEntityOption {
  entityType: FollowUpTaskLinkedEntityType
  entityId: string | number
  label: string
  typeLabel: string
  sublabel?: string
}

export interface TodoCompleteTaskInput {
  public_id: string
  title: string
  business_type?: string | null
  business_type_label?: string | null
  due_at?: string | null
  due_at_granularity?: string | null
  status?: string
  customer?: { public_id: string; name?: string; account_name?: string } | null
  creator_info?: { id: string; name: string } | null
  linked_entity?: {
    entity_type: string
    entity_id?: string | null
    public_id?: string | null
    customer_public_id?: string | null
    customer_name?: string | null
    display_label?: string
  } | null
  is_external_business_type?: boolean
  can_create_activity_on_customer?: boolean
}

export const TODO_ENTITY_SHORT_LABELS: Record<FollowUpTaskLinkedEntityType, string> = {
  LEAD: '线索',
  CUSTOMER: '客户',
  OPPORTUNITY: '商机',
  CONTRACT: '合同',
  PAYMENT_PLAN: '回款',
  INVOICE: '发票',
  DEAL_JOURNEY: '旅程',
}

export const TODO_ENTITY_FULL_LABELS: Record<FollowUpTaskLinkedEntityType, string> = {
  LEAD: '线索',
  CUSTOMER: '客户',
  OPPORTUNITY: '商机',
  CONTRACT: '合同',
  PAYMENT_PLAN: '回款计划',
  INVOICE: '发票',
  DEAL_JOURNEY: '业务旅程',
}
export interface TodoBusinessTypeOption {
  value: FollowUpTaskBusinessType
  label: string
  isExternal: boolean
  defaultMemberRole: 'SALES' | 'PRESALES' | 'DELIVERY' | 'SUPPORT' | 'OTHER'
  memberRoleLabel: string
}

export const TODO_BUSINESS_TYPE_OPTIONS: readonly TodoBusinessTypeOption[] = [
  { value: 'CUSTOMER_FOLLOW_UP', label: '客户跟进', isExternal: true, defaultMemberRole: 'SALES', memberRoleLabel: '销售' },
  { value: 'PRESALES_SUPPORT', label: '售前支持', isExternal: false, defaultMemberRole: 'PRESALES', memberRoleLabel: '售前' },
  { value: 'DELIVERY_AFTERSALES', label: '交付与售后', isExternal: true, defaultMemberRole: 'DELIVERY', memberRoleLabel: '交付' },
  { value: 'RENEWAL_CALLBACK', label: '续费回访', isExternal: true, defaultMemberRole: 'SUPPORT', memberRoleLabel: '客户成功' },
  { value: 'CONTRACT_LEGAL', label: '合同法务', isExternal: false, defaultMemberRole: 'OTHER', memberRoleLabel: '协作' },
  { value: 'FINANCE_PAYMENT', label: '财务回款', isExternal: false, defaultMemberRole: 'OTHER', memberRoleLabel: '协作' },
  { value: 'OTHER_COLLABORATION', label: '其他协作', isExternal: false, defaultMemberRole: 'OTHER', memberRoleLabel: '协作' },
]

export const TODO_BUSINESS_TYPE_LABELS: Record<string, string> = Object.fromEntries(
  TODO_BUSINESS_TYPE_OPTIONS.map((item) => [item.value, item.label]),
)

export const EXTERNAL_TODO_BUSINESS_TYPES: Record<string, true> = {
  CUSTOMER_FOLLOW_UP: true,
  DELIVERY_AFTERSALES: true,
  RENEWAL_CALLBACK: true,
}

export function getTodoBusinessTypeLabel(value: string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '客户跟进'
  return TODO_BUSINESS_TYPE_LABELS[value] ?? '其他协作'
}

export function isExternalTodoBusinessType(value: string | null | undefined): boolean {
  if (value === null || value === undefined || value === '') return true
  return EXTERNAL_TODO_BUSINESS_TYPES[value] === true
}

export function getMemberRoleForBusinessType(
  value: string | null | undefined,
): { role: 'SALES' | 'PRESALES' | 'DELIVERY' | 'SUPPORT' | 'OTHER'; label: string } {
  const found = TODO_BUSINESS_TYPE_OPTIONS.find((item) => item.value === value)
  if (found !== undefined) {
    return { role: found.defaultMemberRole, label: found.memberRoleLabel }
  }
  return { role: 'OTHER', label: '协作' }
}

export function shouldDefaultToActivityCompletion(
  task: Pick<FollowUpTaskItem, 'business_type' | 'is_external_business_type' | 'can_create_activity_on_customer'> | null | undefined,
): boolean {
  if (task === null || task === undefined) return false
  const isExternal = task.is_external_business_type ?? isExternalTodoBusinessType(task.business_type)
  return isExternal && task.can_create_activity_on_customer === true
}


export const TODO_TIME_SLOT_OPTIONS: readonly { value: string; label: string }[] = [
  { value: '09:00', label: '09:00' },
  { value: '10:00', label: '10:00' },
  { value: '11:00', label: '11:00' },
  { value: '12:00', label: '12:00' },
  { value: '14:00', label: '14:00' },
  { value: '15:00', label: '15:00' },
  { value: '16:00', label: '16:00' },
  { value: '17:00', label: '17:00' },
  { value: '18:00', label: '18:00' },
  { value: '19:00', label: '19:00' },
  { value: '20:00', label: '20:00' },
  { value: '21:00', label: '21:00' },
]

function padTwo(value: number): string {
  return String(value).padStart(2, '0')
}

/**
 * Q3=A: 默认截止时间为今天 18:00；若当前已过 18:00，则默认明天 18:00。
 */
export function defaultCollaborationDueParts(now: Date = new Date()): { date: Date; timeSlot: string } {
  const target = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 18, 0, 0, 0)
  if (now.getHours() >= 18) {
    target.setDate(target.getDate() + 1)
  }
  return {
    date: new Date(target.getFullYear(), target.getMonth(), target.getDate()),
    timeSlot: '18:00',
  }
}

export function combineDueDateAndTime(date: Date, timeSlot: string): string {
  const [hourRaw = '18', minuteRaw = '00'] = timeSlot.split(':')
  const hour = Math.min(23, Math.max(0, Number.parseInt(hourRaw, 10) || 18))
  const minute = Math.min(59, Math.max(0, Number.parseInt(minuteRaw, 10) || 0))
  return `${date.getFullYear()}-${padTwo(date.getMonth() + 1)}-${padTwo(date.getDate())}T${padTwo(hour)}:${padTwo(minute)}:00`
}

export function splitIsoDueDateAndTime(iso: string | null | undefined): { date: Date; timeSlot: string } {
  if (iso === null || iso === undefined || iso === '') return defaultCollaborationDueParts()
  const parsed = new Date(iso)
  if (Number.isNaN(parsed.getTime())) return defaultCollaborationDueParts()
  const timeSlot = `${padTwo(parsed.getHours())}:${padTwo(parsed.getMinutes())}`
  return {
    date: new Date(parsed.getFullYear(), parsed.getMonth(), parsed.getDate()),
    timeSlot,
  }
}

export function formatShortDueDateLabel(date: Date | null, timeSlot: string): string {
  if (!date) return '选择截止时间'
  const now = new Date()
  const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const targetStart = new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()
  const diffDays = Math.round((targetStart - todayStart) / 86_400_000)
  if (diffDays === 0) return `今天 ${timeSlot}`
  if (diffDays === 1) return `明天 ${timeSlot}`
  return `${padTwo(date.getMonth() + 1)}-${padTwo(date.getDate())} ${timeSlot}`
}

export interface TodoDueInput {
  due_at?: string | null | undefined
  due_at_granularity?: string | null | undefined
  status?: string | undefined
}

/** 没有具体时刻的到期（按天 / 周 / 月）当天整天不算逾期，与后端急项计数同一口径；未返回粒度时按时刻判断。 */
function isDayLevelDue(granularity: string | null | undefined): boolean {
  return granularity !== null && granularity !== undefined && granularity !== '' && granularity !== 'DATETIME'
}

export function formatRelativeTodoDue(
  todo: TodoDueInput,
  now: Date = new Date(),
): { label: string; tone: TodoDueTone } {
  const { due_at: dueAt, status } = todo
  if (dueAt === null || dueAt === undefined || dueAt === '') return { label: '未设置', tone: 'empty' }
  const due = new Date(dueAt)
  if (Number.isNaN(due.getTime())) return { label: dueAt, tone: 'empty' }

  const hhmm = `${padTwo(due.getHours())}:${padTwo(due.getMinutes())}`
  const md = `${padTwo(due.getMonth() + 1)}-${padTwo(due.getDate())}`
  const isClosed = status === 'COMPLETED' || status === 'CANCELLED'
  if (isClosed) {
    return { label: `${md} ${hhmm}`, tone: 'closed' }
  }

  const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const dueDayStart = new Date(due.getFullYear(), due.getMonth(), due.getDate()).getTime()
  const diffDays = Math.round((dueDayStart - todayStart) / 86_400_000)

  const dayLevel = isDayLevelDue(todo.due_at_granularity)
  if (dayLevel ? diffDays < 0 : due.getTime() < now.getTime()) {
    const overdueDays = dayLevel
      ? -diffDays
      : Math.max(1, Math.ceil((now.getTime() - due.getTime()) / 86_400_000))
    return { label: `逾期 ${overdueDays} 天`, tone: 'overdue' }
  }
  if (diffDays === 0) {
    return { label: `今日 ${hhmm}`, tone: 'today' }
  }
  if (diffDays === 1) {
    return { label: `明天 ${hhmm}`, tone: 'soon' }
  }
  return { label: `${md} ${hhmm}`, tone: 'future' }
}

export function isCollaborationTodo(task: Pick<FollowUpTaskItem, 'task_kind'> | null | undefined): boolean {
  return task?.task_kind === 'COLLABORATION'
}

export function isTaskEditable(task: Pick<FollowUpTaskItem, 'status' | 'can_operate'> | null | undefined): boolean {
  return task?.status === 'OPEN' && task.can_operate !== false
}

export function buildAuthorizedCandidatesTitle(candidates: TodoAssigneeCandidatesResponse): string {
  const shortLabel = candidates.entity_type === 'CUSTOMER'
    ? candidates.entity_label
    : `${candidates.entity_type_label} ${candidates.entity_label}`.trim()
  return `有权查看「${shortLabel}」（可直达原单据）`
}

export function buildMaskedCandidatesTitle(candidates: TodoAssigneeCandidatesResponse): string {
  return `无权查看此${candidates.entity_type_label}（指派后仅看任务与客户摘要）`
}

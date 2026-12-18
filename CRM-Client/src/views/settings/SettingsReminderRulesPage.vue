<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import { Check, Plus, Trash2, X } from 'lucide-vue-next'
import reminderRuleApi, { type ReminderRuleWrite } from '@/api/reminderRule'
import type { ReminderCondition, ReminderObjectCatalog, ReminderRecipient, ReminderRule, ReminderRuleRun } from '@/schemas/reminderRule'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import InputField from '@/components/crmwolf/InputField.vue'
import MultiSelect from '@/components/crmwolf/MultiSelect.vue'
import MultiSelectField from '@/components/crmwolf/MultiSelectField.vue'
import SelectField from '@/components/crmwolf/SelectField.vue'
import TextareaField from '@/components/crmwolf/TextareaField.vue'
import { Input } from '@/components/ui/input'
import {
  DetailGroup,
  DetailHero,
  DetailInfoStrip,
  DetailRowList,
  DetailSheet,
  DetailSheetContent,
  DetailSheetDescription,
  DetailSheetFooter,
  DetailSheetHead,
  DetailSheetHeader,
  DetailSheetTitle,
  SpecTable,
  type DetailInfoItem,
  type SpecTableItem,
} from '@/components/ui/detail-sheet'
import { Switch } from '@/components/ui/switch'
import { DataTable, LoadingSkeleton, TopBarTabs } from '@/components/crmwolf'
import { defineListFields } from '@/components/crmwolf/listFieldCatalog'
import type { ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import { settingsListColumn } from '@/views/settings/settingsListCatalog'
import { useSettingsPagination } from '@/views/settings/useSettingsPagination'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { usePageTitle } from '@/composables/usePageTitle'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { getSettingsNavigationItem } from '@/settingsNavigation'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import type { TabItem } from '@/stores/header'
import { toFeedbackError } from '@/types/feedback'
import type { FeedbackError } from '@/types/feedback'
import { handleApiError } from '@/utils/errorHandler'
import SettingsContent from '@/views/settings/SettingsContent.vue'

usePageTitle()

const REMINDER_TIME_OPTIONS = Array.from({ length: 21 }, (_, index) => {
  const minutes = 9 * 60 + index * 30
  const value = `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`
  return { value, label: value }
})
const DEFAULT_CONDITIONS: Record<ReminderRule['object_type'], { statuses: string[], date: string, operator: string, days: number }> = {
  business_journey: { statuses: ['ACTIVE', 'WON'], date: 'last_effective_event_at', operator: 'older_than_days', days: 7 },
  opportunity: { statuses: ['FOLLOWING'], date: 'current_stage_entered_at', operator: 'older_than_days', days: 7 },
  customer: { statuses: ['FOLLOWING'], date: 'last_activity_at', operator: 'older_than_days', days: 7 },
  lead: { statuses: ['FOLLOWING'], date: 'last_modified_time', operator: 'older_than_days', days: 7 },
  follow_up_task: { statuses: ['OPEN'], date: 'due_at', operator: 'due_in_days', days: 0 },
  approval: { statuses: ['PENDING'], date: 'created_time', operator: 'older_than_days', days: 7 },
  payment_plan: { statuses: ['PENDING', 'OVERDUE', 'PARTIAL'], date: 'due_date', operator: 'due_in_days', days: 0 },
}

const teamStore = useTeamStore()
const permissionStore = usePermissionStore()
const { canAccess, permissionsUnavailable, permissionsPending } = useSettingsAccess()
const settingsItem = getSettingsNavigationItem('reminder-rules')
const hasAccess = computed(() => settingsItem !== undefined && canAccess(settingsItem))
const catalog = ref<ReminderObjectCatalog[]>([])
const objectOptions = computed(() => catalog.value.map((item) => ({ value: item.object_type, label: item.label })))
const catalogError = ref<FeedbackError | null>(null)
const canPublish = computed(() => permissionStore.hasPermission('automation:publish'))
const canCreate = computed(() => hasAccess.value && canPublish.value && permissionStore.hasPermission('automation:create') && catalog.value.length > 0 && catalogError.value === null)
const canEdit = computed(() => hasAccess.value && permissionStore.hasPermission('automation:edit') && catalog.value.length > 0 && catalogError.value === null)
const rules = ref<ReminderRule[]>([])
const runs = ref<ReminderRuleRun[]>([])
const teamMembers = ref<ReminderRecipient[]>([])
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)
const runsError = ref<FeedbackError | null>(null)
const recipientsError = ref<FeedbackError | null>(null)
const sheetOpen = ref(false)
const selectedRule = ref<ReminderRule | null>(null)
const saving = ref(false)
const saveError = ref<FeedbackError | null>(null)
const publishError = ref<FeedbackError | null>(null)
const draft = ref<ReminderRuleWrite>(blankRule())
const activeTab = ref<'rules' | 'runs'>('rules')
const reminderTabs: TabItem[] = [
  { key: 'rules', label: '规则' },
  { key: 'runs', label: '运行记录' },
]
const handleTabChange = (key: string): void => {
  if (key === 'rules' || key === 'runs') {
    activeTab.value = key
  }
}
const submittedSearch = ref('')
const displayedRules = computed(() => {
  const query = submittedSearch.value.trim().toLowerCase()
  if (query.length === 0) return rules.value
  return rules.value.filter(rule =>
    rule.name.toLowerCase().includes(query)
    || rule.sentence.toLowerCase().includes(query),
  )
})
const handleSearchApply = (value: string): void => {
  submittedSearch.value = value
}
const handleSearchClear = (): void => {
  submittedSearch.value = ''
}
const {
  page: rulesPage,
  pageSize: rulesPageSize,
  total: rulesTotal,
  paginatedItems: paginatedRules,
  handlePageChange: handleRulesPageChange,
  handlePageSizeChange: handleRulesPageSizeChange,
} = useSettingsPagination(displayedRules, { resetOn: [submittedSearch, activeTab] })
const {
  page: runsPage,
  pageSize: runsPageSize,
  total: runsTotal,
  paginatedItems: paginatedRuns,
  handlePageChange: handleRunsPageChange,
  handlePageSizeChange: handleRunsPageSizeChange,
} = useSettingsPagination(runs, { resetOn: activeTab })
const ruleFields: ListFieldDefinition[] = defineListFields([
  settingsListColumn({ key: 'name', label: '规则', column: { fixed: 'left' } }),
  settingsListColumn({ key: 'object_type', label: '对象', column: { width: '140px' } }),
  settingsListColumn({ key: 'enabled', label: '启用', column: { width: '88px' } }),
])
const runFields: ListFieldDefinition[] = defineListFields([
  settingsListColumn({ key: 'message', label: '提醒内容', column: { fixed: 'left' } }),
  settingsListColumn({ key: 'sent_count', label: '送达', column: { width: '96px' } }),
  settingsListColumn({ key: 'skipped_count', label: '跳过', column: { width: '96px' } }),
  settingsListColumn({ key: 'created_time', label: '时间', column: { width: '168px' } }),
])
let loadGeneration = 0
let editorSession = 0

function blankRule(): ReminderRuleWrite {
  return {
    version: 2,
    name: '',
    object_type: 'business_journey',
    trigger: 'schedule',
    status: null,
    inactive_days: null,
    date_field: null,
    offset_days: 0,
    require_no_new_activity: false,
    trigger_time: '09:00',
    conditions: [],
    recipients: [],
    message_title: '',
    message_template: '',
    channels: ['feishu'],
    notify_once_per_window: true,
  }
}

const activeObject = computed(() => catalog.value.find(item => item.object_type === draft.value.object_type))
const objectLabel = computed(() => activeObject.value?.label ?? '')
const fields = computed(() => activeObject.value?.fields ?? [])
const recipientChoices = computed(() => activeObject.value?.recipients ?? [])
const selectedTeamMembers = computed({
  get: () => draft.value.recipients.filter(value => value.startsWith('user:')).map(value => value.slice(5)),
  set: (userIds: string[]) => {
    draft.value.recipients = [
      ...draft.value.recipients.filter(value => !value.startsWith('user:')),
      ...userIds.map(id => `user:${id}`),
    ]
  },
})
const teamMemberOptions = computed(() => [
  ...draft.value.recipients
    .filter(value => value.startsWith('user:') && !teamMembers.value.some(member => member.id === value.slice(5)))
    .map(value => ({ value: value.slice(5), label: `已离开团队的成员 ${value.slice(5)}` })),
  ...teamMembers.value.map(member => ({ value: member.id, label: member.name })),
])
const conditionField = (condition: ReminderCondition): ReminderObjectCatalog['fields'][number] | undefined => fields.value.find(field => field.value === condition.field)
const conditionFieldOptions = (index: number): { value: string; label: string; disabled: boolean }[] => fields.value.map(field => ({
  value: field.value,
  label: field.label,
  disabled: draft.value.conditions?.some((item, position) => item.field === field.value && position !== index) ?? false,
}))
const conditionOptions = (condition: ReminderCondition): NonNullable<ReminderObjectCatalog['fields'][number]['options']> => conditionField(condition)?.options ?? []
const selectedObject = computed(() => catalog.value.find(item => item.object_type === selectedRule.value?.object_type))
const savedRecipientLabel = (recipient: string): string => selectedObject.value?.recipients.find(choice => choice.value === recipient)?.label
  ?? (recipient.startsWith('user:') ? teamMembers.value.find(member => member.id === recipient.slice(5))?.name : undefined)
  ?? recipient
const savedConditionLabel = (condition: ReminderCondition): string => {
  const field = selectedObject.value?.fields.find(item => item.value === condition.field)
  const operator = field?.operators.find(item => item.value === condition.operator)
  const value = Array.isArray(condition.value)
    ? conditionValues(condition).map(item => field?.options?.find(option => option.value === item)?.label ?? item).join('、')
    : typeof condition.value === 'boolean' ? (condition.value ? '是' : '否') : String(condition.value ?? '')
  return `${field?.label ?? condition.field} ${operator?.label ?? condition.operator}${value ? ` ${value}` : ''}`
}
const conditionValues = (condition: ReminderCondition): string[] => Array.isArray(condition.value) ? condition.value.filter((value): value is string => typeof value === 'string') : []

// 只读面板（纸面骨架）：规则名在顶栏；信息条 / 触发与条件 / 通知与消息 / 条件列表
const ruleReadOnly = computed<boolean>(() => selectedRule.value !== null && (selectedRule.value.version !== 2 || !canEdit.value))
const readOnlyOffsetLabel = computed<string>(() => {
  const offset = selectedRule.value?.offset_days
  if (offset === null || offset === undefined) return '-'
  return offset < 0 ? `提前 ${-offset} 天` : offset > 0 ? `延后 ${offset} 天` : '当天'
})
const readOnlyStatusLabel = computed<string>(() => {
  const rule = selectedRule.value
  if (!rule) return ''
  return selectedObject.value?.fields.find(field => field.value === 'status')?.options?.find(option => option.value === rule.status)?.label ?? rule.status ?? ''
})
const readOnlyChannelLabel = computed<string>(() => (selectedRule.value?.channels ?? [])
  .map(channel => channel === 'in_app' ? '站内通知' : channel === 'feishu' ? '飞书通知' : channel)
  .join('、'))
const readOnlyInfoItems = computed<DetailInfoItem[]>(() => {
  const rule = selectedRule.value
  if (!rule) return []
  const silence = rule.inactive_days !== null && rule.inactive_days !== undefined ? `${rule.inactive_days} 天` : null
  return [
    { key: 'trigger_time', label: '提醒时间', value: rule.trigger_time ?? '-' },
    { key: 'offset_days', label: '提前量', value: readOnlyOffsetLabel.value },
    silence === null
      ? { key: 'status', label: '状态', value: readOnlyStatusLabel.value }
      : { key: 'inactive_days', label: '静默天数', value: silence },
    { key: 'channels', label: '通知渠道', value: readOnlyChannelLabel.value },
  ]
})
const hasText = (value: string | null | undefined): value is string => value !== null && value !== undefined && value !== ''
// 信息条已展示的字段不再进规格表（与审批中心详情同一规则）
const readOnlyStripKeys = computed<Set<string>>(() => new Set(readOnlyInfoItems.value.map((item) => item.key)))
const readOnlyTriggerItems = computed<SpecTableItem[]>(() => {
  const rule = selectedRule.value
  if (!rule) return []
  const items: SpecTableItem[] = [
    { key: 'object_type', label: '业务对象', value: selectedObject.value?.label ?? rule.object_type },
    ...(hasText(rule.status) ? [{ key: 'status', label: '状态', value: readOnlyStatusLabel.value }] : []),
    ...(hasText(rule.trigger_time) ? [{ key: 'trigger_time', label: '提醒时间', value: rule.trigger_time }] : []),
    ...(rule.inactive_days !== null && rule.inactive_days !== undefined ? [{ key: 'inactive_days', label: '静默天数', value: `${rule.inactive_days} 天` }] : []),
    ...(hasText(rule.date_field) ? [{ key: 'date_field', label: '日期字段', value: rule.date_field, mono: true }] : []),
    ...(rule.offset_days !== null && rule.offset_days !== undefined ? [{ key: 'offset_days', label: '提前量', value: readOnlyOffsetLabel.value }] : []),
    ...(rule.require_no_new_activity ? [{ key: 'no_activity', label: '附加条件', value: '期间没有新的客户活动' }] : []),
    { key: 'sentence', label: '触发方式', value: rule.sentence },
  ]
  return items.filter((item) => !readOnlyStripKeys.value.has(item.key ?? ''))
})
const readOnlyConditionItems = computed<{ id: number; label: string }[]>(() =>
  (selectedRule.value?.conditions ?? []).map((condition, index) => ({ id: index, label: savedConditionLabel(condition) })),
)
const readOnlyMessageItems = computed<SpecTableItem[]>(() => {
  const rule = selectedRule.value
  if (!rule) return []
  const items: SpecTableItem[] = [
    { key: 'recipients', label: '接收人', value: rule.recipients.map(savedRecipientLabel).join('、') },
    { key: 'channels', label: '通知渠道', value: readOnlyChannelLabel.value },
    ...(hasText(rule.message_title) ? [{ key: 'message_title', label: '消息标题', value: rule.message_title }] : []),
    { key: 'message_template', label: '消息内容' },
  ]
  return items.filter((item) => !readOnlyStripKeys.value.has(item.key ?? ''))
})

function defaultCondition(field: ReminderObjectCatalog['fields'][number]): ReminderCondition {
  const operator = field.operators[0]?.value ?? ''
  return {
    field: field.value,
    operator,
    value: operator === 'in' ? [] : operator === 'not_empty' ? true : '',
  }
}

function resetForObject(object: ReminderObjectCatalog, selectedUsers: string[] = []): void {
  const preferred = DEFAULT_CONDITIONS[object.object_type]
  const status = object.fields.find(field => field.value === 'status' && field.operators.some(op => op.value === 'in'))
  const date = object.fields.find(field => field.value === preferred.date && field.operators.some(op => op.value === preferred.operator))
  const conditions: ReminderCondition[] = []
  if (status) conditions.push({ field: status.value, operator: 'in', value: preferred.statuses.filter(value => status.options?.some(option => option.value === value) === true) })
  if (date) conditions.push({ field: date.value, operator: preferred.operator, value: preferred.days })
  draft.value = {
    ...blankRule(),
    object_type: object.object_type,
    name: `${object.label}定时提醒`,
    conditions,
    recipients: [...(object.recipients[0] ? [object.recipients[0].value] : []), ...selectedUsers],
    message_title: `${object.label}提醒`,
    message_template: `请关注${object.label}的最新进展。`,
  }
}

function addCondition(): void {
  const used = new Set((draft.value.conditions ?? []).map(item => item.field))
  const next = fields.value.find(field => !used.has(field.value))
  if (next) draft.value.conditions?.push(defaultCondition(next))
}

function removeCondition(index: number): void {
  draft.value.conditions?.splice(index, 1)
}

function changeConditionField(index: number, value: unknown): void {
  const next = fields.value.find(field => field.value === value)
  if (!next || draft.value.conditions?.some((item, position) => position !== index && item.field === next.value) === true) return
  draft.value.conditions?.splice(index, 1, defaultCondition(next))
}

function changeConditionOperator(index: number, value: unknown): void {
  const condition = draft.value.conditions?.[index]
  if (!condition || conditionField(condition)?.operators.some(operator => operator.value === value) !== true) return
  condition.operator = String(value)
  condition.value = value === 'in' ? [] : value === 'not_empty' ? true : ''
}

function updateConditionDays(condition: ReminderCondition, value: unknown): void {
  condition.value = value === '' ? '' : Number(value)
}

const canSaveDraft = computed(() => {
  const value = draft.value
  if (!activeObject.value || !(selectedRule.value ? canEdit.value && selectedRule.value.version === 2 : canCreate.value) || !REMINDER_TIME_OPTIONS.some(option => option.value === value.trigger_time)) return false
  if (!value.name.trim() || (value.message_title?.trim().length ?? 0) === 0 || !value.message_template.trim() || value.recipients.length === 0) return false
  if (value.recipients.some(recipient => !recipientChoices.value.some(choice => choice.value === recipient) && !(recipient.startsWith('user:') && teamMemberOptions.value.some(member => member.value === recipient.slice(5))))) return false
  const conditions = value.conditions ?? []
  if (!conditions.length || new Set(conditions.map(condition => condition.field)).size !== conditions.length) return false
  return conditions.every(condition => {
    const field = conditionField(condition)
    if (field?.operators.some(option => option.value === condition.operator) !== true) return false
    if (condition.operator === 'in') return Array.isArray(condition.value) && condition.value.length > 0 && new Set(condition.value).size === condition.value.length && condition.value.every(option => typeof option === 'string' && field.options?.some(choice => choice.value === option) === true)
    if (condition.operator === 'not_empty') return condition.value === true
    return (condition.operator === 'older_than_days' || condition.operator === 'due_in_days') && typeof condition.value === 'number' && Number.isInteger(condition.value) && condition.value >= 0 && condition.value <= 36500
  })
})

const sentence = computed(() => {
  const rows = (draft.value.conditions ?? []).map(condition => {
    const field = conditionField(condition)
    const operator = field?.operators.find(item => item.value === condition.operator)
    const value = condition.operator === 'in'
      ? conditionValues(condition).map(item => field?.options?.find(option => option.value === item)?.label ?? item).join('、')
      : condition.operator === 'not_empty' ? '' : ''
    return `${field?.label ?? condition.field} ${operator?.label?.replace('N', String(condition.value === '' ? '—' : condition.value)) ?? condition.operator}${value ? ` ${value}` : ''}`
  })
  const names = [
    ...recipientChoices.value.filter(choice => draft.value.recipients.includes(choice.value)).map(choice => choice.label),
    ...teamMembers.value.filter(member => draft.value.recipients.includes(`user:${member.id}`)).map(member => member.name),
  ]
  return `每天 ${draft.value.trigger_time ?? '—'} 检查${objectLabel.value}：${rows.length ? rows.join('，并且 ') : '请添加条件'}；满足时通知${names.join('、') || '待选择成员'}。`
})

let lastLoadedTeamId: number | undefined
const loadRules = async (expectedGeneration?: number): Promise<void> => {
  if (expectedGeneration !== undefined && expectedGeneration !== loadGeneration) return
  const generation = ++loadGeneration
  const teamId = teamStore.currentTeam?.id
  const isCurrent = (): boolean => generation === loadGeneration && teamStore.currentTeam?.id === teamId && hasAccess.value
  const shouldClearExisting = !hasAccess.value || teamId === undefined || teamId !== lastLoadedTeamId
  if (shouldClearExisting) {
    rules.value = []
    runs.value = []
    teamMembers.value = []
    catalog.value = []
  }
  lastLoadedTeamId = hasAccess.value ? teamId : undefined
  catalogError.value = null
  loadError.value = null
  runsError.value = null
  recipientsError.value = null
  publishError.value = null
  if (!sheetOpen.value) {
    saveError.value = null
    selectedRule.value = null
    draft.value = blankRule()
  }
  loading.value = hasAccess.value && teamId !== undefined
  if (!loading.value) return
  try {
    const nextCatalog = await reminderRuleApi.catalog()
    if (!isCurrent()) return
    catalog.value = nextCatalog
    if (nextCatalog.length === 0) catalogError.value = { title: '无法加载提醒字段', description: '服务端未提供可用的提醒对象。' }
  } catch (error: unknown) {
    if (!isCurrent()) return
    catalogError.value = toFeedbackError(error, '提醒字段')
  }
  try {
    const nextRules = await reminderRuleApi.list()
    if (!isCurrent()) return
    rules.value = nextRules
  } catch (error: unknown) {
    if (!isCurrent()) return
    loadError.value = toFeedbackError(error, '提醒规则')
  }
  try {
    const nextRuns = await reminderRuleApi.listRuns()
    if (!isCurrent()) return
    runs.value = nextRuns
  } catch (error: unknown) {
    if (!isCurrent()) return
    runsError.value = toFeedbackError(error, '运行记录')
  }
  try {
    const nextMembers = await reminderRuleApi.recipients()
    if (!isCurrent()) return
    teamMembers.value = nextMembers
  } catch (error: unknown) {
    if (!isCurrent()) return
    recipientsError.value = toFeedbackError(error, '团队成员')
  } finally {
    if (isCurrent()) loading.value = false
  }
}

const openCreate = (): void => {
  if (saving.value) return
  const first = catalog.value[0]
  if (!canCreate.value || !first) return
  selectedRule.value = null
  saveError.value = null
  resetForObject(first)
  editorSession += 1
  sheetOpen.value = true
}

const openRule = (rule: ReminderRule): void => {
  if (saving.value) return
  selectedRule.value = rule
  saveError.value = null
  if (rule.version === 2) {
    draft.value = {
      version: 2,
      name: rule.name,
      object_type: rule.object_type,
      trigger: rule.trigger,
      status: rule.status ?? null,
      inactive_days: rule.inactive_days ?? null,
      date_field: rule.date_field ?? null,
      offset_days: rule.offset_days ?? 0,
      require_no_new_activity: rule.require_no_new_activity,
      trigger_time: rule.trigger_time ?? null,
      conditions: rule.conditions.map(condition => ({ ...condition, value: condition.operator === 'in' ? conditionValues(condition) : condition.value })),
      recipients: [...rule.recipients],
      message_title: rule.message_title ?? null,
      message_template: rule.message_template,
      channels: rule.channels.filter((channel): channel is 'in_app' | 'feishu' => channel === 'in_app' || channel === 'feishu'),
      notify_once_per_window: rule.notify_once_per_window,
    }
  }
  editorSession += 1
  sheetOpen.value = true
}

const closeSheet = (): void => {
  if (saving.value) return
  sheetOpen.value = false
}

const selectObject = (value: unknown): void => {
  const object = catalog.value.find(item => item.object_type === value)
  if (!object) return
  const selectedUsers = draft.value.recipients.filter(recipient => recipient.startsWith('user:'))
  resetForObject(object, selectedUsers)
}

const updateObjectRecipients = (values: string[]): void => {
  draft.value.recipients = [
    ...values,
    ...draft.value.recipients.filter(value => value.startsWith('user:')),
  ]
}

const saveRule = async (): Promise<void> => {
  if (!canSaveDraft.value || saving.value) return
  const generation = loadGeneration
  const session = editorSession
  saveError.value = null
  saving.value = true
  try {
    if (selectedRule.value) await reminderRuleApi.update(selectedRule.value.id, draft.value, selectedRule.value.revision)
    else await reminderRuleApi.create(draft.value)
    if (generation !== loadGeneration || session !== editorSession) return
    sheetOpen.value = false
    toast.success(selectedRule.value ? '提醒规则已更新' : '提醒规则已启用')
    await loadRules(generation)
  } catch (error: unknown) {
    if (generation === loadGeneration && session === editorSession) {
      if (selectedRule.value && (error as { response?: { status?: number } })?.response?.status === 409) {
        saveError.value = { title: '提醒规则已被他人修改', description: '请刷新后重试；当前未保存的草稿仍保留在编辑器中。' }
      } else handleApiError(error, '保存提醒规则')
    }
  } finally {
    saving.value = false
  }
}

const toggleEnabled = async (rule: ReminderRule, enabled: boolean): Promise<void> => {
  if (!canPublish.value || saving.value) return
  const generation = loadGeneration
  const teamId = teamStore.currentTeam?.id
  publishError.value = null
  try {
    const updated = await reminderRuleApi.setEnabled(rule.id, enabled, rule.revision)
    if (generation !== loadGeneration || teamStore.currentTeam?.id !== teamId) return
    const current = rules.value.find(item => item.id === updated.id)
    if (current && current.revision <= updated.revision) {
      rules.value = rules.value.map(item => item.id === updated.id ? updated : item)
    }
  } catch (error: unknown) {
    if (generation === loadGeneration && teamStore.currentTeam?.id === teamId) {
      if ((error as { response?: { status?: number } })?.response?.status === 409) {
        publishError.value = { title: '提醒规则已被他人修改', description: '请刷新后重试。' }
      } else handleApiError(error, enabled ? '启用提醒规则' : '停用提醒规则')
    }
  }
}

useTopBarRegistration({
  actionDeps: [canCreate],
  actions: () => [{ id: 'create-reminder-rule', label: '新建规则', type: 'primary', icon: Plus, visible: canCreate.value, handler: openCreate }],
})

watch([hasAccess, (): number | undefined => teamStore.currentTeam?.id], (): void => { void loadRules() }, { immediate: true })
</script>

<template>
  <SettingsContent ariaLabel="提醒规则">
    <ErrorState v-if="permissionsUnavailable" variant="error" title="权限信息暂不可用" description="暂时无法确认你的团队设置权限。" />
    <LoadingSkeleton v-else-if="permissionsPending" type="table" :rows="6" />
    <ErrorState v-else-if="!hasAccess" variant="forbidden" title="暂无访问权限" description="你没有访问提醒规则的权限。" />
    <template v-else>
      <div v-if="activeTab === 'rules' && (catalogError || recipientsError || publishError)" class="mb-4 flex flex-col gap-3">
        <ErrorState v-if="catalogError" variant="error" :title="catalogError.title" :description="catalogError.description" />
        <ErrorState v-if="recipientsError" variant="error" :title="recipientsError.title" :description="recipientsError.description" />
        <ErrorState v-if="publishError" variant="error" :title="publishError.title" :description="publishError.description" />
      </div>
      <DataTable
        v-if="activeTab === 'rules'"
        density="compact"
        :fields="ruleFields"
        :data="paginatedRules"
        :loading="loading"
        :load-error="loadError"
        :page="rulesPage"
        :page-size="rulesPageSize"
        :total="rulesTotal"
        height="calc(100vh - 65px)"
        height-strategy="fill"
        scroll-mode="contained"
        compact-pagination
        row-interactive
        empty-title="还没有提醒规则"
        empty-description="新建一条按字段条件每天检查的提醒。"
        :empty-reason="submittedSearch.trim() !== '' ? 'filtered' : 'not-created'"
        search-enabled
        :search="submittedSearch"
        search-placeholder="搜索规则名称或说明"
        :search-loading="loading"
        @update:page="handleRulesPageChange"
        @update:page-size="handleRulesPageSizeChange"
        @search-apply="handleSearchApply"
        @search-clear="handleSearchClear"
        @filter-reset="handleSearchClear"
        @retry="loadRules"
        @row-click="(row: ReminderRule) => openRule(row)"
      >
        <template #toolbarLeft>
          <TopBarTabs
            :tabs="reminderTabs"
            :active-tab="activeTab"
            :show-custom-menu="false"
            @change="handleTabChange"
          />
        </template>
        <template v-if="canCreate" #tableTools>
          <Button
            type="button"
            size="sm"
            class="h-8 gap-space-1 px-space-4 text-caption font-medium shadow-1"
            @click="openCreate"
          >
            <Plus class="size-3.5" aria-hidden="true" />
            新建规则
          </Button>
        </template>
        <template #cell-name="{ row }">
          <div class="min-w-0">
            <div class="font-medium text-foreground">{{ row.name }}</div>
            <div class="mt-1 text-xs text-muted-foreground">
              {{ row.version === 1 && row.trigger === 'change' ? '旧版状态变化规则不执行，请停用后新建每日检查规则。' : row.sentence }}
            </div>
          </div>
        </template>
        <template #cell-object_type="{ row }">
          <Badge variant="secondary">{{ catalog.find(item => item.object_type === row.object_type)?.label ?? row.object_type }}</Badge>
        </template>
        <template #cell-enabled="{ row }">
          <div class="inline-flex items-center" @click.stop>
            <Switch
              :model-value="row.enabled"
              :disabled="!canPublish || saving"
              :aria-label="`${row.enabled ? '停用' : '启用'}${row.name}`"
              @update:model-value="toggleEnabled(row, $event)"
            />
          </div>
        </template>
      </DataTable>
      <DataTable
        v-else
        density="compact"
        :fields="runFields"
        :data="paginatedRuns"
        :loading="loading"
        :load-error="runsError"
        :page="runsPage"
        :page-size="runsPageSize"
        :total="runsTotal"
        height="calc(100vh - 65px)"
        height-strategy="fill"
        scroll-mode="contained"
        compact-pagination
        empty-title="还没有发出的提醒"
        empty-reason="not-created"
        @update:page="handleRunsPageChange"
        @update:page-size="handleRunsPageSizeChange"
        @retry="loadRules"
      >
        <template #toolbarLeft>
          <TopBarTabs
            :tabs="reminderTabs"
            :active-tab="activeTab"
            :show-custom-menu="false"
            @change="handleTabChange"
          />
        </template>
        <template v-if="canCreate" #tableTools>
          <Button
            type="button"
            size="sm"
            class="h-8 gap-space-1 px-space-4 text-caption font-medium shadow-1"
            @click="openCreate"
          >
            <Plus class="size-3.5" aria-hidden="true" />
            新建规则
          </Button>
        </template>
        <template #cell-message="{ row }">
          <span class="font-medium text-foreground">{{ row.message }}</span>
        </template>
        <template #cell-sent_count="{ row }">
          <span class="tabular-nums">{{ row.sent_count }}</span>
        </template>
        <template #cell-skipped_count="{ row }">
          <span class="tabular-nums">{{ row.skipped_count }}</span>
        </template>
        <template #cell-created_time="{ row }">
          <span class="tabular-nums text-muted-foreground">{{ row.created_time }}</span>
        </template>
      </DataTable>
    </template>
  </SettingsContent>

  <DetailSheet :open="sheetOpen" @update:open="(open: boolean): void => { if (!open) closeSheet() }">
    <DetailSheetContent @interact-outside="(event: Event): void => { if (saving) event.preventDefault() }" @escape-key-down="(event: Event): void => { if (saving) event.preventDefault() }">
      <!-- 只读：桌面走纸面顶栏（< 768px 隐藏），原顶栏只在 < 768px 保留；编辑态顶栏原样 -->
      <DetailSheetHead v-if="ruleReadOnly">
        <DetailHero :title="selectedRule?.name ?? '提醒详情'" :initial="selectedRule?.name.charAt(0) || '提'" :facts="['查看已保存的规则内容。']">
          <template #badge>
            <Badge
              variant="secondary"
              :class="selectedRule?.enabled ? 'bg-tone-success/10 text-tone-success hover:bg-tone-success/10' : ''"
            >
              {{ selectedRule?.enabled ? '已启用' : '已停用' }}
            </Badge>
            <Badge variant="secondary">{{ selectedObject?.label ?? selectedRule?.object_type }}</Badge>
            <Badge v-if="selectedRule?.version !== 2" variant="outline">旧版规则</Badge>
          </template>
        </DetailHero>
      </DetailSheetHead>
      <DetailSheetHeader
        class="shrink-0 border-b border-border px-space-4 py-space-4 sm:px-space-6"
        :class="ruleReadOnly ? 'hidden max-sm:flex' : undefined"
      >
        <div class="flex items-start gap-space-3">
          <Avatar class="h-12 w-12 shrink-0 bg-wash-hover text-xl font-semibold text-brand" aria-hidden="true">
            <AvatarFallback>{{ selectedRule?.name.charAt(0) || '提' }}</AvatarFallback>
          </Avatar>
          <div class="grid min-w-0 flex-1 gap-space-1">
            <DetailSheetTitle class="text-title font-semibold break-words">
              {{ selectedRule ? selectedRule.version === 2 && canEdit ? '编辑提醒' : '提醒详情' : '新建提醒' }}
            </DetailSheetTitle>
            <DetailSheetDescription class="flex flex-wrap items-center gap-space-2 text-caption text-muted-foreground">
              <template v-if="selectedRule">
                <Badge
                  variant="secondary"
                  :class="selectedRule.enabled ? 'bg-tone-success/10 text-tone-success hover:bg-tone-success/10' : ''"
                >
                  {{ selectedRule.enabled ? '已启用' : '已停用' }}
                </Badge>
                <Badge variant="secondary">{{ selectedObject?.label ?? selectedRule.object_type }}</Badge>
                <Badge v-if="selectedRule.version !== 2" variant="outline">旧版规则</Badge>
              </template>
              <span>{{ selectedRule && (selectedRule.version !== 2 || !canEdit) ? '查看已保存的规则内容。' : '设置触发时间和字段条件，再配置飞书消息。' }}</span>
            </DetailSheetDescription>
          </div>
        </div>
      </DetailSheetHeader>
      <ErrorState v-if="saveError" variant="error" :title="saveError.title" :description="saveError.description" class="mx-space-4 mt-space-4 sm:mx-space-6" />
      <!-- 只读：纸面骨架（信息条 + 两个内嵌分组，单栏自上而下）；规则名在顶栏，正文不再重复 -->
      <div v-if="ruleReadOnly" class="flex min-h-0 flex-1 flex-col gap-space-4 overflow-y-auto p-space-4 sm:p-space-6">
        <DetailInfoStrip :items="readOnlyInfoItems" />
        <!-- 两个内嵌分组各占一个栏 div：不做相邻兄弟，避免吃到分组间的发丝线；< 768px 保持原来的 4px 间距 -->
        <div class="flex min-w-0 flex-col gap-space-4 max-sm:gap-space-1">
          <div class="flex min-w-0 flex-col">
            <DetailGroup title="触发与条件" contained>
              <p
                v-if="selectedRule?.version !== 2"
                class="rounded-md border border-tone-warning/30 bg-tone-warning/10 px-space-3 py-space-2 text-caption text-foreground"
              >
                旧版规则仅供查看，不能使用新版编辑器修改。
              </p>
              <SpecTable :items="readOnlyTriggerItems" />
              <DetailRowList
                v-if="readOnlyConditionItems.length > 0"
                title="条件"
                :items="readOnlyConditionItems"
                :collapse="false"
              >
                <template #itemMain="{ item }">{{ item.label }}</template>
              </DetailRowList>
            </DetailGroup>
          </div>
          <div class="flex min-w-0 flex-col">
            <DetailGroup title="通知与消息" contained>
              <SpecTable :items="readOnlyMessageItems">
                <template #value-message_template>
                  <span class="whitespace-pre-wrap">{{ selectedRule?.message_template }}</span>
                </template>
              </SpecTable>
            </DetailGroup>
          </div>
        </div>
      </div>
      <div v-else class="grid min-h-0 flex-1 gap-space-4 overflow-y-auto bg-background p-space-4 sm:p-space-6 lg:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
        <section class="space-y-3">
          <h3 class="text-sm font-semibold">当以下情况发生时</h3>
          <div class="space-y-4 rounded-xl border border-hairline bg-card p-4 shadow-1">
            <p class="text-xs text-muted-foreground">第 1 步</p>
            <InputField id="reminder-rule-name" label="规则名称" :model-value="draft.name" placeholder="规则名称" @update:model-value="draft.name = String($event)" />
            <SelectField id="reminder-rule-object" label="选择业务对象" :model-value="draft.object_type" :options="objectOptions" @update:model-value="selectObject" />
            <SelectField
              id="reminder-rule-time"
              label="每日检查时间"
              :model-value="draft.trigger_time ?? '09:00'"
              :options="REMINDER_TIME_OPTIONS"
              content-class="max-h-72"
              helper-text="每天到点检查所有条件；日期字段变化后才重新提醒。仅有非日期条件的规则每个对象只提醒一次。"
              @update:model-value="draft.trigger_time = $event"
            />
          </div>
          <div class="space-y-3 rounded-xl border border-hairline bg-card p-4 shadow-1">
            <h4 class="text-sm font-medium">同时满足以下条件</h4>
            <div class="hidden grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1.2fr)_auto] gap-2 px-3 text-xs text-muted-foreground sm:grid">
              <span>字段</span><span>条件</span><span>值</span><span class="w-9" />
            </div>
            <div v-for="(condition, index) in draft.conditions" :key="index" class="grid items-center gap-2 rounded-lg bg-muted/50 p-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1.2fr)_auto]">
              <SelectField :model-value="condition.field" :options="conditionFieldOptions(index)" @update:model-value="changeConditionField(index, $event)" />
              <SelectField :model-value="condition.operator" :options="conditionField(condition)?.operators ?? []" @update:model-value="changeConditionOperator(index, $event)" />
              <MultiSelect v-if="condition.operator === 'in'" :model-value="conditionValues(condition)" :options="conditionOptions(condition)" placeholder="选择状态" @update:model-value="condition.value = $event" />
              <Input v-else-if="condition.operator === 'not_empty'" value="是" disabled aria-label="不为空" />
              <div v-else class="flex items-center gap-2"><Input :model-value="String(condition.value ?? '')" type="number" min="0" max="36500" step="1" aria-label="天数" @update:model-value="updateConditionDays(condition, $event)" /><span class="text-sm">天</span></div>
              <Tooltip>
                <TooltipTrigger as-child>
                  <Button type="button" size="icon" variant="ghost" aria-label="删除条件" @click="removeCondition(index)"><Trash2 class="h-4 w-4" aria-hidden="true" /></Button>
                </TooltipTrigger>
                <TooltipContent>删除该条件</TooltipContent>
              </Tooltip>
            </div>
            <Button type="button" variant="outline" size="sm" :disabled="draft.conditions?.length === fields.length" @click="addCondition"><Plus class="mr-1 h-4 w-4" />并且</Button>
          </div>
        </section>
        <div class="hidden items-center justify-center text-muted-foreground md:flex">→</div>
        <section class="space-y-3">
          <h3 class="text-sm font-semibold">就执行以下操作</h3>
          <div class="space-y-4 rounded-xl border border-hairline bg-card p-4 shadow-1">
            <Button type="button" variant="secondary" class="justify-start">发送飞书消息</Button>
            <MultiSelectField label="对象成员" :model-value="draft.recipients.filter(value => !value.startsWith('user:'))" :options="recipientChoices" placeholder="选择对象成员" @update:model-value="updateObjectRecipients" />
            <MultiSelectField v-model="selectedTeamMembers" label="指定团队成员" :options="teamMemberOptions" placeholder="选择一个或多个团队成员" />
            <InputField id="reminder-rule-title" label="标题" :model-value="draft.message_title ?? ''" placeholder="填写飞书消息标题" @update:model-value="draft.message_title = String($event)" />
            <TextareaField v-model="draft.message_template" label="内容" control-class="min-h-40" />
            <p class="rounded-lg bg-muted p-3 text-sm leading-6">{{ sentence }}</p>
          </div>
        </section>
      </div>
      <DetailSheetFooter :class="{ 'sm:hidden': selectedRule && (selectedRule.version !== 2 || !canEdit) }" class="mobile-detail-sheet-footer shrink-0 flex-row items-center justify-end gap-space-2 border-t border-border px-space-4 py-space-4 sm:px-space-6">
        <Button v-if="!selectedRule || (selectedRule.version === 2 && canEdit)" type="button" :disabled="saving || !canSaveDraft" @click="saveRule">
          <Check class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
          {{ selectedRule ? '保存修改' : '保存并启用' }}
        </Button>
        <Button type="button" variant="outline" :disabled="saving" @click="closeSheet">
          <X class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
          {{ selectedRule && (selectedRule.version !== 2 || !canEdit) ? '关闭' : '取消' }}
        </Button>
      </DetailSheetFooter>
    </DetailSheetContent>
  </DetailSheet>
</template>

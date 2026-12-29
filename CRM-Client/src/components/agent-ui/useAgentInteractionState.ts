import { computed, nextTick, ref, watch, inject, type InjectionKey } from 'vue'

import type { AgentUIBlock, EntityRef, JsonObject, JsonValue } from '@/schemas/agent-contracts'
import { isAgentEntityOpenable } from '@/components/agent/agentEntityNavigation'
import { ENTITY_FORM_ACTIONS } from '@/schemas/agent-contracts/ui-interactions'
import type { InteractionNotice } from './interactionNotice'
import {
  describeInteraction,
  interactionCancelValues,
  isSubmittedEntityFormSummary,
  parseKindHintChannels
} from './legacyInteractionAdapter'

export type InteractionBlock = Extract<AgentUIBlock, { type: 'interaction' }>
export type InteractionField = InteractionBlock['fields'][number]
export type InteractionOption = InteractionBlock['options'][number]

export interface TileOption {
  value: string
  label: string
  /** choice：未选前景色、选中品牌蓝，助手页选项瓦片的统一语气 */
  tone: 'choice'
  description?: string | null | undefined
  group?: string | null | undefined
  disabled?: boolean | undefined
}

export interface AgentInteractionProps {
  block: InteractionBlock
  disabled?: boolean
  locked?: boolean
  grouped?: boolean
  notice?: InteractionNotice | null | undefined
  unknownCommit?: boolean | undefined
  reconciling?: boolean | undefined
}

/**
 * 表单卡上用户手填的值，以及它们当时对照的默认值。聊天里改字段会重签一张新表单卡，
 * 新卡据此合并：聊天改过的字段取新默认值，用户改过而聊天没碰的字段保留手填值。
 */
export interface FormCarry {
  businessAction: string
  defaults: Record<string, JsonValue>
  values: Record<string, JsonValue>
}

/** 宿主按任务提供；换任务、提交或取消表单即作废。 */
export const FORM_CARRY_KEY: InjectionKey<{ current: FormCarry | null }> = Symbol('agent-form-carry')

export interface AgentInteractionEmit {
  (e: 'submit', actionId: string, values: JsonObject): void
  (e: 'open-entity', entityRef: EntityRef): void
  (e: 'reconcile'): void
}

/**
 * 交互卡片的全部状态与派生逻辑。由 AgentUIInteractionBlock 创建并 provide，
 * 各视图子组件（未知结果 / 待办单行 / 历史跟进 / 收敛摘要 / 活动卡片）inject 读取，保证同一张卡只有一份状态。
 */
// eslint-disable-next-line @typescript-eslint/explicit-function-return-type, @typescript-eslint/explicit-module-boundary-types -- AgentInteractionState 由推导得到，手写 120+ 成员只会与实现漂移
export function useAgentInteractionState(props: Readonly<AgentInteractionProps>, emit: AgentInteractionEmit) {
  const subject = computed(() => props.block.subject ?? null)
  const openableSubject = computed<EntityRef | null>(() => (
    subject.value && isAgentEntityOpenable(subject.value) ? subject.value : null
  ))

  const interactionRef = ref<HTMLElement | null>(null)
  const selectedValues = ref<string[]>([])
  const manualDate = ref('')
  const manualCustomer = ref('')
  const fieldValues = ref<Record<string, JsonValue>>({})
  const validationAttempted = ref(false)
  const submitting = ref(false)
  const cancelReasonsOpen = ref(false)
  const cancelReasonsRef = ref<HTMLElement | null>(null)
  const editedFieldErrors = ref<Record<string, boolean>>({})
  /** Folds the user opened or closed, by group title; an untouched fold follows the field form's default. */
  const fieldGroupOpen = ref<Record<string, boolean>>({})
  const formCarry = inject(FORM_CARRY_KEY, null)
  const releaseFormCarry = (): void => {
    if (formCarry !== null) formCarry.current = null
  }

  const availableFieldOptions = (field: InteractionField): InteractionField['options'] => {
    if (field.depends_on_key == null) return field.options
    const parentValue = fieldValues.value[field.depends_on_key]
    return field.options.filter(option => option.depends_on_value == null || (
      Array.isArray(parentValue) ? parentValue.includes(option.depends_on_value) : parentValue === option.depends_on_value
    ))
  }

  const submittedChoiceValue = computed<string | null>(() => {
    if (props.block.state !== 'SUBMITTED' ||
        (props.block.interaction_type !== 'choice' && props.block.interaction_type !== 'confirmation') ||
        props.block.submitted_values === null ||
        props.block.submitted_values === undefined) {
      return null
    }

    const value = props.block.submitted_values['choice']
    return typeof value === 'string' && value.length > 0 ? value : null
  })

  const submittedChoiceOption = computed(() => {
    const value = submittedChoiceValue.value
    return value === null
      ? null
      : props.block.options.find(option => option.value === value) ?? null
  })

  /** A new card identity or re-issued form takes its defaults, except fields the user typed that the re-issue left alone. */
  const resetFieldValues = (): void => {
    const carry = formCarry?.current ?? null
    const carried = carry !== null && props.block.state === 'ACTIVE' && props.block.interaction_type === 'form' &&
      carry.businessAction === props.block.business_action
      ? carry
      : null
    const kept = carried === null ? [] : props.block.fields.filter(field => (
      field.key in carried.values &&
      JSON.stringify(carried.defaults[field.key]) === JSON.stringify(field.default_value) &&
      JSON.stringify(carried.values[field.key]) !== JSON.stringify(carried.defaults[field.key])
    ))
    fieldValues.value = Object.fromEntries(props.block.fields.map(field => [
      field.key,
      kept.includes(field) ? carried?.values[field.key] ?? null : field.default_value
    ]))
    editedFieldErrors.value = Object.fromEntries(kept.map(field => [field.key, true]))
    fieldGroupOpen.value = {}
    validationAttempted.value = false
    manualDate.value = ''
    manualCustomer.value = ''
  }
  const resetSelection = (): void => {
    const failedChoice = props.notice?.kind === 'failed' ? props.notice.choice : null
    const submitted = submittedChoiceValue.value
    selectedValues.value = failedChoice !== null ? [failedChoice] : submitted === null ? [] : [submitted]
    submitting.value = false
  }

  watch(
    () => [props.block.interaction_id, props.block.state, props.block.submit_action_id] as const,
    () => {
      resetFieldValues()
      resetSelection()
      cancelReasonsOpen.value = false
    },
    { immediate: true }
  )
  // A retried submission reuses the same card; only its outcome marker changes.
  watch(
    () => [props.block.interaction_id, props.block.state, props.block.submit_action_id, props.block.form_revision] as const,
    () => {
      journeyEditorOpen.value = false
    }
  )
  watch(() => [submittedChoiceValue.value, props.notice?.kind ?? null] as const, resetSelection)
  // A re-issued form revision carries the submitted (or chat-corrected) values as its new defaults.
  watch(() => props.block.fields, resetFieldValues)

  watch(() => props.locked, (locked, previous) => {
    if (previous !== true || locked === true || props.block.state !== 'ACTIVE') return
    const releaseForm = props.block.interaction_type === 'form' && props.block.allow_cancel
    if (props.block.interaction_type === 'text_input' || releaseForm || isOpenFollowUpDisposition.value || isEntityCustomerChoice.value) submitting.value = false
  })

  const descriptor = computed(() => describeInteraction(props.block))
  const interactionView = computed(() => descriptor.value.view)
  const isActive = computed(() => props.block.state === 'ACTIVE' && props.block.submit_action_id !== null)
  const canCancel = computed(() => (
    isActive.value
    && props.block.allow_cancel === true
    && (props.block.interaction_type === 'form' || (
      props.block.interaction_type === 'text_input' && props.block.business_action === 'provide_follow_up_content'
    ))
  ))
  // A direct-create form can be parked in 「待补充」 and reopened later with its values.
  const isEntityForm = computed(() => (
    props.block.interaction_type === 'form' && ENTITY_FORM_ACTIONS.includes(props.block.business_action ?? '')
  ))
  const canDefer = computed(() => isActive.value && isEntityForm.value)
  const readonly = computed(() => descriptor.value.readOnly)
  const isCollapsedEntityFormDone = computed(() => isSubmittedEntityFormSummary(props.block))
  const isOpenFollowUpDisposition = computed(() => descriptor.value.view === 'disposition')
  const visibleDispositionCount = computed(() => props.block.disposition_visible_count ?? props.block.disposition_items.length)
  const dispositionGroups = computed(() => [
    props.block.disposition_items.slice(0, visibleDispositionCount.value),
    props.block.disposition_items.slice(visibleDispositionCount.value),
  ].filter(items => items.length > 0))
  const dispositionStateLabels = {
    current: '待处理', waiting: '待处理', complete: '已完成', hold: '保持未完成',
    skip: '已跳过', failed: '处理失败', unknown: '结果待核对',
  }
  const cancelReasons = computed(() => props.block.cancel_reasons ?? [])
  const weeklySuppression = computed(() => props.block.secondary_action?.value === 'suppress_week' ? props.block.secondary_action : null)
  const compactCompletionOption = computed(() => props.block.options[0])
  const compactCompletionSucceeded = computed(() => props.block.state === 'SUBMITTED')

  const compactStateLabel = computed(() => {
    if (submitting.value) return '处理中'
    return ({
      ACTIVE: '待完成',
      SUBMITTED: '已完成',
      EXPIRED: '已过期',
      CANCELLED: '已取消',
      READ_ONLY: '已处理'
    })[props.block.state]
  })

  const stateStatus = computed(() => {
    if (props.notice?.kind === 'expired') return 'expired'
    if (props.notice?.kind === 'failed') return 'failed'
    if (submitting.value) return 'processing'
    return ({
      ACTIVE: 'pending',
      SUBMITTED: 'done',
      EXPIRED: 'expired',
      CANCELLED: 'cancelled',
      READ_ONLY: 'history'
    })[props.block.state]
  })

  const compactStatus = computed(() => {
    if (submitting.value) return 'processing'
    return ({
      ACTIVE: 'pending',
      SUBMITTED: 'done',
      EXPIRED: 'expired',
      CANCELLED: 'cancelled',
      READ_ONLY: 'history'
    })[props.block.state]
  })

  const controlsDisabled = computed(() => (
    !isActive.value
    || props.disabled === true
    || props.locked === true
    || submitting.value
    || props.notice?.kind === 'expired'
  ))

  const submittedTextField = computed(() => {
    if (props.block.state !== 'SUBMITTED' || props.block.submitted_values === null || props.block.submitted_values === undefined) {
      return null
    }

    const candidateField = props.block.interaction_type === 'text_input'
      ? props.block.fields[0]
      : props.block.interaction_type === 'form' && props.block.fields.length === 1
        ? props.block.fields[0]
        : undefined
    if (candidateField === undefined || !['text', 'textarea'].includes(candidateField.field_type)) {
      return null
    }

    const submittedKey = props.block.interaction_type === 'text_input' ? 'text' : candidateField.key
    const value = props.block.submitted_values[submittedKey]
    return typeof value === 'string'
      ? { label: candidateField.label, value }
      : null
  })

  const optionSelected = (value: string): boolean => selectedValues.value.includes(value)

  const toggleOption = (value: string): void => {
    if (controlsDisabled.value) return
    if (props.block.selection_mode === 'single') {
      selectedValues.value = [value]
      return
    }
    selectedValues.value = optionSelected(value)
      ? selectedValues.value.filter(item => item !== value)
      : [...selectedValues.value, value]
  }

  const submitsOnOptionClick = computed(() => (
    // Confirmation cards historically submitted on option click even when old
    // persisted payloads omitted submit_on_select. Keep that compatibility while
    // making the explicit flag authoritative for generic single choices.
    props.block.interaction_type === 'confirmation'
    || props.block.submit_on_select === true
  ))

  const submitManualDate = (): void => {
    const actionId = props.block.submit_action_id
    const value = manualDate.value.trim()
    if (controlsDisabled.value || actionId === null || value === '') return
    submitting.value = true
    emit('submit', actionId, { text: value })
  }

  const submitManualCustomer = (): void => {
    const actionId = props.block.submit_action_id
    const value = manualCustomer.value.trim()
    if (controlsDisabled.value || actionId === null || value === '') return
    selectedValues.value = []
    submitting.value = true
    emit('submit', actionId, { text: value })
  }

  const kindEditorOpen = ref(false)
  const journeyEditorOpen = ref(false)
  const activityHistoryHeadingRef = ref<HTMLElement | null>(null)
  const isActivityConfirmation = computed(() => descriptor.value.body === 'activity-confirmation')
  const activityFact = (key: string): InteractionBlock['facts'][number] | undefined => props.block.facts.find(fact => fact.key === key)
  const activityKindFact = computed(() => activityFact('activity_kind'))
  const activityDealJourneyFact = computed(() => activityFact('deal_journey'))
  const activityScoreFact = computed(() => activityFact('score'))
  const activityScoreReason = computed(() => activityFact('score_reason'))
  const activityChangeSummary = computed(() => activityFact('change_summary'))
  const activityComparisonCurrent = computed(() => activityFact('comparison_current'))
  const activityComparisonPrevious = computed(() => activityFact('comparison_previous'))
  const activityContextStatus = computed(() => activityFact('context_status'))
  const activityLegacyContext = computed(() => activityFact('change_signal'))
  const activityTimeFact = computed(() => activityFact('next_follow_time'))
  const activityComparisonDate = computed(() => activityFact('comparison_previous_date'))
  const activityComparisonChange = computed(() => activityFact('comparison_change'))
  const activityEvidenceQuote = computed(() => activityFact('evidence_quote'))
  // CRM-296 Q2: a row the owner's last edit moved leaves its slot and is listed below with its old value.
  // The type row keeps its box, where its options live, and only takes the badge there.
  const activityChangedFacts = computed(() => props.block.facts.filter(fact => fact.previous_value != null && fact.key !== 'activity_kind' && fact.key !== 'deal_journey'))
  const activityChangedKeys = computed(() => new Set(props.block.facts.filter(fact => fact.previous_value != null).map(fact => fact.key)))
  const activityFactUnchanged = (key: string): InteractionBlock['facts'][number] | undefined => {
    const fact = activityFact(key)
    return fact !== undefined && fact.previous_value == null ? fact : undefined
  }
  const activityOpportunity = computed(() => activityFact('opportunity'))
  const activityEvidence = computed(() => activityFact('context_evidence'))
  const activityEvidenceLines = computed(() => (activityEvidence.value?.value ?? '').split('；').map(line => line.trim()).filter(line => line !== ''))
  const activityNotices = computed(() => props.block.facts.filter(fact => fact.key.startsWith('context_notice_')))
  const activityIgnoredNoise = computed(() => activityFact('ignored_noise'))
  const activitySourceFolded = computed(() => {
    const fact = activityKindFact.value
    if (fact === undefined || fact.source === null || fact.source === undefined || fact.source === '') return ''
    if (fact.status_label === '未识别 · 需要确认') return ''
    return fact.source
  })
  const showActivityOrganizingBasis = computed(() => Boolean(
    (activityTimeFact.value?.source ?? '') !== '' || activityIgnoredNoise.value
  ))
  const showActivityHistory = computed(() => Boolean(
    activityChangeSummary.value || activityComparisonCurrent.value || activityComparisonPrevious.value
    || activityContextStatus.value || activityLegacyContext.value || activityEvidenceLines.value.length > 0
    || activityNotices.value.length > 0
  ))
  const showActivityBasis = computed(() => showActivityHistory.value || activityOpportunity.value || showActivityOrganizingBasis.value)
  // 「查看参考与依据」用 ui/collapsible；宿主点「查看对比依据」时展开并把焦点移到历史标题。
  const basisOpen = ref(false)
  const pendingComparisonFocus = ref(false)
  const focusActivityHistoryHeading = (): void => {
    const heading = activityHistoryHeadingRef.value
    if (heading === null) return
    pendingComparisonFocus.value = false
    heading.focus({ preventScroll: true })
    heading.scrollIntoView?.({ block: 'nearest' })
  }
  watch(activityHistoryHeadingRef, (heading) => {
    if (heading !== null && pendingComparisonFocus.value) {
      focusActivityHistoryHeading()
    }
  }, { flush: 'post' })
  watch(basisOpen, (open) => {
    if (!open) pendingComparisonFocus.value = false
  })
  const openActivityComparison = async (): Promise<void> => {
    pendingComparisonFocus.value = true
    basisOpen.value = true
    await nextTick()
    if (pendingComparisonFocus.value) focusActivityHistoryHeading()
  }
  const activityHistory = computed(() => props.block.state === 'READ_ONLY')
  // Dual gate: the quality supplement and the next-action ask read as different steps.
  const gateStageLabel = computed(() => {
    const stage = props.block.gate_stage
    if (stage == null || stateStatus.value !== 'pending') return undefined
    return stage === 'quality' ? '补充沟通事实' : '下一步行动'
  })

  const activityWaitingLabel = computed(() => {
    if (activityHistory.value) return '历史'
    return activityKindFact.value?.status_label === '未识别 · 需要确认' ? '等待选择类型' : '等你确认'
  })
  // Follow-ups and meeting minutes differ in what gets written; the title names which one this card saves.
  const activityIsMeeting = computed(() => ['线上会议', '线下会议'].includes(activityKindFact.value?.value ?? ''))
  const activityTitle = computed(() => {
    if (activityHistory.value) return activityIsMeeting.value ? '会议纪要' : '客户跟进'
    return activityIsMeeting.value ? '确认后写入会议纪要' : '确认后写入客户跟进'
  })
  const activityQuality = computed(() => {
    const score = /^(\d+)\s*\/\s*100$/.exec(activityScoreFact.value?.value ?? '')
    return score === null ? '' : `质量 ${score[1] ?? ''} · ${Number(score[1]) >= 60 ? '通过' : '未通过'}`
  })
  const activityActionOptions = computed(() => {
    const cancel = props.block.options.find(option => option.value === 'cancel')
    const confirm = props.block.options.find(option => option.value === 'confirm')
    return [cancel, confirm].filter((option): option is InteractionOption => option !== undefined)
  })
  const activityDisabledHint = computed(() => (
    props.block.options.find((option) => option.disabled === true && option.description !== undefined && option.description !== null && option.description !== '')?.description ?? ''
  ))

  const kindHintChannels = computed(() => parseKindHintChannels(props.block.hint))

  const choiceOptions = computed(() => (
    isActivityConfirmation.value ? activityActionOptions.value : props.block.options
  ))
  const isEntityCustomerChoice = computed(() => descriptor.value.body === 'entity-customer-choice')
  const newCustomerOption = computed<InteractionOption | null>(() => (
    props.block.options.find(option => option.value === 'new_customer') ?? null
  ))
  const showsChoiceOptions = computed(() => (
    isActive.value
    && (props.block.interaction_type === 'choice' || props.block.interaction_type === 'confirmation')
    && props.notice?.kind !== 'expired'
  ))
  const isGenericConfirmation = computed(() => (
    isActivityConfirmation.value === false
    && props.block.interaction_type === 'confirmation'
    && showsChoiceOptions.value
  ))
  const confirmationOptions = computed(() => ({
    cancel: props.block.options.find(option => option.value === 'cancel'),
    confirm: props.block.options.find(option => option.value === 'confirm')
  }))
  const confirmationDisabledHint = computed(() => (
    props.block.options.find((option) => option.disabled === true && option.description !== undefined && option.description !== null && option.description !== '')?.description ?? ''
  ))
  // 所有不再待处理的交互（含 confirm_activity_write）统一原地收敛为单行只读摘要条。
  // 确认卡里选了「取消」也算已处理，但不该配成功色的对勾。
  const isDeclinedConfirmation = computed(() => (
    props.block.interaction_type === 'confirmation' && ['cancel', 'reject'].includes(submittedChoiceValue.value ?? '')
  ))
  const collapsedCustomerName = computed<string | null>(() => {
    const name = subject.value?.display_name ?? activityFact('customer')?.value ?? null
    return name !== null && name.trim() !== '' ? name.trim() : null
  })
  // 收起后的活动卡：写成「客户跟进·客户」或「会议纪要·客户」，和确认时的标题同一套说法。
  const collapsedTitle = computed(() => {
    if (!isActivityConfirmation.value) return props.block.prompt
    const customer = collapsedCustomerName.value
    const noun = activityIsMeeting.value ? '会议纪要' : '客户跟进'
    return customer === null ? noun : `${noun}·${customer}`
  })
  const collapsedActionLabel = computed<string | null>(() => {
    if (isActivityConfirmation.value && submittedChoiceValue.value === 'confirm') return '已确认'
    // A card from history has no submitted value; the server marks it cancelled when its task was cancelled.
    // A card read back from history carries the answer the server stamped on it (「取消」 is sent as reject).
    if (isActivityConfirmation.value && ['cancel', 'reject'].includes(submittedChoiceValue.value ?? '')) {
      return '已取消'
    }
    if ((submittedChoiceOption.value?.label ?? '') !== '') return submittedChoiceOption.value?.label ?? null
    if (submittedChoiceValue.value === 'confirm') return '确认写入'
    if (submittedChoiceValue.value === 'cancel') return '取消'
    return submittedChoiceValue.value
  })
  const collapsedSummary = computed(() => {
    if (submittedTextField.value !== null) {
      return `${submittedTextField.value.label}：${submittedTextField.value.value}`
    }
    if (isEntityForm.value) {
      return collapsedTitle.value.trim()
    }
    const parts: string[] = []
    const title = collapsedTitle.value.trim()
    if (title !== '') parts.push(title)
    if (collapsedActionLabel.value !== null && collapsedActionLabel.value !== '') {
      const settled = isActivityConfirmation.value && ['已确认', '已取消'].includes(collapsedActionLabel.value)
      parts.push(settled ? collapsedActionLabel.value : `已选「${collapsedActionLabel.value}」`)
    }
    if (collapsedCustomerName.value !== null && !title.includes(collapsedCustomerName.value)) {
      parts.push(collapsedCustomerName.value)
    }
    // 过期的口径选择卡只读折叠后说清楚下一步；候选不再算已确认。
    if (props.block.state === 'EXPIRED' && props.block.business_action === 'bi_clarify') {
      parts.push('请重新说明口径')
    }
    return parts.join(' · ')
  })
  const collapsedIconSuccess = computed(() => (
    (props.block.state === 'SUBMITTED' && !isDeclinedConfirmation.value)
    || (isEntityForm.value && isCollapsedEntityFormDone.value)
  ))
  // 提交中：被点的那一块在瓦片里写明「处理中…」；瓦片是等宽网格，文字变长不改宽。
  const tileOption = (option: InteractionOption): TileOption => ({
    value: option.value,
    tone: 'choice',
    label: submitting.value && optionSelected(option.value) ? `${option.label}处理中…` : option.label,
    description: option.description,
    group: option.group,
    disabled: option.disabled
  })
  const choiceTileOptions = computed<TileOption[]>(() => choiceOptions.value.map(tileOption))
  const entityCustomerTileOptions = computed<TileOption[]>(() => (
    choiceOptions.value.filter(option => option.value !== 'new_customer').map(tileOption)
  ))
  // 活动类型的候选也走同一种瓦片语气。
  const kindTileOptions = (options: InteractionOption[] | undefined): TileOption[] => (options ?? []).map((option) => tileOption(option))
  const kindTileValue = (fact: InteractionBlock['facts'][number]): string => (
    (fact.options ?? []).find(option => option.value === fact.value || option.label === fact.value)?.value ?? ''
  )
  const journeyTileOptions = computed<TileOption[]>(() => (
    (activityDealJourneyFact.value?.options ?? []).map((option) => tileOption(option))
  ))
  const journeyTileValue = computed<string>(() => {
    const fact = activityDealJourneyFact.value
    if (fact === undefined) return ''
    return (fact.options ?? []).find(option => option.value === fact.value || option.label === fact.value)?.value ?? ''
  })
  const journeyOptionsVisible = computed<boolean>(() => {
    const fact = activityDealJourneyFact.value
    if (fact === undefined || (fact.options?.length ?? 0) === 0 || !isActive.value) return false
    return journeyEditorOpen.value
  })

  const retryNoticeChoice = (): void => {
    const notice = props.notice
    const actionId = props.block.submit_action_id
    if (notice === null || notice === undefined || notice.kind !== 'failed' || actionId === null) return
    if (props.disabled === true || props.locked === true || submitting.value) return
    selectedValues.value = [notice.choice]
    submitting.value = true
    emit('submit', actionId, { choice: notice.choice })
  }

  const kindOptionsVisible = (fact: InteractionBlock['facts'][number]): boolean => {
    if ((fact.options?.length ?? 0) === 0 || !isActive.value) return false
    if (fact.status_label === '未识别 · 需要确认') return true
    return kindEditorOpen.value
  }

  const reviseActivityKind = (value: string): void => {
    const actionId = props.block.submit_action_id
    if (controlsDisabled.value || actionId === null) return
    submitting.value = true
    emit('submit', actionId, { revise_activity_kind: value })
  }

  const reviseDealJourney = (value: string): void => {
    const actionId = props.block.submit_action_id
    if (controlsDisabled.value || actionId === null) return
    submitting.value = true
    emit('submit', actionId, { revise_deal_journey: value })
  }

  const submitConfirmationCancel = (reason?: string): void => {
    const actionId = props.block.submit_action_id
    const cancelOption = props.block.options.find(option => option.value === 'cancel')
    if (controlsDisabled.value || actionId === null || !cancelOption || cancelOption.disabled) return
    if (reason !== undefined && !cancelReasons.value.some(option => option.value === reason && !option.disabled)) return
    selectedValues.value = ['cancel']
    submitting.value = true
    emit('submit', actionId, reason === undefined ? { choice: 'cancel' } : { choice: 'cancel', reason })
  }

  const handleOptionClick = async (value: string): Promise<void> => {
    const actionId = props.block.submit_action_id
    if (controlsDisabled.value || actionId === null) return
    if (value === 'cancel' && props.block.interaction_type === 'confirmation' && cancelReasons.value.length > 0) {
      cancelReasonsOpen.value = !cancelReasonsOpen.value
      if (cancelReasonsOpen.value) {
        await nextTick()
        cancelReasonsRef.value?.querySelector<HTMLElement>('button:not(:disabled)')?.focus()
      }
      return
    }
    if (!submitsOnOptionClick.value) {
      toggleOption(value)
      return
    }
    selectedValues.value = [value]
    submitting.value = true
    emit('submit', actionId, { choice: value })
  }

  const submitDisposition = (suppressWeek: boolean): void => {
    const actionId = props.block.submit_action_id
    if (controlsDisabled.value || actionId === null || (suppressWeek && (!weeklySuppression.value || weeklySuppression.value.disabled))) return
    const choices = props.block.options.filter(option => !option.disabled && optionSelected(option.value)).map(option => option.value)
    submitting.value = true
    emit('submit', actionId, { choices, suppress_week: suppressWeek })
  }

  const completeCompactTask = (): void => {
    const option = compactCompletionOption.value
    if (option === undefined) return
    handleOptionClick(option.value)
  }

  const updateFieldValue = (field: InteractionField, value: JsonValue): void => {
    const previous = fieldValues.value[field.key]
    if (controlsDisabled.value || previous === value || (
      Array.isArray(previous) && Array.isArray(value) && previous.length === value.length &&
      previous.every((item, index) => item === value[index])
    )) return
    fieldValues.value[field.key] = value
    editedFieldErrors.value[field.key] = true

    // Clearing a selector also clears every selector depending on it.
    const changed = new Set([field.key])
    for (const key of changed) {
      for (const dependent of props.block.fields) {
        if (dependent.depends_on_key !== key || changed.has(dependent.key)) continue
        fieldValues.value[dependent.key] = dependent.field_type === 'multi_select' ? [] : null
        editedFieldErrors.value[dependent.key] = true
        changed.add(dependent.key)
      }
    }
    const businessAction = props.block.business_action
    if (formCarry !== null && props.block.interaction_type === 'form' && businessAction != null) {
      formCarry.current = {
        businessAction,
        defaults: Object.fromEntries(props.block.fields.map(item => [item.key, item.default_value])),
        values: { ...fieldValues.value }
      }
    }
  }

  const updateTextValue = (field: InteractionField, value: string | number | undefined): void => {
    updateFieldValue(field, value === undefined ? '' : String(value))
  }

  const updateNumberValue = (field: InteractionField, value: string | number | undefined): void => {
    updateFieldValue(field, value === undefined || value === '' ? null : Number(value))
  }

  const updateBooleanValue = (field: InteractionField, value: boolean): void => {
    updateFieldValue(field, value)
  }

  const updateSelectValue = (field: InteractionField, value: unknown): void => {
    updateFieldValue(field, typeof value === 'string' && value !== '' ? value : null)
  }

  const updateMultiSelectValue = (field: InteractionField, value: unknown): void => {
    updateFieldValue(field, Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : [])
  }

  const textValue = (field: InteractionField): string => {
    const value = fieldValues.value[field.key]
    return typeof value === 'string' ? value : ''
  }

  const numberValue = (field: InteractionField): number | undefined => {
    const value = fieldValues.value[field.key]
    return typeof value === 'number' && Number.isFinite(value) ? value : undefined
  }

  const booleanValue = (field: InteractionField): boolean => fieldValues.value[field.key] === true

  const selectedFieldValues = (field: InteractionField): string[] => {
    const value = fieldValues.value[field.key]
    return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []
  }

  // 桌面端多字段表单排两列；长文本、多行与多选独占一行，DOM 顺序即视觉顺序。
  const SHORT_TEXT_MAX_LENGTH = 100
  const isWideField = (field: InteractionField): boolean => {
    if (field.read_only || field.field_type === 'textarea' || field.field_type === 'multi_select' || field.field_type === 'boolean') return true
    if (field.field_type !== 'text') return false
    return field.max_length == null || field.max_length > SHORT_TEXT_MAX_LENGTH
  }
  const formColumns = computed(() => props.block.interaction_type === 'form' && props.block.fields.length > 1)

  const fieldError = (field: InteractionField): string | null => {
    if (field.read_only) return null
    const value = fieldValues.value[field.key]
    const blankText = typeof value === 'string' && value.trim().length === 0
    const empty = value === null || value === undefined || blankText || (Array.isArray(value) && value.length === 0)
    const textInputRequiresContent = props.block.interaction_type === 'text_input'
      && props.block.fields[0]?.key === field.key
      && props.block.allow_blank !== true

    if ((field.required || textInputRequiresContent) && empty) {
      return field.field_type === 'select' || field.field_type === 'multi_select'
        ? `请选择${field.label}`
        : `请填写${field.label}`
    }
    if (field.required && field.field_type === 'boolean' && value !== true) {
      return `请确认${field.label}`
    }
    if (field.depends_on_key != null && !empty) {
      const choices = Array.isArray(value) ? value : [value]
      if (choices.some(choice => !availableFieldOptions(field).some(option => option.value === choice && !option.disabled))) {
        return `请选择有效的${field.label}`
      }
    }
    if ((field.field_type === 'text' || field.field_type === 'textarea') && typeof value === 'string' && !empty) {
      if (field.min_length !== undefined && field.min_length !== null && value.length < field.min_length) {
        return `${field.label}至少需要 ${field.min_length} 个字符`
      }
      if (field.max_length !== undefined && field.max_length !== null && value.length > field.max_length) {
        return `${field.label}不能超过 ${field.max_length} 个字符`
      }
    }
    if (field.field_type === 'number' && value !== null && value !== undefined) {
      if (typeof value !== 'number' || !Number.isFinite(value)) return `请填写有效的${field.label}`
      if (field.minimum !== undefined && field.minimum !== null && value < field.minimum) {
        return `${field.label}不能小于 ${field.minimum}`
      }
      if (field.maximum !== undefined && field.maximum !== null && value > field.maximum) {
        return `${field.label}不能大于 ${field.maximum}`
      }
    }
    return null
  }

  const visibleFieldError = (field: InteractionField): string | null => (
    (isActive.value && editedFieldErrors.value[field.key] !== true ? field.error_message : null)
    ?? (validationAttempted.value ? fieldError(field) : null)
  )

  const selectionError = computed(() => {
    if (!validationAttempted.value) return null
    const minimum = props.block.min_selections ?? 1
    const maximum = props.block.max_selections ?? 1
    const count = selectedValues.value.length
    if (count < minimum) return `请至少选择 ${minimum} 项`
    if (count > maximum) return `最多只能选择 ${maximum} 项`
    return null
  })

  const focusFirstError = async (): Promise<void> => {
    await nextTick()
    const root = interactionRef.value
    root?.querySelector<HTMLElement>('[data-agent-ui-error-focus="true"]')?.focus()
    // 选项瓦片是分段选择控件，校验失败时把焦点移到第一个选项按钮。
    root?.querySelector<HTMLElement>('[data-agent-ui-choice] [role="radio"], [data-agent-ui-choice] [role="checkbox"]')?.focus()
  }

  const cancel = (): void => {
    const actionId = props.block.submit_action_id
    if (!canCancel.value || controlsDisabled.value || actionId === null) return
    submitting.value = true
    releaseFormCarry()
    emit('submit', actionId, interactionCancelValues(props.block))
  }

  const defer = (): void => {
    const actionId = props.block.submit_action_id
    if (!canDefer.value || controlsDisabled.value || actionId === null) return
    submitting.value = true
    releaseFormCarry()
    emit('submit', actionId, { choice: 'defer' })
  }

  const submit = async (): Promise<void> => {
    const actionId = props.block.submit_action_id
    if (controlsDisabled.value || actionId === null) return

    validationAttempted.value = true
    if (props.block.interaction_type === 'choice' || props.block.interaction_type === 'confirmation') {
      if (selectionError.value !== null) {
        await focusFirstError()
        return
      }
      const values: JsonObject = props.block.selection_mode === 'multiple'
        ? { choices: selectedValues.value }
        : { choice: selectedValues.value[0] ?? '' }
      submitting.value = true
      emit('submit', actionId, values)
      return
    }

    const invalidFields = props.block.fields.filter(field => fieldError(field) !== null)
    if (invalidFields.length > 0) {
      // A folded field can't take focus; open every fold that holds an error first.
      for (const field of invalidFields) {
        if (field.group != null) fieldGroupOpen.value[field.group] = true
      }
      await focusFirstError()
      return
    }
    if (props.block.interaction_type === 'text_input') {
      const field = props.block.fields[0]
      submitting.value = true
      emit('submit', actionId, { text: field === undefined ? '' : textValue(field) })
      return
    }
    submitting.value = true
    const editableValues: JsonObject = Object.fromEntries(
      props.block.fields
        .filter(field => !field.read_only)
        .map(field => [field.key, fieldValues.value[field.key] ?? null] as const)
    )
    releaseFormCarry()
    emit('submit', actionId, editableValues)
  }

  return {
    emit,
    block: computed(() => props.block),
    disabled: computed(() => props.disabled),
    locked: computed(() => props.locked),
    grouped: computed(() => props.grouped),
    notice: computed(() => props.notice),
    unknownCommit: computed(() => props.unknownCommit),
    reconciling: computed(() => props.reconciling),
    subject,
    openableSubject,
    interactionRef,
    selectedValues,
    manualDate,
    manualCustomer,
    fieldValues,
    validationAttempted,
    submitting,
    cancelReasonsOpen,
    cancelReasonsRef,
    editedFieldErrors,
    fieldGroupOpen,
    availableFieldOptions,
    submittedChoiceValue,
    submittedChoiceOption,
    resetFieldValues,
    resetSelection,
    interactionView,
    isActive,
    canCancel,
    isEntityForm,
    canDefer,
    readonly,
    isCollapsedEntityFormDone,
    isOpenFollowUpDisposition,
    visibleDispositionCount,
    dispositionGroups,
    dispositionStateLabels,
    cancelReasons,
    weeklySuppression,
    compactCompletionOption,
    compactCompletionSucceeded,
    compactStateLabel,
    stateStatus,
    gateStageLabel,
    compactStatus,
    controlsDisabled,
    submittedTextField,
    optionSelected,
    toggleOption,
    submitsOnOptionClick,
    submitManualDate,
    submitManualCustomer,
    kindEditorOpen,
    journeyEditorOpen,
    activityHistoryHeadingRef,
    isActivityConfirmation,
    activityFact,
    activityKindFact,
    activityDealJourneyFact,
    activityScoreFact,
    activityScoreReason,
    activityChangeSummary,
    activityChangedFacts,
    activityChangedKeys,
    activityComparisonChange,
    activityComparisonCurrent,
    activityComparisonDate,
    activityEvidenceQuote,
    activityFactUnchanged,
    activityIsMeeting,
    activityQuality,
    activityTitle,
    activityComparisonPrevious,
    activityContextStatus,
    activityLegacyContext,
    activityTimeFact,
    activityOpportunity,
    activityEvidence,
    activityEvidenceLines,
    activityNotices,
    activityIgnoredNoise,
    activitySourceFolded,
    showActivityOrganizingBasis,
    showActivityHistory,
    showActivityBasis,
    basisOpen,
    pendingComparisonFocus,
    focusActivityHistoryHeading,
    openActivityComparison,
    activityHistory,
    activityWaitingLabel,
    activityActionOptions,
    activityDisabledHint,
    kindHintChannels,
    choiceOptions,
    isEntityCustomerChoice,
    newCustomerOption,
    showsChoiceOptions,
    isGenericConfirmation,
    confirmationOptions,
    confirmationDisabledHint,
    isDeclinedConfirmation,
    collapsedTitle,
    collapsedActionLabel,
    collapsedCustomerName,
    collapsedSummary,
    collapsedIconSuccess,
    tileOption,
    choiceTileOptions,
    entityCustomerTileOptions,
    kindTileOptions,
    kindTileValue,
    journeyTileOptions,
    journeyTileValue,
    journeyOptionsVisible,
    retryNoticeChoice,
    kindOptionsVisible,
    reviseActivityKind,
    reviseDealJourney,
    submitConfirmationCancel,
    handleOptionClick,
    submitDisposition,
    completeCompactTask,
    updateFieldValue,
    updateTextValue,
    updateNumberValue,
    updateBooleanValue,
    updateSelectValue,
    updateMultiSelectValue,
    textValue,
    numberValue,
    booleanValue,
    selectedFieldValues,
    SHORT_TEXT_MAX_LENGTH,
    isWideField,
    formColumns,
    fieldError,
    visibleFieldError,
    selectionError,
    focusFirstError,
    cancel,
    defer,
    submit
  }
}

export type AgentInteractionState = ReturnType<typeof useAgentInteractionState>

export const AGENT_INTERACTION_KEY: InjectionKey<AgentInteractionState> = Symbol('agent-interaction')

export function useInjectedAgentInteraction(): AgentInteractionState {
  const state = inject(AGENT_INTERACTION_KEY, null)
  if (state === null) {
    throw new Error('Agent UI interaction views must render inside AgentUIInteractionBlock')
  }
  return state
}

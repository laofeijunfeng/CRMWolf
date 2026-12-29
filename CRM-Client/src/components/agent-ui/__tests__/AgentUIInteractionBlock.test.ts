import { mount, type VueWrapper } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import { Select, SelectContent, SelectItem } from '@/components/ui/select'
import { AgentUIBlockSchema, InteractionBlockSchema, type AgentUIBlock } from '@/schemas/agent-contracts'

import AgentUIInteractionBlock from '../AgentUIInteractionBlock.vue'
import AgentUINoticeBlock from '../AgentUINoticeBlock.vue'
import { FORM_CARRY_KEY, type FormCarry } from '../useAgentInteractionState'

describe('AgentUIInteractionBlock', () => {
  it('renders the server-defined submit button label', () => {
    const block = InteractionBlockSchema.parse({
      id: 'b_interaction_form',
      type: 'interaction',
      interaction_id: 'int_form',
      interaction_type: 'form',
      state: 'ACTIVE',
      prompt: '请补充信息。',
      fields: [
        {
          key: 'note',
          label: '说明',
          field_type: 'textarea',
          required: true,
          default_value: '',
          min_length: 1,
          max_length: 100,
          options: []
        }
      ],
      options: [],
      submit_label: '确认创建',
      submit_action_id: 'act_submit_form'
    })

    const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

    expect(wrapper.get('button').text()).toBe('确认创建')
  })
})

it('submits the protocol choice value rather than the display label', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_interaction_choice',
    type: 'interaction',
    interaction_id: 'int_choice',
    interaction_type: 'choice',
    selection_mode: 'single',
    min_selections: 1,
    max_selections: 1,
    submit_on_select: true,
    state: 'ACTIVE',
    prompt: '是否创建商机？',
    fields: [],
    options: [
      { value: 'confirm', label: '是', description: null, disabled: false },
      { value: 'cancel', label: '否', description: null, disabled: false },
    ],
    submit_label: '提交',
    submit_action_id: 'act_opportunity_choice',
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  await wrapper.get('button').trigger('click')

  expect(wrapper.emitted('submit')).toEqual([
    ['act_opportunity_choice', { choice: 'confirm' }],
  ])
  expect(wrapper.find('form').exists()).toBe(false)
})

it('renders submitted text input as immutable text instead of an empty editor', () => {
  const submittedText = '已与河南双汇技术经理沟通 POC 部署，等待确认具体时间。'
  const block = InteractionBlockSchema.parse({
    id: 'b_follow_up_detail',
    type: 'interaction',
    interaction_id: 'int_follow_up_detail',
    interaction_type: 'text_input',
    state: 'SUBMITTED',
    prompt: '请补充跟进信息',
    allow_blank: false,
    fields: [
      {
        key: 'text',
        label: '补充跟进信息',
        field_type: 'textarea',
        required: true,
        default_value: '',
        min_length: 1,
        max_length: 10000,
        options: [],
      },
    ],
    options: [],
    submit_label: '提交',
    submit_action_id: null,
    submitted_values: { text: submittedText },
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

  expect(wrapper.text()).toContain(`补充跟进信息：${submittedText}`)
  expect(wrapper.text()).toContain('已处理')
  expect(wrapper.find('textarea').exists()).toBe(false)
  expect(wrapper.find('button').exists()).toBe(false)
})

it('submits the clicked confirmation choice even when the payload omits submit_on_select', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_opportunity_confirmation',
    type: 'interaction',
    interaction_id: 'int_opportunity_confirmation',
    interaction_type: 'confirmation',
    selection_mode: 'single',
    state: 'ACTIVE',
    prompt: '是否推进商机？',
    fields: [],
    options: [
      { value: 'confirm', label: '是', description: null, disabled: false },
      { value: 'cancel', label: '否', description: null, disabled: false },
    ],
    submit_label: '提交',
    submit_action_id: 'act_opportunity_confirmation',
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  const buttons = wrapper.findAll('button')

  // 取消在左、确认在右；没有默认选中，点哪个就提交哪个协议值。
  expect(buttons.map(button => button.text())).toEqual(['否', '是'])
  await buttons[0]?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([
    ['act_opportunity_confirmation', { choice: 'cancel' }],
  ])
})

it('submits a confirmation immediately when the signed contract opts in', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_opportunity_confirmation_submit',
    type: 'interaction',
    interaction_id: 'int_opportunity_confirmation_submit',
    interaction_type: 'confirmation',
    selection_mode: 'single',
    submit_on_select: true,
    state: 'ACTIVE',
    prompt: '是否推进商机？',
    fields: [],
    options: [
      { value: 'confirm', label: '是', description: null, disabled: false },
      { value: 'cancel', label: '否', description: null, disabled: false },
    ],
    submit_label: '提交',
    submit_action_id: 'act_opportunity_confirmation_submit',
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  await wrapper.findAll('button').find(button => button.text() === '否')?.trigger('click')

  expect(wrapper.emitted('submit')).toEqual([
    ['act_opportunity_confirmation_submit', { choice: 'cancel' }],
  ])
})

it('renders a submitted choice as immutable text and keeps the final choice visible', () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_opportunity_confirmation_submitted',
    type: 'interaction',
    interaction_id: 'int_opportunity_confirmation_submitted',
    interaction_type: 'confirmation',
    selection_mode: 'single',
    state: 'SUBMITTED',
    prompt: '是否推进商机？',
    fields: [],
    options: [
      { value: 'confirm', label: '是', description: null, disabled: false },
      { value: 'cancel', label: '否', description: null, disabled: false },
    ],
    submit_label: '提交',
    submit_action_id: null,
    submitted_values: { choice: 'cancel' },
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

  expect(wrapper.get('[data-agent-ui-submitted-choice]').text()).toContain('已选「否」')
  expect(wrapper.text()).toContain('已处理')
  expect(wrapper.findAll('button')).toHaveLength(0)
})

it('renders confirmation facts above confirm and cancel', () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_lead_confirmation_facts',
    type: 'interaction',
    interaction_id: 'int_lead_confirmation_facts',
    interaction_type: 'confirmation',
    selection_mode: 'single',
    submit_on_select: true,
    state: 'ACTIVE',
    prompt: '确认要创建线索“协鑫数智科技”并记录首次跟进吗?',
    fields: [],
    facts: [
      { key: 'lead_name', label: '线索名称', value: '协鑫数智科技' },
      { key: 'follow_up_method', label: '跟进方式', value: '其他' },
    ],
    options: [
      { value: 'confirm', label: '确认创建', description: null, disabled: false },
      { value: 'cancel', label: '取消', description: null, disabled: false },
    ],
    submit_label: '确认',
    submit_action_id: 'act_lead_confirmation_facts',
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  const facts = wrapper.get('[data-agent-ui-confirmation-facts]')
  expect(facts.text()).toContain('线索名称')
  expect(facts.text()).toContain('协鑫数智科技')
  expect(facts.text()).toContain('跟进方式')
  expect(facts.text()).toContain('其他')
  expect(wrapper.findAll('button')).toHaveLength(2)
})

const followUpContentBlock = {
  id: 'b_follow_up_content',
  type: 'interaction' as const,
  interaction_id: 'int_follow_up_content',
  interaction_type: 'text_input' as const,
  business_action: 'provide_follow_up_content',
  allow_cancel: true,
  state: 'ACTIVE' as const,
  prompt: '请补充本次客户跟进的具体内容。',
  allow_blank: false,
  fields: [{
    key: 'text',
    label: '补充跟进内容',
    field_type: 'textarea' as const,
    required: true,
    default_value: '',
    min_length: 1,
    max_length: 10000,
    options: [],
  }],
  options: [],
  submit_label: '继续',
  submit_action_id: 'act_follow_up_content',
}

it('cancels a signed follow-up prompt with required text empty and locks both actions', async () => {
  const block = InteractionBlockSchema.parse(followUpContentBlock)
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  const buttons = wrapper.findAll('button')

  expect(buttons.map(button => button.text())).toEqual(['取消', '继续'])
  await buttons[0]?.trigger('click')

  expect(wrapper.emitted('submit')).toEqual([['act_follow_up_content', { cancel: true }]])
  expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  expect(wrapper.findAll('button').every(button => button.attributes('disabled') !== undefined)).toBe(true)
  await wrapper.findAll('button')[0]?.trigger('click')
  await wrapper.findAll('button')[1]?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([['act_follow_up_content', { cancel: true }]])
})

it('does not offer follow-up cancellation without the signed permission', () => {
  const block = InteractionBlockSchema.parse({ ...followUpContentBlock, allow_cancel: false })
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  expect(wrapper.findAll('button').map(button => button.text())).toEqual(['继续'])
})

it('permits cancellation of a signed follow-up form without validating required fields', async () => {
  const block = InteractionBlockSchema.parse({
    ...followUpContentBlock,
    interaction_type: 'form',
    allow_blank: undefined,
  })
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

  expect(wrapper.findAll('button').map(button => button.text())).toEqual(['取消', '继续'])
  await wrapper.findAll('button')[0]?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([['act_follow_up_content', { cancel: true }]])
  expect(wrapper.find('[role="alert"]').exists()).toBe(false)
})

it('still validates required follow-up text for normal submission', async () => {
  const block = InteractionBlockSchema.parse(followUpContentBlock)
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

  await wrapper.findAll('button')[1]?.trigger('click')
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(wrapper.get('[role="alert"]').text()).toContain('请填写补充跟进内容')
  await wrapper.get('textarea').setValue('与客户确定下周会议时间')
  await wrapper.findAll('button')[1]?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([['act_follow_up_content', { text: '与客户确定下周会议时间' }]])
})

it('rejects cancellation permission for an unrelated form or text input', () => {
  for (const interactionType of ['form', 'text_input']) {
    const result = InteractionBlockSchema.safeParse({
      ...followUpContentBlock,
      interaction_type: interactionType,
      business_action: 'provide_lead_fields',
      allow_blank: interactionType === 'form' ? undefined : false,
    })
    expect(result.success ? [] : result.error.issues.map(issue => issue.path)).toContainEqual(['allow_cancel'])
  }
})

it('keeps the follow-up prompt retryable after a failed cancellation and consumes it after success', async () => {
  const block = InteractionBlockSchema.parse(followUpContentBlock)
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  await wrapper.get('textarea').setValue('尚待确认的跟进记录')

  await wrapper.findAll('button')[0]?.trigger('click')
  await wrapper.setProps({ locked: true })
  await wrapper.setProps({ locked: false })
  expect(wrapper.findAll('button').every(button => button.attributes('disabled') === undefined)).toBe(true)
  expect((wrapper.get('textarea').element as HTMLTextAreaElement).value).toBe('尚待确认的跟进记录')

  await wrapper.findAll('button')[0]?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([
    ['act_follow_up_content', { cancel: true }],
    ['act_follow_up_content', { cancel: true }],
  ])

  await wrapper.setProps({ block: InteractionBlockSchema.parse({
    ...followUpContentBlock,
    state: 'CANCELLED',
    submit_action_id: null,
  }) })
  expect(wrapper.text()).toContain('已取消')
  expect(wrapper.find('textarea').exists()).toBe(false)
  expect(wrapper.findAll('button')).toHaveLength(0)
})

it('does not reopen a submitted confirmation when its parent releases a transient lock', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'confirmation_retry', type: 'interaction', interaction_id: 'int_confirmation_retry',
    interaction_type: 'confirmation', state: 'ACTIVE', prompt: '确认创建？', fields: [],
    options: [{ value: 'confirm', label: '确认', disabled: false }, { value: 'cancel', label: '取消', disabled: false }],
    selection_mode: 'single', submit_action_id: 'act_confirmation_retry',
  })
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  const confirmButton = wrapper.findAll('button').find(button => button.text() === '确认')

  await confirmButton?.trigger('click')
  await wrapper.setProps({ locked: true })
  await wrapper.setProps({ locked: false })
  expect(wrapper.findAll('button').every(button => button.attributes('disabled') !== undefined)).toBe(true)
  await confirmButton?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([['act_confirmation_retry', { choice: 'confirm' }]])
})

const dispositionBlock = {
    id: 'b_open_follow_up',
    type: 'interaction',
    interaction_id: 'int_open_follow_up',
    interaction_type: 'choice',
    business_action: 'settle_follow_up_disposition',
    presentation: 'OPEN_FOLLOW_UP_DISPOSITION',
    selection_mode: 'multiple',
    min_selections: 0,
    max_selections: 12,
    state: 'ACTIVE',
    prompt: '历史跟进任务',
    secondary_action: { value: 'suppress_week', label: '本周不再提示' },
    options: Array.from({ length: 12 }, (_, index) => ({
      value: `task_${index + 1}`,
      label: '标记完成',
      disabled: index === 1,
    })),
    disposition_visible_count: 10,
    disposition_items: Array.from({ length: 12 }, (_, index) => ({
      item_id: `task_${index + 1}`,
      title: `跟进任务 ${index + 1}`,
      related: index === 0 || index === 2,
      evidence_quote: index === 0 ? '已和林女士核对采购安排' : index === 2 ? '林女士确认下周到场演示' : null,
      state: 'waiting',
    })),
    submit_label: '提交',
    submit_action_id: 'act_follow_up_1',
}

it('discloses the remaining disposition rows and submits selected IDs in server order with weekly suppression', async () => {
  const block = InteractionBlockSchema.parse(dispositionBlock)
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  const collapsed = wrapper.get('details')
  expect(collapsed.attributes('open')).toBeUndefined()
  expect(wrapper.findAll('[role="checkbox"]')).toHaveLength(12)
  expect(collapsed.findAll('[role="checkbox"]')).toHaveLength(2)
  const checkboxes = wrapper.findAll<HTMLButtonElement>('[role="checkbox"]')
  expect(checkboxes[1]?.element.disabled).toBe(true)
  expect(wrapper.get('details').text()).toContain('跟进任务 12')
  const toggles = wrapper.findAll('[data-agent-ui-related-toggle]')
  expect(toggles).toHaveLength(2)
  expect(wrapper.find('[data-agent-ui-related-line]').exists()).toBe(false)
  await toggles[0]?.trigger('click')
  await toggles[1]?.trigger('click')
  expect(toggles.map(toggle => toggle.attributes('aria-expanded'))).toEqual(['true', 'true'])
  expect(wrapper.findAll('[data-agent-ui-related-line]').map(line => line.text())).toEqual([
    '本次跟进：“已和林女士核对采购安排”',
    '本次跟进：“林女士确认下周到场演示”',
  ])
  await checkboxes[11]?.trigger('click')
  await checkboxes[0]?.trigger('click')
  expect(wrapper.emitted('submit')).toBeUndefined()
  await wrapper.findAll('button').find(button => button.text() === '本周不再提示')?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([
    ['act_follow_up_1', { choices: ['task_1', 'task_12'], suppress_week: true }],
  ])
})

it('accepts empty normal disposition submissions and leaves archived results non-actionable', async () => {
  const draft = dispositionBlock
  const block = InteractionBlockSchema.parse(draft)
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  await wrapper.findAll('button').find(button => button.text() === '提交')?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([['act_follow_up_1', { choices: [], suppress_week: false }]])

  await wrapper.setProps({ block: InteractionBlockSchema.parse({
    ...draft,
    state: 'READ_ONLY',
    submit_action_id: null,
    secondary_action: null,
    disposition_items: draft.disposition_items.map((item, index) => index === 0
      ? { ...item, state: 'unknown', result_title: '结果待核对', result_message: '暂未确认是否写入' }
      : item),
  }) })
  expect(wrapper.find('input[type="checkbox"]').exists()).toBe(false)
  expect(wrapper.text()).not.toContain('本周不再提示')
  expect(wrapper.text()).toContain('结果待核对')
  expect(wrapper.text()).toContain('暂未确认是否写入')
})

it.each([
  ['取消', '客户不对', { choice: 'cancel', reason: 'wrong_customer' }],
  ['取消', '跳过原因', { choice: 'cancel' }],
])('submits only the chosen confirmation command (%s, %s)', async (command, reason, expected) => {
  const block = InteractionBlockSchema.parse({
    id: 'confirm', type: 'interaction', interaction_id: 'confirm',
    interaction_type: 'confirmation', state: 'ACTIVE', prompt: '确认写入？',
    options: [{ value: 'confirm', label: '确认' }, { value: 'cancel', label: '取消' }],
    selection_mode: 'single', submit_action_id: 'act_confirm',
    cancel_reasons: [{ value: 'wrong_customer', label: '客户不对' }],
  })
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  await wrapper.findAll('button').find(button => button.text() === command)?.trigger('click')
  if (reason !== null) {
    expect(wrapper.emitted('submit')).toBeUndefined()
    await wrapper.findAll('button').find(button => button.text() === reason)?.trigger('click')
  }
  expect(wrapper.emitted('submit')).toEqual([['act_confirm', expected]])
})

it('opens cancel reasons on the activity confirmation card without cancelling', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_activity_reasons', type: 'interaction', interaction_id: 'ix_activity_reasons',
    interaction_type: 'confirmation', business_action: 'confirm_activity_write',
    state: 'ACTIVE', prompt: '确认后写入这条客户活动？', fields: [],
    facts: [{ key: 'customer', label: '客户', value: '通力电梯', group: 'write' }],
    options: [{ value: 'confirm', label: '确认写入' }, { value: 'cancel', label: '取消' }],
    selection_mode: 'single', submit_on_select: true, submit_action_id: 'act_1',
    cancel_reasons: [{ value: 'wrong_customer', label: '客户不对' }],
  })
  const wrapper = mount(AgentUIInteractionBlock, { props: { block }, attachTo: document.body })
  // The card has exactly two commands: a content change is typed, never a 「修改内容」 form (CRM-296).
  expect(wrapper.findAll('button').map(button => button.text())).not.toContain('修改内容')
  const cancel = wrapper.findAll('button').find(button => button.text() === '取消')
  if (cancel === undefined) throw new Error('Expected the cancel button')

  expect(cancel.attributes('aria-expanded')).toBe('false')
  expect(wrapper.find('[role="group"][id$="-cancel-reasons"]').isVisible()).toBe(false)
  await cancel.trigger('click')
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(cancel.attributes('aria-expanded')).toBe('true')
  expect(wrapper.find('[role="group"][id$="-cancel-reasons"]').isVisible()).toBe(true)

  await wrapper.find('[role="group"][id$="-cancel-reasons"]').findAll('button').find(button => button.text() === '客户不对')?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([['act_1', { choice: 'cancel', reason: 'wrong_customer' }]])
  wrapper.unmount()
})

it('filters dependent form options and clears a prior value on parent change', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'opportunity', type: 'interaction', interaction_id: 'opportunity',
    interaction_type: 'form', business_action: 'create_opportunity_proposal',
    allow_cancel: true, state: 'ACTIVE', prompt: '补充商机', submit_action_id: 'act_opp',
    fields: [
      { key: 'product', label: '产品', field_type: 'select', default_value: 'a', source_label: '来自原文',
        options: [{ value: 'a', label: '产品 A' }, { value: 'b', label: '产品 B' }] },
      { key: 'module', label: '模块', field_type: 'select', default_value: 'm1', depends_on_key: 'product',
        error_message: '请核对模块',
        options: [{ value: 'm1', label: '模块 A', depends_on_value: 'a' }, { value: 'm2', label: '模块 B', depends_on_value: 'b' }] },
    ],
  })
  const wrapper = mount(AgentUIInteractionBlock, {
    props: { block },
    global: { stubs: { SelectContent: { template: '<div><slot /></div>' }, SelectItem: true } },
  })
  expect(wrapper.text()).toContain('来自原文')
  expect(wrapper.get('[role="alert"]').text()).toBe('请核对模块')
  const controls = wrapper.findAllComponents(Select)
  const [productSelector, moduleSelector] = controls
  if (productSelector === undefined || moduleSelector === undefined) throw new Error('Expected both form selects')
  const moduleOptions = (): unknown[] => moduleSelector.getComponent(SelectContent).findAllComponents(SelectItem).map(option => option.props('value') as unknown)
  expect(moduleOptions()).toEqual(['m1'])
  const productEmit = productSelector.vm as unknown as { $emit: (event: 'update:modelValue', value: string) => void }
  productEmit.$emit('update:modelValue', 'b')
  await wrapper.vm.$nextTick()
  expect(moduleOptions()).toEqual(['m2'])
  expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  await wrapper.findAll('button').find(button => button.text() === '提交')?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([['act_opp', { product: 'b', module: null }]])
})

it('cancels a structured edit form using a choice rather than field values', async () => {
  const block = InteractionBlockSchema.parse({
    ...followUpContentBlock,
    interaction_type: 'form',
    business_action: 'edit_confirmation',
    allow_blank: undefined,
  })
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  await wrapper.findAll('button').find(button => button.text() === '取消')?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([['act_follow_up_content', { choice: 'cancel' }]])
})

it('splits a customer month segment from a dated sales follow-up', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_interaction_activity',
    type: 'interaction',
    interaction_id: 'ix_activity',
    interaction_type: 'confirmation',
    business_action: 'confirm_activity_write',
    state: 'ACTIVE',
    prompt: '确认后写入这条客户活动？',
    fields: [],
    facts: [
      { key: 'customer', label: '客户', value: '通力电梯', group: 'write' },
      { key: 'summary', label: '摘要', value: '客户说下个月初付款，11 月 5 号跟进下付款进展。', group: 'write' },
      { key: 'next_action', label: '下一步', value: '跟进付款进展', group: 'write' },
      { key: 'customer_commitment', label: '客户承诺', value: '下个月初付款（模糊时间，未确定具体日期）', group: 'write' },
      { key: 'next_follow_time', label: '跟进时间', value: '2026-11-05（周四）09:00', group: 'write', status_label: '默认时刻', source: '原话：“11 月 5 号”' },
      { key: 'activity_kind', label: '活动类型', value: '电话跟进', group: 'activity_kind', status_label: '已识别' }
    ],
    options: [
      { value: 'confirm', label: '确认写入', disabled: false },
      { value: 'cancel', label: '取消', disabled: false }
    ],
    selection_mode: 'single',
    submit_on_select: true,
    submit_action_id: 'act_1'
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  const rows = Object.fromEntries(wrapper.findAll('[data-activity-prop]').map(row => [
    row.get('dt').text(),
    row.get('dd').text()
  ]))

  expect(rows['下一步']).toBe('跟进付款进展')
  expect(rows['客户承诺']).toBe('下个月初付款（模糊时间，未确定具体日期）')
  expect(wrapper.get('[data-activity-time-value]').text()).toBe('2026-11-05（周四）09:00')
  expect(rows['跟进时间']).toBe('2026-11-05（周四）09:00（默认时刻）')

  expect(wrapper.find('[data-activity-score]').exists()).toBe(false)
  await wrapper.get('[data-activity-basis] button').trigger('click')
  expect(wrapper.get('[data-activity-basis] button').attributes('aria-expanded')).toBe('true')
  expect(wrapper.get('[data-activity-score]').element.closest('[data-activity-basis]')).not.toBeNull()
  expect(wrapper.get('[data-activity-score] button').attributes('aria-expanded')).toBe('false')
  await wrapper.get('[data-activity-score] button').trigger('click')
  expect(wrapper.get('[data-activity-score] button').attributes('aria-expanded')).toBe('true')
  expect(wrapper.get('[data-activity-score]').text()).toContain('原话：')
})

it('shows a full month commitment separately from a sales date', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_interaction_full_month',
    type: 'interaction',
    interaction_id: 'ix_full_month',
    interaction_type: 'confirmation',
    business_action: 'confirm_activity_write',
    state: 'ACTIVE',
    prompt: '确认后写入这条客户活动？',
    fields: [],
    facts: [
      { key: 'customer', label: '客户', value: '上海期货信息技术有限公司', group: 'write' },
      { key: 'summary', label: '摘要', value: '预计11月份可以完成付款，11月15号跟进付款方面的情况。', group: 'write' },
      { key: 'next_action', label: '下一步', value: '11月15号跟进付款方面的情况', group: 'write' },
      { key: 'customer_commitment', label: '客户承诺', value: '预计11月份可以完成付款（整月，未确定具体日期）', group: 'write' },
      { key: 'next_follow_time', label: '跟进时间', value: '2026-11-15（周日）15:00', group: 'write', source: '原话：“11月15号下午3点”' },
      { key: 'activity_kind', label: '活动类型', value: '微信跟进', group: 'activity_kind', status_label: '已识别' }
    ],
    options: [
      { value: 'confirm', label: '确认写入', disabled: false },
      { value: 'cancel', label: '取消', disabled: false }
    ],
    selection_mode: 'single',
    submit_on_select: true,
    submit_action_id: 'act_1'
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  const rows = Object.fromEntries(wrapper.findAll('[data-activity-prop]').map(row => [
    row.get('dt').text(),
    row.get('dd').text()
  ]))

  expect(rows['客户承诺']).toBe('预计11月份可以完成付款（整月，未确定具体日期）')
  expect(wrapper.get('[data-activity-time-value]').text()).toBe('2026-11-15（周日）15:00')
  expect(rows['跟进时间']).toBe('2026-11-15（周日）15:00')
  expect(wrapper.text()).not.toContain('11月1日')
  expect(wrapper.text()).not.toContain('11月30')

  expect(wrapper.find('[data-activity-score]').exists()).toBe(false)
  await wrapper.get('[data-activity-basis] button').trigger('click')
  expect(wrapper.get('[data-activity-basis] button').attributes('aria-expanded')).toBe('true')
  expect(wrapper.get('[data-activity-score]').element.closest('[data-activity-basis]')).not.toBeNull()
  expect(wrapper.get('[data-activity-score] button').attributes('aria-expanded')).toBe('false')
  await wrapper.get('[data-activity-score] button').trigger('click')
  expect(wrapper.get('[data-activity-score] button').attributes('aria-expanded')).toBe('true')
  expect(wrapper.get('[data-activity-score]').text()).toContain('原话：')
})

it('keeps business fields primary and nests legacy background and organizing sources under one reference disclosure', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_interaction_density',
    type: 'interaction',
    interaction_id: 'ix_density',
    interaction_type: 'confirmation',
    business_action: 'confirm_activity_write',
    state: 'ACTIVE',
    prompt: '确认后写入这条客户活动？',
    fields: [],
    facts: [
      { key: 'customer', label: '客户', value: '上海期货信息技术有限公司', group: 'write' },
      { key: 'summary', label: '摘要', value: '今天通过微信对齐了合同和发票。', group: 'write' },
      { key: 'next_action', label: '下一步', value: '11 月 15 日跟进付款', group: 'write' },
      { key: 'next_follow_time', label: '跟进时间', value: '11 月 15 日', group: 'write' },
      { key: 'activity_kind', label: '活动类型', value: '微信跟进', group: 'activity_kind', status_label: 'AI 已识别 · 高置信度', source: '从今天微信联系中识别' },
      { key: 'change_signal', label: '客户上下文判断', value: '推进', group: 'context', source: '这次出现了新的确认或下一步。' },
      { key: 'context_evidence', label: '依据', value: '2026-09-23 微信沟通；2026-09-01 上次拜访', group: 'context' },
      { key: 'context_notice_1', label: '需要注意', value: '没有权限查看这部分内容', group: 'context' },
      { key: 'score', label: '内容质量', value: '76 / 100', group: 'score' },
      { key: 'score_reason', label: '评分依据', value: '主体和下一步都已整理', group: 'score' }
    ],
    options: [
      { value: 'confirm', label: '确认写入', disabled: false },
      { value: 'cancel', label: '取消', disabled: false }
    ],
    selection_mode: 'single',
    submit_on_select: true,
    submit_action_id: 'act_1'
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

  expect(wrapper.get('[data-activity-customer]').text()).toContain('上海期货信息技术有限公司')
  expect(wrapper.get('[data-activity-summary]').text()).toBe('今天通过微信对齐了合同和发票。')
  expect(wrapper.find('[data-activity-change]').exists()).toBe(false)
  expect(wrapper.find('[data-activity-prop="activity_kind"] [data-tone="success"]').exists()).toBe(false)

  // 折叠区收起时不渲染内容；「参考与依据」是唯一的顶层折叠区，整理依据嵌套在它里面。
  const basis = wrapper.get('[data-activity-basis]')
  const basisTrigger = basis.get('button')
  expect(basisTrigger.attributes('aria-expanded')).toBe('false')
  expect(wrapper.findAll('[data-activity-basis]')).toHaveLength(1)

  await basisTrigger.trigger('click')

  const organizing = basis.get('[data-activity-score]')
  expect(organizing.get('button').attributes('aria-expanded')).toBe('false')
  expect(basis.text()).toContain('2026-09-23 微信沟通')
  expect(basis.text()).toContain('没有权限查看这部分内容')
  expect(organizing.get('button').attributes('aria-expanded')).toBe('false')

  await organizing.get('button').trigger('click')
  expect(organizing.get('button').attributes('aria-expanded')).toBe('true')

  expect(wrapper.get('[data-activity-evidence]').text()).toContain('类型依据：从今天微信联系中识别')
  expect(organizing.text()).not.toContain('从今天微信联系中识别')
  expect(organizing.text()).toContain('76 / 100')
  expect(organizing.text()).toContain('主体和下一步都已整理')
  expect(wrapper.get('[data-activity-prop="activity_kind"]').text()).not.toContain('从今天微信联系中识别')
  expect(wrapper.findAll('button').map(button => button.text())).toEqual(['查看参考与依据', '内容评分与整理依据', '取消', '确认写入'])
})

it('opens the existing reference disclosure and focuses the frozen comparison without submitting an action', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_interaction_comparison',
    type: 'interaction',
    interaction_id: 'ix_comparison',
    interaction_type: 'confirmation',
    business_action: 'confirm_activity_write',
    state: 'ACTIVE',
    prompt: '确认后写入这条客户活动？',
    fields: [],
    facts: [
      { key: 'customer', label: '客户', value: '通力电梯', group: 'write' },
      { key: 'summary', label: '摘要', value: '客户更新了评审安排。', group: 'write' },
      { key: 'customer_commitment', label: '客户承诺', value: '客户确认周五评审', group: 'write' },
      { key: 'next_action', label: '下一步', value: '发送更新后的材料', group: 'write' },
      { key: 'change_summary', label: '具体变化', value: '评审由周四改至周五', group: 'context' },
      { key: 'comparison_previous', label: '此前', value: '原定周四评审', source: '2026-11-10 活动摘要', group: 'context' },
      { key: 'comparison_current', label: '本次', value: '改到周五评审', source: '本次客户原话', group: 'context' },
      { key: 'context_status', label: '参考状态', value: '仅比较可读取的历史', group: 'context' },
      { key: 'opportunity', label: '参考商机', value: '电梯更新 · 方案评审', group: 'context' },
      { key: 'score', label: '内容质量', value: '82 / 100', group: 'score' }
    ],
    options: [
      { value: 'confirm', label: '确认写入', disabled: false },
      { value: 'cancel', label: '取消', disabled: false }
    ],
    selection_mode: 'single',
    submit_on_select: true,
    submit_action_id: 'act_comparison'
  })
  const wrapper = mount(AgentUIInteractionBlock, { props: { block }, attachTo: document.body })
  try {
    const basis = wrapper.get('[data-activity-basis]')
    const basisTrigger = basis.get('button')
    expect(basisTrigger.attributes('aria-expanded')).toBe('false')
    expect(wrapper.findAll('[data-activity-prop] dt').map(node => node.text())).toEqual(['客户承诺', '下一步'])
    expect(wrapper.get('[data-activity-change]').text()).toContain('评审由周四改至周五')

    await wrapper.get('[data-activity-comparison-link]').trigger('click')

    expect(basisTrigger.attributes('aria-expanded')).toBe('true')
    expect(basis.get('[data-activity-comparison-previous]').text()).toContain('原定周四评审')
    expect(basis.get('[data-activity-comparison-previous]').text()).toContain('2026-11-10 活动摘要')
    expect(basis.get('[data-activity-comparison-current]').text()).toContain('改到周五评审')
    expect(basis.get('[data-activity-comparison-current]').text()).toContain('本次客户原话')
    expect(basis.get('[data-activity-opportunity]').text()).toContain('电梯更新 · 方案评审')
    expect(basis.text()).toContain('仅比较可读取的历史')
    expect(basis.get('[data-activity-score] button').attributes('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(basis.get('[data-activity-history-heading]').element)
    expect(wrapper.findAll('[data-activity-prop] dd').filter(node => node.text() === '客户确认周五评审')).toHaveLength(1)
    expect(wrapper.emitted('submit')).toBeUndefined()
  } finally {
    wrapper.unmount()
  }
})

it('keeps ignored input noise only in nested organizing details and omits it when absent', async () => {
  const confirmation = (extra: Record<string, string>[]): ReturnType<typeof InteractionBlockSchema.parse> => InteractionBlockSchema.parse({
    id: 'b_interaction_noise',
    type: 'interaction',
    interaction_id: 'ix_noise',
    interaction_type: 'confirmation',
    business_action: 'confirm_activity_write',
    state: 'ACTIVE',
    prompt: '确认后写入这条客户活动？',
    fields: [],
    facts: [
      { key: 'customer', label: '客户', value: '广州睿狐科技有限公司', group: 'write' },
      { key: 'summary', label: '摘要', value: '张总预算已批。', group: 'write' },
      ...extra
    ],
    options: [
      { value: 'confirm', label: '确认写入', disabled: false },
      { value: 'cancel', label: '取消', disabled: false }
    ],
    selection_mode: 'single',
    submit_on_select: true,
    submit_action_id: 'act_1'
  })

  const shown = mount(AgentUIInteractionBlock, {
    props: { block: confirmation([{ key: 'ignored_noise', label: '已忽略', value: '已忽略 3 处发言时间', group: 'context' }]) }
  })
  // 被忽略的原文片段只出现在嵌套的整理依据里。
  await shown.get('[data-activity-basis] button').trigger('click')
  await shown.get('[data-activity-score] button').trigger('click')
  expect(shown.findAll('[data-activity-ignored-noise]').map(node => node.text())).toEqual(['已忽略 3 处发言时间'])
  expect(shown.get('[data-activity-ignored-noise]').element.closest('[data-activity-score]')).not.toBeNull()

  const absent = mount(AgentUIInteractionBlock, { props: { block: confirmation([]) } })
  expect(absent.find('[data-activity-basis]').exists()).toBe(false)
  expect(absent.find('[data-activity-ignored-noise]').exists()).toBe(false)
})

it('keeps an unrecognized activity type and its reason outside the fold', () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_interaction_unknown_kind',
    type: 'interaction',
    interaction_id: 'ix_unknown_kind',
    interaction_type: 'confirmation',
    business_action: 'confirm_activity_write',
    state: 'ACTIVE',
    prompt: '确认后写入这条客户活动？',
    fields: [],
    facts: [
      { key: 'customer', label: '客户', value: '通力电梯', group: 'write' },
      { key: 'summary', label: '摘要', value: '聊了付款。', group: 'write' },
      {
        key: 'activity_kind',
        label: '活动类型',
        value: '请选择本次活动的主渠道',
        group: 'activity_kind',
        status_label: '未识别 · 需要确认',
        source: '原文没有写明渠道',
        options: [{ value: 'WECHAT_FOLLOW_UP', label: '微信跟进', disabled: false }]
      }
    ],
    options: [
      { value: 'confirm', label: '确认写入', disabled: true, description: '先选择活动类型' },
      { value: 'cancel', label: '取消', disabled: false }
    ],
    selection_mode: 'single',
    submit_on_select: true,
    submit_action_id: 'act_1'
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

  expect(wrapper.text()).toContain('等待选择类型')
  expect(wrapper.get('[data-agent-ui-kind-evidence]').text()).toBe('原文没有写明渠道')
  expect(wrapper.find('[data-activity-basis]').exists()).toBe(false)
  expect(wrapper.findAll('button').filter(button => button.attributes('disabled') !== undefined).map(button => button.text())).toEqual(['确认写入'])
})

it('replays a historical activity confirmation without write actions', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_interaction_history',
    type: 'interaction',
    interaction_id: 'ix_history',
    interaction_type: 'confirmation',
    business_action: 'confirm_activity_write',
    state: 'READ_ONLY',
    prompt: '确认后写入这条客户活动？',
    fields: [],
    facts: [
      { key: 'customer', label: '客户', value: '上海期货信息技术有限公司', group: 'write' },
      { key: 'summary', label: '摘要', value: '当时冻结的活动正文。', group: 'write' },
      { key: 'activity_kind', label: '活动类型', value: '微信跟进', group: 'activity_kind', status_label: '历史冻结', source: '当时的识别来源' },
      { key: 'change_signal', label: '客户上下文判断', value: '推进', group: 'context', source: '当时判断。' },
      { key: 'score_reason', label: '评分依据', value: '当时评分理由', group: 'score' }
    ],
    options: [
      { value: 'confirm', label: '确认写入', disabled: false },
      { value: 'cancel', label: '取消', disabled: false }
    ],
    selection_mode: 'single',
    submit_on_select: true,
    submit_action_id: null
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

  expect(wrapper.text()).toContain('客户跟进·上海期货信息技术有限公司')
  expect(wrapper.findAll('[role="status"]').filter(tag => tag.text() === '历史')).toHaveLength(1)
  expect(wrapper.text()).not.toContain('历史冻结')
  // 收敛为单行只读摘要条，没有任何操作按钮
  expect(wrapper.findAll('button')).toHaveLength(0)
  expect(wrapper.text()).not.toContain('取消')
  expect(wrapper.text()).not.toContain('修改类型')
  expect(wrapper.text()).not.toContain('再次写入')
})

const KIND_OPTIONS = [
  { value: 'ONLINE_MEETING', label: '线上会议', description: '远程会议', group: '会议' },
  { value: 'OFFLINE_MEETING', label: '线下会议', description: '当面开会', group: '会议' },
  { value: 'WECHAT_FOLLOW_UP', label: '微信跟进', description: '微信 / 企业微信', group: '跟进' },
  { value: 'OTHER_FOLLOW_UP', label: '其他跟进', description: '以上都不是', group: '跟进' }
]

it('groups the activity kinds and shows the wording that triggered the question', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_kind_choice',
    type: 'interaction',
    interaction_id: 'ix_kind_choice',
    interaction_type: 'choice',
    business_action: 'select_activity_kind',
    state: 'ACTIVE',
    prompt: '这次沟通属于哪种活动？',
    hint: '原文提到：微信、线上会议',
    fields: [],
    facts: [],
    options: KIND_OPTIONS,
    selection_mode: 'single',
    min_selections: 1,
    max_selections: 1,
    submit_on_select: true,
    submit_action_id: 'act_kind'
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

  const headings = wrapper.findAll('[role="radiogroup"] > p').map(heading => heading.text())
  expect(headings).toEqual(['会议', '跟进'])
  expect(wrapper.get('[data-agent-ui-kind-hint]').text()).toContain('原文提到：')
  expect(wrapper.get('[data-agent-ui-kind-hint]').text()).toContain('微信')
  expect(wrapper.get('[data-agent-ui-kind-hint]').text()).toContain('请按本次实际发生的沟通来选')
  expect(wrapper.text()).not.toContain('原文提到：微信、线上会议')

  const options = wrapper.findAll('[role="radio"]')
  expect(options.map(button => button.text())).toEqual([
    '线上会议远程会议', '线下会议当面开会', '微信跟进微信 / 企业微信', '其他跟进以上都不是'
  ])
  expect(options.every(button => button.attributes('aria-checked') === 'false')).toBe(true)

  await options[2]?.trigger('click')
  expect(wrapper.emitted('submit')?.[0]).toEqual(['act_kind', { choice: 'WECHAT_FOLLOW_UP' }])
})

it('keeps a resolved activity kind read-only with its origin', () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_kind_history',
    type: 'interaction',
    interaction_id: 'ix_kind_history',
    interaction_type: 'choice',
    business_action: 'select_activity_kind',
    state: 'SUBMITTED',
    prompt: '这次沟通属于哪种活动？',
    hint: '原文提到：微信',
    fields: [],
    facts: [],
    options: KIND_OPTIONS,
    selection_mode: 'single',
    min_selections: 1,
    max_selections: 1,
    submit_on_select: true,
    submitted_values: { choice: 'WECHAT_FOLLOW_UP' },
    submit_action_id: null
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

  expect(wrapper.get('[data-agent-ui-submitted-choice]').text()).toContain('已选「微信跟进」')
  expect(wrapper.text()).toContain('已处理')
  expect(wrapper.find('[data-agent-ui-kind-hint]').exists()).toBe(false)
  expect(wrapper.findAll('button')).toHaveLength(0)
})

it('renders a plain subtitle hint for non-activity-kind choice cards like settle_profile_proposals', () => {
  const hint = '每项将单独保存到对应客户资料模块，不影响已保存的客户活动；点「打开表单」后可先核对或补全再保存，不会直接写入。'
  const block = InteractionBlockSchema.parse({
    id: 'b_profile_proposals',
    type: 'interaction',
    interaction_id: 'ix_profile_proposals',
    interaction_type: 'choice',
    business_action: 'settle_profile_proposals',
    state: 'ACTIVE',
    prompt: '客户活动已保存；以下提到的客户资料，要分别建档或更新吗？',
    hint,
    fields: [],
    facts: [],
    options: [
      {
        value: 'go:0',
        label: '打开建档表单',
        group: '新建联系人：王敏',
        description: '已识别：姓名 王敏、职位 采购总监｜原话：王敏是采购总监',
        disabled: false
      },
      {
        value: 'skip:0',
        label: '不保存',
        group: '新建联系人：王敏',
        disabled: false
      },
      {
        value: 'none',
        label: '全部不保存',
        group: '全部',
        disabled: false
      }
    ],
    selection_mode: 'single',
    min_selections: 1,
    max_selections: 1,
    submit_on_select: true,
    submit_action_id: 'act_profile_proposals'
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

  expect(wrapper.find('[data-agent-ui-kind-hint]').exists()).toBe(false)
  expect(wrapper.get('[data-agent-ui-choice-hint]').text()).toBe(hint)
  expect(wrapper.text()).not.toContain('请按本次实际发生的沟通来选')
  expect(wrapper.text()).toContain('打开建档表单')
  expect(wrapper.text()).toContain('全部不保存')
})

it('offers a retry with the same choice when the card never reported an outcome', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_kind_failed',
    type: 'interaction',
    interaction_id: 'ix_kind_failed',
    interaction_type: 'choice',
    business_action: 'select_activity_kind',
    state: 'ACTIVE',
    prompt: '这次沟通属于哪种活动？',
    hint: null,
    fields: [],
    facts: [],
    options: KIND_OPTIONS,
    selection_mode: 'single',
    min_selections: 1,
    max_selections: 1,
    submit_on_select: true,
    submit_action_id: 'act_kind_failed'
  })

  const wrapper = mount(AgentUIInteractionBlock, {
    props: { block, notice: { kind: 'failed', choice: 'WECHAT_FOLLOW_UP', clientRequestId: 'req_1' } }
  })

  expect(wrapper.text()).toContain('提交失败')
  expect(wrapper.find('[data-agent-ui-card-notice="failed"] button').exists()).toBe(true)
  expect(wrapper.get('[role="radio"][aria-checked="true"]').text()).toContain('微信跟进')

  await wrapper.get('[data-agent-ui-card-notice="failed"] button').trigger('click')
  expect(wrapper.emitted('submit')?.[0]).toEqual(['act_kind_failed', { choice: 'WECHAT_FOLLOW_UP' }])
})

it('keeps the kind card open when the submitted choice is outside the card', () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_kind_invalid',
    type: 'interaction',
    interaction_id: 'ix_kind_invalid',
    interaction_type: 'choice',
    business_action: 'select_activity_kind',
    state: 'ACTIVE',
    prompt: '这次沟通属于哪种活动？',
    hint: '原文提到：微信',
    fields: [],
    facts: [],
    options: KIND_OPTIONS,
    selection_mode: 'single',
    min_selections: 1,
    max_selections: 1,
    submit_on_select: true,
    submit_action_id: 'act_kind_invalid'
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block, notice: { kind: 'invalid' } } })

  expect(wrapper.text()).toContain('待处理')
  expect(wrapper.text()).not.toContain('已过期')
  expect(wrapper.get('[data-agent-ui-card-notice="invalid"]').text())
    .toContain('请从卡片给出的活动类型中选择。')
  expect(wrapper.get('[data-agent-ui-kind-hint]').text()).toContain('微信')
  expect(wrapper.findAll('button').some((button) => button.text().includes('微信跟进'))).toBe(true)
})

it('refuses further submissions once the card is stale', () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_kind_expired',
    type: 'interaction',
    interaction_id: 'ix_kind_expired',
    interaction_type: 'choice',
    business_action: 'select_activity_kind',
    state: 'ACTIVE',
    prompt: '这次沟通属于哪种活动？',
    hint: '原文提到：微信',
    fields: [],
    facts: [],
    options: KIND_OPTIONS,
    selection_mode: 'single',
    min_selections: 1,
    max_selections: 1,
    submit_on_select: true,
    submit_action_id: 'act_kind_expired'
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block, notice: { kind: 'expired' } } })

  expect(wrapper.text()).toContain('已过期')
  expect(wrapper.find('[data-agent-ui-card-notice="expired"]').exists()).toBe(true)
  expect(wrapper.find('[data-agent-ui-kind-hint]').exists()).toBe(false)
  expect(wrapper.findAll('button')).toHaveLength(0)
})

it('shows the chosen kind with its origin and only same-category revisions', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_kind_confirm',
    type: 'interaction',
    interaction_id: 'ix_kind_confirm',
    interaction_type: 'confirmation',
    business_action: 'confirm_activity_write',
    state: 'ACTIVE',
    prompt: '确认后写入这条客户活动？',
    fields: [],
    facts: [
      { key: 'customer', label: '客户', value: '某科技公司', group: 'write' },
      { key: 'summary', label: '摘要', value: '微信确认了合同条款。', group: 'write' },
      {
        key: 'activity_kind',
        label: '活动类型',
        value: '微信跟进',
        group: 'activity_kind',
        status_label: '已选择',
        source: '你选择：微信跟进',
        options: [
          { value: 'PHONE_FOLLOW_UP', label: '电话跟进', disabled: false },
          { value: 'WECHAT_FOLLOW_UP', label: '微信跟进', disabled: false }
        ]
      }
    ],
    options: [
      { value: 'cancel', label: '取消', disabled: false },
      { value: 'confirm', label: '确认写入', disabled: false }
    ],
    selection_mode: 'single',
    submit_on_select: true,
    submit_action_id: 'act_kind_confirm',
    form_revision: 2
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

  expect(wrapper.get('[data-activity-prop="activity_kind"]').text()).not.toContain('你选择：微信跟进')
  expect(wrapper.get('[data-activity-evidence]').text()).toContain('类型依据：你选择：微信跟进')
  await wrapper.get('[data-activity-basis] button').trigger('click')
  await wrapper.get('[data-activity-score] button').trigger('click')
  expect(wrapper.get('[data-activity-score]').text()).not.toContain('你选择：微信跟进')

  await wrapper.findAll('button').find(button => button.text() === '修改活动类型')?.trigger('click')
  expect(wrapper.findAll('button').some(button => button.text() === '收起类型选项')).toBe(true)
  const revisions = wrapper.findAll('[role="radio"]')
  expect(revisions.map(button => button.text())).toEqual(['电话跟进', '微信跟进'])
  expect(revisions.map(button => button.attributes('aria-checked'))).toEqual(['false', 'true'])
  // Crossing to a meeting kind is not a tile: the hint says to type the change; there is no form button.
  expect(wrapper.get('[data-agent-ui-kind-family-hint]').text()).toContain('取消后重新发送')
  expect(wrapper.findAll('button').filter(button => button.text() === '修改内容')).toHaveLength(0)

  await revisions[0]?.trigger('click')
  expect(wrapper.emitted('submit')?.[0]).toEqual(['act_kind_confirm', { revise_activity_kind: 'PHONE_FOLLOW_UP' }])
  // Single-Flight: the frozen command is being re-signed, so 「确认写入」 cannot race it.
  const confirm = wrapper.findAll('button').find(button => button.text().startsWith('确认写入'))
  expect(confirm?.attributes('disabled')).toBeDefined()
  await confirm?.trigger('click')
  expect(wrapper.emitted('submit')).toHaveLength(1)
})

const contactFormBlock = (): ReturnType<typeof InteractionBlockSchema.parse> =>
  InteractionBlockSchema.parse({
    id: 'contact', type: 'interaction', interaction_id: 'contact', interaction_type: 'form',
    business_action: 'create_contact', allow_cancel: true, state: 'ACTIVE', prompt: '补全联系人',
    submit_label: '创建联系人', submit_action_id: 'act_contact', options: [],
    fields: [{ key: 'title', label: '职位', field_type: 'text', required: false, default_value: '',
      min_length: 0, max_length: 50, suggestions: ['技术总监', 'CTO'], options: [] }],
  })

it('fills a field from a suggestion without submitting it', async () => {
  const wrapper = mount(AgentUIInteractionBlock, { props: { block: contactFormBlock() } })
  await wrapper.findAll('button').find(button => button.text() === 'CTO')?.trigger('click')
  expect(wrapper.emitted('submit')).toBeUndefined()
  expect((wrapper.get('input').element as HTMLInputElement).value).toBe('CTO')
  await wrapper.findAll('button').find(button => button.text() === '创建联系人')?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([['act_contact', { title: 'CTO' }]])
})

it('parks a direct-create form with a defer choice and keeps one primary action', async () => {
  const wrapper = mount(AgentUIInteractionBlock, { props: { block: contactFormBlock() } })
  const defer = wrapper.findAll('button').find(button => button.text() === '稍后补充')
  expect(defer).toBeDefined()
  await defer?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([['act_contact', { choice: 'defer' }]])
})

const entityFormWithSubject = (resource: 'customer' | 'payment'): Extract<AgentUIBlock, { type: 'interaction' }> => InteractionBlockSchema.parse({
  ...contactFormBlock(),
  prompt: '新建联系人',
  subject: { ref_id: 'ref-cus', resource, public_id: 'cus_1', display_name: '睿狐科技', result_set_id: null }
})

it('names the customer under the card title as a link to its detail', async () => {
  const wrapper = mount(AgentUIInteractionBlock, { props: { block: entityFormWithSubject('customer') } })

  expect(wrapper.get('[data-agent-ui-subject]').text()).toBe('客户：睿狐科技')
  await wrapper.get('[data-agent-ui-subject] button').trigger('click')
  expect(wrapper.emitted('open-entity')?.[0]?.[0]).toMatchObject({ resource: 'customer', public_id: 'cus_1' })
  expect(wrapper.emitted('submit')).toBeUndefined()
})

it('shows an unopenable subject as plain text', () => {
  const wrapper = mount(AgentUIInteractionBlock, { props: { block: entityFormWithSubject('payment') } })

  expect(wrapper.get('[data-agent-ui-subject]').text()).toBe('客户：睿狐科技')
  expect(wrapper.find('[data-agent-ui-subject] button').exists()).toBe(false)
})

it('renders boolean entity-form fields as a full-row checkbox without 是/否 text', async () => {
  const block = InteractionBlockSchema.parse({
    ...contactFormBlock(),
    business_action: 'create_deployment',
    prompt: '新建部署信息',
    submit_label: '提交',
    fields: [
      { key: 'deployment_name', label: '部署名称', field_type: 'text', required: true, default_value: '生产环境', min_length: 1, max_length: 100, options: [] },
      { key: 'is_default', label: '设为默认部署', field_type: 'boolean', required: false, default_value: false, options: [] },
    ],
  })
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

  const checkbox = wrapper.get('[role="checkbox"]')
  const label = wrapper.get('label[for="contact-is_default"]')
  expect(checkbox.attributes('aria-checked')).toBe('false')
  expect(label.text()).toBe('设为默认部署')
  expect(checkbox.element.compareDocumentPosition(label.element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(wrapper.text()).not.toMatch(/[是否]/)
  expect(wrapper.findAll('[data-agent-ui-field]')[1]?.classes()).toContain('sm:col-span-2')

  await checkbox.trigger('click')
  await wrapper.findAll('button').find(button => button.text() === '提交')?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([['act_contact', { deployment_name: '生产环境', is_default: true }]])
})

const foldedContactBlock = (email: string | null): Extract<AgentUIBlock, { type: 'interaction' }> => InteractionBlockSchema.parse({
  ...contactFormBlock(),
  fields: [
    { key: 'name', label: '姓名', field_type: 'text', required: true, default_value: '王总', min_length: 1, max_length: 50, options: [] },
    { key: 'email', label: '邮箱', field_type: 'text', required: false, default_value: email, min_length: 0, max_length: 100, options: [], group: '联系方式' },
    { key: 'authorized_users', label: '授权人数', field_type: 'number', required: false, default_value: null, minimum: 1, maximum: 100, options: [], group: '联系方式' },
  ],
})

const groupTrigger = (wrapper: VueWrapper): ReturnType<VueWrapper['get']> => wrapper.get('[data-agent-ui-field-group] button')

it('folds optional field groups and still submits their values', async () => {
  const empty = mount(AgentUIInteractionBlock, { props: { block: foldedContactBlock(null) } })
  expect(empty.findAll('[data-agent-ui-field]')).toHaveLength(1)
  expect(groupTrigger(empty).text()).toContain('联系方式')
  expect(groupTrigger(empty).attributes('aria-expanded')).toBe('false')

  // A fold that already holds a value starts open; closing it hides the inputs, not the values.
  const prefilled = mount(AgentUIInteractionBlock, { props: { block: foldedContactBlock('wang@example.com') } })
  expect(prefilled.findAll('[data-agent-ui-field]')).toHaveLength(3)
  await groupTrigger(prefilled).trigger('click')
  expect(prefilled.findAll('[data-agent-ui-field]')).toHaveLength(1)
  await prefilled.findAll('button').find(button => button.text() === '创建联系人')?.trigger('click')
  expect(prefilled.emitted('submit')).toEqual([['act_contact', { name: '王总', email: 'wang@example.com', authorized_users: null }]])
})

it('opens a closed fold holding an invalid value and focuses that field on submit', async () => {
  const wrapper = mount(AgentUIInteractionBlock, { props: { block: foldedContactBlock(null) }, attachTo: document.body })
  await groupTrigger(wrapper).trigger('click')
  await wrapper.get('input#contact-authorized_users').setValue('500')
  await groupTrigger(wrapper).trigger('click')
  expect(wrapper.find('input#contact-authorized_users').exists()).toBe(false)

  await wrapper.findAll('button').find(button => button.text() === '创建联系人')?.trigger('click')
  await new Promise<void>((resolve) => { setTimeout(resolve, 0) })

  expect(wrapper.emitted('submit')).toBeUndefined()
  expect(groupTrigger(wrapper).attributes('aria-expanded')).toBe('true')
  expect(document.activeElement).toBe(wrapper.get('input#contact-authorized_users').element)
  wrapper.unmount()
})

it('offers number and date suggestions as chips while the inputs stay blank', async () => {
  const block = InteractionBlockSchema.parse({
    ...contactFormBlock(),
    business_action: 'create_opportunity',
    submit_label: '创建商机',
    fields: [
      { key: 'total_amount', label: '金额', field_type: 'number', required: true, default_value: null, minimum: 0, maximum: 1000000000, options: [], suggestions: ['500000'] },
      { key: 'expected_closing_date', label: '预计签单', field_type: 'date', required: true, default_value: null, options: [], suggestions: ['2027-01-31', '2027-02-28'] },
    ],
  })
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  const amount = wrapper.get('input#contact-total_amount').element as HTMLInputElement
  const closing = wrapper.get('input#contact-expected_closing_date').element as HTMLInputElement
  expect([amount.value, closing.value]).toEqual(['', ''])
  expect(wrapper.findAll('[data-agent-ui-suggestions]')).toHaveLength(2)

  const chip = (text: string): ReturnType<VueWrapper['get']> | undefined => wrapper.findAll('[data-agent-ui-suggestions] button').find(button => button.text() === text)
  await chip('500000')?.trigger('click')
  await chip('2027-02-28')?.trigger('click')
  expect([amount.value, closing.value]).toEqual(['500000', '2027-02-28'])
  expect(chip('500000')?.attributes('aria-pressed')).toBe('true')
  expect(chip('2027-01-31')?.attributes('aria-pressed')).toBe('false')
  await wrapper.findAll('button').find(button => button.text() === '创建商机')?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([['act_contact', { total_amount: 500000, expected_closing_date: '2027-02-28' }]])
})

it('collapses non-active entity forms into a single summary line without form chrome', () => {
  const submitted = mount(AgentUIInteractionBlock, {
    props: {
      block: InteractionBlockSchema.parse({
        ...entityFormWithSubject('customer'),
        state: 'READ_ONLY',
        prompt: '已提交 · 新建联系人 · 王敏 · 采购经理',
        hint: '不应再显示的提示',
        submit_action_id: null,
      }),
    },
  })

  const collapsed = submitted.get('[data-agent-ui-collapsed-form]')
  expect(collapsed.text()).toBe('已提交 · 新建联系人 · 王敏 · 采购经理')
  expect(collapsed.get('svg').classes()).toContain('text-tone-success')
  expect(submitted.find('form').exists()).toBe(false)
  expect(submitted.find('footer').exists()).toBe(false)
  expect(submitted.find('[data-agent-ui-subject]').exists()).toBe(false)
  expect(submitted.find('[data-agent-ui-form-hint]').exists()).toBe(false)

  const cancelled = mount(AgentUIInteractionBlock, {
    props: {
      block: InteractionBlockSchema.parse({
        ...contactFormBlock(),
        state: 'READ_ONLY',
        prompt: '已取消 · 新建联系人',
        submit_action_id: null,
      }),
    },
  })
  expect(cancelled.get('[data-agent-ui-collapsed-form]').text()).toBe('已取消 · 新建联系人')
  expect(cancelled.get('[data-agent-ui-collapsed-form] svg').classes()).toContain('text-muted-foreground')
})

it('does not collapse non-entity forms such as proposal or confirmation edit', () => {
  for (const business_action of ['create_opportunity_proposal', 'edit_confirmation'] as const) {
    const wrapper = mount(AgentUIInteractionBlock, {
      props: {
        block: InteractionBlockSchema.parse({
          ...contactFormBlock(),
          business_action,
          state: 'READ_ONLY',
          prompt: '补全商机',
          submit_action_id: null,
        }),
      },
    })
    expect(wrapper.find('[data-agent-ui-collapsed-form]').exists()).toBe(false)
  }
})

it('renders read_only fields as non-editable reference blocks and excludes them from submit payload', async () => {
  const block = InteractionBlockSchema.parse({
    ...contactFormBlock(),
    id: 'blk_supplement_contact',
    business_action: 'supplement_contact',
    prompt: '补充联系人资料 · 孙自豪（138****8000）',
    submit_action_id: 'act_supplement',
    submit_label: '确认补充',
    fields: [
      {
        key: 'existing_remark',
        label: '已有备注',
        field_type: 'textarea',
        required: false,
        default_value: '偏好线下沟通\n已签保密协议',
        read_only: true,
        min_length: 0,
        max_length: 2000,
        options: [],
      },
      {
        key: 'remark_append',
        label: '追加备注',
        field_type: 'textarea',
        required: false,
        default_value: '下周三技术评审',
        min_length: 0,
        max_length: 2000,
        options: [],
      },
      {
        key: 'email',
        label: '邮箱',
        field_type: 'text',
        required: false,
        default_value: 'sun@ruihu.example',
        min_length: 0,
        max_length: 120,
        options: [],
      },
    ],
  })
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

  const readonlyField = wrapper.get('[data-agent-ui-readonly-field]')
  expect(readonlyField.text()).toContain('已有备注')
  expect(readonlyField.text()).toContain('只读')
  expect(readonlyField.get('[role="textbox"][aria-readonly="true"]').text()).toBe('偏好线下沟通\n已签保密协议')
  // Only the editable remark_append textarea renders as a <textarea>
  expect(wrapper.findAll('textarea')).toHaveLength(1)

  await wrapper.findAll('button').find(button => button.text() === '确认补充')?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([
    ['act_supplement', { remark_append: '下周三技术评审', email: 'sun@ruihu.example' }],
  ])
})

it('renders structured Markdown in confirm_activity_write summary fact safely', () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_interaction_activity_md',
    type: 'interaction',
    interaction_id: 'int_activity_md',
    interaction_type: 'confirmation',
    business_action: 'confirm_activity_write',
    selection_mode: 'single',
    state: 'ACTIVE',
    prompt: '确认后写入这条客户活动？',
    fields: [],
    options: [
      { value: 'confirm', label: '确认写入' },
      { value: 'cancel', label: '取消' },
    ],
    submit_label: '确认写入',
    submit_action_id: 'act_confirm_activity',
    facts: [
      { key: 'customer', label: '客户', value: '星辰科技', group: 'write' },
      {
        key: 'summary',
        label: '沟通内容',
        value: '### 沟通要点\n- **预算确认**：50 万\n<script>alert(1)</script>',
        group: 'write',
      },
    ],
  })
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  const summary = wrapper.get('[data-activity-summary]')
  expect(summary.find('h3').text()).toBe('沟通要点')
  expect(summary.find('strong').text()).toBe('预算确认')
  expect(summary.html()).not.toContain('<script>')
})

it('renders inline customer input and new-customer exit for not-found entity select_customer', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_customer_not_found',
    type: 'interaction',
    interaction_id: 'int_customer_not_found',
    interaction_type: 'choice',
    business_action: 'select_customer',
    selection_mode: 'single',
    min_selections: 1,
    max_selections: 1,
    submit_on_select: true,
    state: 'ACTIVE',
    prompt: '没有找到「星河测试有限公司」，请说明要存到哪个已有客户，或新建客户。',
    fields: [],
    options: [
      { value: 'new_customer', label: '新建客户', description: null, disabled: false },
    ],
    submit_label: '提交',
    submit_action_id: 'act_select_customer',
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  expect(wrapper.find('[data-agent-ui-choice]').exists()).toBe(false)
  expect(wrapper.find('[data-agent-ui-customer-input]').exists()).toBe(true)
  expect(wrapper.get('label').text()).toBe('存到已有客户')

  const submitBtn = wrapper.findAll('button').find(btn => btn.text() === '查找并绑定')
  expect(submitBtn?.attributes('disabled')).toBeDefined()

  const input = wrapper.get('input')
  await input.setValue('光大证券股份有限公司')
  await input.trigger('keydown.enter')
  expect(wrapper.emitted('submit')).toEqual([
    ['act_select_customer', { text: '光大证券股份有限公司' }],
  ])

  // Clicking 新建客户 on a fresh instance emits choice: new_customer
  const wrapper2 = mount(AgentUIInteractionBlock, { props: { block } })
  await wrapper2.get('[data-agent-ui-new-customer]').trigger('click')
  expect(wrapper2.emitted('submit')).toEqual([
    ['act_select_customer', { choice: 'new_customer' }],
  ])
})

it('folds more than ten candidates and reveals the rest in place, focusing the first revealed one', async () => {
  const candidates = Array.from({ length: 12 }, (_, index) => ({
    value: `c${index + 1}`, label: `候选客户 ${index + 1}`, description: null, disabled: false,
  }))
  const block = InteractionBlockSchema.parse({
    id: 'b_customer_many',
    type: 'interaction',
    interaction_id: 'int_customer_many',
    interaction_type: 'choice',
    business_action: 'select_customer',
    selection_mode: 'single',
    min_selections: 1,
    max_selections: 1,
    submit_on_select: true,
    state: 'ACTIVE',
    prompt: '找到多个同名客户，请选择。',
    fields: [],
    options: [...candidates, { value: 'new_customer', label: '新建客户', description: null, disabled: false }],
    submit_label: '提交',
    submit_action_id: 'act_select_customer',
  })
  const wrapper = mount(AgentUIInteractionBlock, { props: { block }, attachTo: document.body })
  const radios = (): string[] => wrapper.get('[data-agent-ui-choice]').findAll('[role="radio"]').map(radio => radio.text())

  expect(radios()).toEqual(candidates.slice(0, 10).map(candidate => candidate.label))
  await wrapper.get('[data-agent-ui-choice-expand]').trigger('click')
  await new Promise<void>((resolve) => { setTimeout(resolve, 0) })

  expect(radios()).toEqual(candidates.map(candidate => candidate.label))
  expect(wrapper.find('[data-agent-ui-choice-expand]').exists()).toBe(false)
  expect(document.activeElement?.textContent).toBe('候选客户 11')
  await wrapper.get('[data-agent-ui-choice]').findAll('[role="radio"]')[11]?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([['act_select_customer', { choice: 'c12' }]])
  wrapper.unmount()
})

it('renders existing candidates separately from inline input and new_customer for multi-match entity select_customer', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_customer_multi',
    type: 'interaction',
    interaction_id: 'int_customer_multi',
    interaction_type: 'choice',
    business_action: 'select_customer',
    selection_mode: 'single',
    min_selections: 1,
    max_selections: 1,
    submit_on_select: true,
    state: 'ACTIVE',
    prompt: '找到多个匹配「光大」的客户，请选择一个，或新建客户。',
    fields: [],
    options: [
      { value: '101', label: '光大证券股份有限公司', description: null, disabled: false },
      { value: '102', label: '光大银行总行', description: null, disabled: false },
      { value: 'new_customer', label: '新建客户', description: null, disabled: false },
    ],
    submit_label: '提交',
    submit_action_id: 'act_select_customer_multi',
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  const choiceSection = wrapper.get('[data-agent-ui-choice]')
  expect(choiceSection.text()).toContain('光大证券股份有限公司')
  expect(choiceSection.text()).toContain('光大银行总行')
  expect(choiceSection.text()).not.toContain('新建客户')
  expect(wrapper.get('label').text()).toBe('以上都不是？输入其他客户名称')

  const input = wrapper.get('input')
  await input.setValue('星辰科技')
  await wrapper.findAll('button').find(btn => btn.text() === '查找')?.trigger('click')
  expect(wrapper.emitted('submit')).toEqual([
    ['act_select_customer_multi', { text: '星辰科技' }],
  ])
})

it('does not render inline customer input for non-entity select_customer without new_customer option', () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_activity_customer',
    type: 'interaction',
    interaction_id: 'int_activity_customer',
    interaction_type: 'choice',
    business_action: 'select_customer',
    selection_mode: 'single',
    min_selections: 1,
    max_selections: 1,
    submit_on_select: true,
    state: 'ACTIVE',
    prompt: '找到多个客户，请选择。',
    fields: [],
    options: [
      { value: '101', label: '光大证券股份有限公司', description: null, disabled: false },
      { value: '102', label: '光大银行总行', description: null, disabled: false },
    ],
    submit_label: '提交',
    submit_action_id: 'act_activity_customer',
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  expect(wrapper.find('[data-agent-ui-choice]').exists()).toBe(true)
  expect(wrapper.find('[data-agent-ui-customer-input]').exists()).toBe(false)
  expect(wrapper.find('[data-agent-ui-new-customer]').exists()).toBe(false)
})

it('collapses entity select_customer cleanly when READ_ONLY without inputs or buttons', () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_customer_readonly',
    type: 'interaction',
    interaction_id: 'int_customer_readonly',
    interaction_type: 'choice',
    business_action: 'select_customer',
    selection_mode: 'single',
    min_selections: 1,
    max_selections: 1,
    submit_on_select: true,
    state: 'READ_ONLY',
    prompt: '没有找到「星河测试有限公司」，请说明要存到哪个已有客户，或新建客户。',
    fields: [],
    options: [
      { value: 'new_customer', label: '新建客户', description: null, disabled: false },
    ],
    submit_label: '提交',
    submit_action_id: null,
  })

  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  expect(wrapper.find('[data-agent-ui-customer-input]').exists()).toBe(false)
  expect(wrapper.find('[data-agent-ui-new-customer]').exists()).toBe(false)
  expect(wrapper.find('input').exists()).toBe(false)
  expect(wrapper.find('button').exists()).toBe(false)
})

it('labels the dual gate asks apart and keeps the stage off unrelated prompts', () => {
  const badge = (gate_stage: 'quality' | 'next_action'): string => {
    const block = InteractionBlockSchema.parse({ ...followUpContentBlock, business_action: 'collect_field', allow_cancel: false, gate_stage })
    return mount(AgentUIInteractionBlock, { props: { block } }).get('[data-agent-ui-gate-stage]').text()
  }

  expect(badge('quality')).toBe('补充沟通事实')
  expect(badge('next_action')).toBe('下一步行动')
  const stray = InteractionBlockSchema.safeParse({ ...followUpContentBlock, gate_stage: 'quality' })
  expect(stray.success ? [] : stray.error.issues.map(issue => issue.path)).toContainEqual(['gate_stage'])
})

it('keeps what the user typed when chat re-issues the edit form, except the field chat corrected', async () => {
  const carry: { current: FormCarry | null } = { current: null }
  const editForm = (actionId: string, defaults: Record<string, string>): ReturnType<typeof InteractionBlockSchema.parse> =>
    InteractionBlockSchema.parse({
      id: `b_${actionId}`,
      type: 'interaction',
      interaction_id: `ix_${actionId}`,
      interaction_type: 'form',
      business_action: 'edit_confirmation',
      state: 'ACTIVE',
      prompt: '修改活动内容',
      allow_cancel: true,
      fields: Object.entries(defaults).map(([key, value]) => ({ key, label: key, field_type: 'text', min_length: 0, max_length: 200, default_value: value })),
      options: [],
      submit_action_id: actionId
    })
  const mountForm = (block: ReturnType<typeof InteractionBlockSchema.parse>): VueWrapper =>
    mount(AgentUIInteractionBlock, { props: { block }, global: { provide: { [FORM_CARRY_KEY]: carry } } })
  const inputValues = (wrapper: VueWrapper): string[] =>
    wrapper.findAll('input').map(input => (input.element as HTMLInputElement).value)
  const issued = { next_action: '发报价', customer_commitment: '下周回复', location: '' }

  const first = mountForm(editForm('act_r1', issued))
  const [nextAction, commitment] = first.findAll('input')
  await commitment?.setValue('周五前回复')
  await nextAction?.setValue('发合同')
  first.unmount()

  // 聊天“下一步改成发方案”：服务端只改 next_action 的默认值重签表单。
  const second = mountForm(editForm('act_r2', { ...issued, next_action: '发方案' }))
  expect(inputValues(second)).toEqual(['发方案', '周五前回复', ''])
  await second.findAll('button').find(button => button.text() === '提交')?.trigger('click')
  expect(second.emitted('submit')).toEqual([['act_r2', { next_action: '发方案', customer_commitment: '周五前回复', location: '' }]])
  second.unmount()

  // Submitting ends the draft: the next form starts from what the server issued.
  expect(inputValues(mountForm(editForm('act_r3', issued)))).toEqual(['发报价', '下周回复', ''])
})

// ---------------------------------------------------------------- CRM-296

const ACTIVITY_CARD = {
  id: 'b_crm296', type: 'interaction', interaction_id: 'ix_crm296',
  interaction_type: 'confirmation', business_action: 'confirm_activity_write',
  state: 'ACTIVE', prompt: '确认后写入这条客户活动？', fields: [], selection_mode: 'single',
  submit_on_select: true, submit_action_id: 'act_crm296',
  options: [
    { value: 'confirm', label: '确认写入', disabled: false },
    { value: 'cancel', label: '取消', disabled: false }
  ]
}

it('titles the card by what gets written and states that the content is frozen', () => {
  const followUp = InteractionBlockSchema.parse({
    ...ACTIVITY_CARD,
    facts: [
      { key: 'customer', label: '客户', value: '云杉科技', group: 'write' },
      { key: 'activity_kind', label: '活动类型', value: '电话跟进', group: 'activity_kind' },
      { key: 'score', label: '内容质量', value: '86 / 100', group: 'score' }
    ]
  })
  const meeting = InteractionBlockSchema.parse({
    ...ACTIVITY_CARD,
    facts: [{ key: 'activity_kind', label: '活动类型', value: '线上会议', group: 'activity_kind' }]
  })
  const followUpCard = mount(AgentUIInteractionBlock, { props: { block: followUp } })
  const meetingCard = mount(AgentUIInteractionBlock, { props: { block: meeting } })

  expect(followUpCard.get('h2').text()).toBe('确认后写入客户跟进')
  expect(followUpCard.get('[data-agent-ui-activity-frozen]').text()).toBe('内容已锁定，确认后写入')
  expect(followUpCard.findAll('[role="status"]').map(tag => tag.text())).toContain('等你确认')
  expect(meetingCard.get('h2').text()).toBe('确认后写入会议纪要')
  expect(meetingCard.get('[data-agent-ui-activity-frozen]').text()).toBe('内容已锁定，确认后写入')
  followUpCard.unmount()
  meetingCard.unmount()
})

it('groups the rows an edit moved below the unchanged ones with the old value struck through', () => {
  const block = InteractionBlockSchema.parse({
    ...ACTIVITY_CARD,
    facts: [
      { key: 'customer', label: '客户', value: '云杉科技', group: 'write' },
      { key: 'summary', label: '摘要', value: 'POC 测试环境已就绪，客户确认下周二部署生产。', group: 'write' },
      { key: 'next_follow_time', label: '跟进时间', value: '2026年12月7日（周一）', group: 'write', previous_value: '2026年12月5日（周六）' },
      { key: 'next_action', label: '下一步', value: '12-17 前给出部署方案', group: 'write', previous_value: '12-19 前给出部署方案' },
      { key: 'activity_kind', label: '活动类型', value: '电话跟进', group: 'activity_kind', status_label: '已改', previous_value: '微信跟进' },
      { key: 'comparison_change', label: '变化', value: '改期', group: 'context' }
    ]
  })
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

  const changed = wrapper.get('[data-activity-changed]')
  expect(changed.get('h3').text()).toBe('本次改动')
  expect(changed.findAll('[data-activity-changed-prop]').map(row => row.attributes('data-activity-changed-prop')))
    .toEqual(['next_follow_time', 'next_action'])
  expect(changed.findAll('[data-activity-previous-value]').map(row => row.text()))
    .toEqual(['2026年12月5日（周六）', '12-19 前给出部署方案'])
  expect(changed.findAll('[data-activity-previous-value]').every(row => row.classes().includes('line-through'))).toBe(true)
  expect(changed.text()).toContain('已改')
  // The unchanged rows keep their places above; the moved rows left theirs.
  expect(wrapper.find('[data-activity-meta]').exists()).toBe(false)
  expect(wrapper.get('[data-activity-summary]').text()).toContain('POC 测试环境已就绪')
  const kind = wrapper.get('[data-activity-group="activity_kind"]')
  expect(kind.text()).toContain('微信跟进')
  expect(kind.text()).toContain('电话跟进')
  expect(kind.classes()).toContain('order-10')
  // Grid order puts the moved rows below the unchanged ones and above the comparison section.
  expect(changed.classes()).not.toContain('order-20')
  expect(wrapper.get('[data-activity-change]').classes()).toContain('order-20')
})

it('shows only the server-verified change under 和上次跟进相比', () => {
  const block = InteractionBlockSchema.parse({
    ...ACTIVITY_CARD,
    facts: [
      { key: 'customer', label: '客户', value: '星河制造', group: 'write' },
      { key: 'activity_kind', label: '活动类型', value: '电话跟进', group: 'activity_kind' },
      { key: 'comparison_previous_date', label: '和上次跟进相比', value: '12-05', group: 'context' },
      { key: 'comparison_change', label: '变化', value: '改期', group: 'context', source: '客户承诺用印时间：承诺时间后移，依据两次跟进的记录' },
      { key: 'evidence_quote', label: '依据原话', value: '他说这周走完用印', group: 'context' }
    ]
  })
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

  const comparison = wrapper.get('[data-activity-change]')
  expect(comparison.get('[data-activity-comparison-heading]').text()).toBe('和上次跟进（12-05）相比')
  expect(comparison.text()).toContain('改期')
  expect(comparison.text()).toContain('承诺时间后移，依据两次跟进的记录')
  expect(wrapper.get('[data-activity-evidence]').text()).toContain('依据原话：「他说这周走完用印」')
  expect(wrapper.find('[data-activity-changed]').exists()).toBe(false)
})

it('renders an issued 回到确认卡 as its own command, not as a question to ask instead', async () => {
  const block = ({
    id: 'b_refused', type: 'notice', tone: 'warning',
    title: '没有写入：你对云杉科技的权限已变化',
    text: '保存前复核时发现你已不负责这家客户，所以没有写入。整理好的内容还在；权限恢复后可以回到确认卡。',
    actions: [{ type: 'reopen_confirmation', action_id: 'reopen:ast_one', label: '回到确认卡' }]
  })
  const parsed: AgentUIBlock = AgentUIBlockSchema.parse(block)
  if (parsed.type !== 'notice') throw new Error('Expected a notice block')
  const wrapper = mount(AgentUINoticeBlock, { props: { block: parsed } })

  expect(wrapper.find('[data-agent-ui-notice-actions]').exists()).toBe(false)
  const reopen = wrapper.get('[data-agent-ui-notice-commands]').findAll('button').find(button => button.text() === '回到确认卡')
  expect(reopen).toBeDefined()
  await reopen?.trigger('click')
  expect(wrapper.emitted('action')).toEqual([['reopen:ast_one']])
})

it('renders empty next_action in muted tone and shows optional next-step strip only on active activity confirmations', () => {
  const emptyNextAction = '未填写（本次不自动生成跟进待办）'
  const makeBlock = (state: 'ACTIVE' | 'READ_ONLY'): Extract<AgentUIBlock, { type: 'interaction' }> => InteractionBlockSchema.parse({
    ...ACTIVITY_CARD,
    state,
    submit_action_id: state === 'ACTIVE' ? 'act_crm329' : null,
    facts: [
      { key: 'customer', label: '客户', value: '星云制造科技有限公司', group: 'write' },
      { key: 'summary', label: '摘要', value: '信息部确认压测指标全部通过。', group: 'write' },
      { key: 'next_action', label: '下一步', value: emptyNextAction, group: 'write' },
      { key: 'activity_kind', label: '活动类型', value: '电话跟进', group: 'activity_kind' },
    ],
  })

  const active = mount(AgentUIInteractionBlock, { props: { block: makeBlock('ACTIVE') } })
  const nextActionRow = active.get('[data-activity-prop="next_action"]')
  expect(nextActionRow.attributes('data-activity-next-action-empty')).toBe('true')
  expect(nextActionRow.get('dd').text()).toBe(emptyNextAction)
  expect(nextActionRow.get('dd').classes()).toContain('text-muted-foreground')
  const hint = active.get('[data-activity-optional-next-step-hint]')
  expect(hint.text()).toContain('下一步为选填，未填写也可直接保存')
  expect(hint.text()).not.toContain('60 分')
  expect(hint.text()).toContain('客户长期笔记')

  // Historical READ_ONLY interaction card collapses and never displays the active-only optional next-step hint strip.
  const historical = mount(AgentUIInteractionBlock, { props: { block: makeBlock('READ_ONLY') } })
  expect(historical.find('[data-activity-optional-next-step-hint]').exists()).toBe(false)
})

it('allows clearing next_action to blank in an edit_confirmation form', async () => {
  const block = InteractionBlockSchema.parse({
    id: 'b_edit_blank_next',
    type: 'interaction',
    interaction_id: 'ix_edit_blank_next',
    interaction_type: 'form',
    business_action: 'edit_confirmation',
    state: 'ACTIVE',
    prompt: '修改活动内容',
    allow_cancel: true,
    fields: [
      { key: 'next_action', label: '下一步', field_type: 'text', required: false, default_value: '周三发报价', min_length: 0, max_length: 500 },
      { key: 'customer_commitment', label: '客户承诺', field_type: 'text', required: false, default_value: '下周回复', min_length: 0, max_length: 500 },
    ],
    submit_label: '提交',
    submit_action_id: 'act_edit_blank',
  })
  const wrapper = mount(AgentUIInteractionBlock, { props: { block } })
  const [nextActionInput] = wrapper.findAll('input')
  await nextActionInput?.setValue('')
  await wrapper.findAll('button').find(button => button.text() === '提交')?.trigger('click')

  expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  expect(wrapper.emitted('submit')).toEqual([['act_edit_blank', { next_action: '', customer_commitment: '下周回复' }]])
})

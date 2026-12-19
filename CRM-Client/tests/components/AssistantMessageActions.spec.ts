import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import AssistantMessageActions from '@/components/sales-assistant/AssistantMessageActions.vue'
import type { AgentUIAction, AgentUIBlock, AgentUIEnvelope } from '@/schemas/agent-contracts'

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))
vi.mock('vue-sonner', () => ({ toast }))

// The menu is replaced by plain buttons so the entry's reanswer modes can be selected without pointer events.
const passthrough = (name: string) => defineComponent({ name, setup: (_, { slots }) => () => h('div', slots.default?.()) })
const menuItem = defineComponent({
  name: 'DropdownMenuItem',
  emits: ['select'],
  setup: (_, { slots, emit }) => () => h('button', { type: 'button', 'data-menu-stub': '', onClick: () => emit('select') }, slots.default?.()),
})
const stubs = {
  DropdownMenu: passthrough('DropdownMenu'),
  DropdownMenuTrigger: passthrough('DropdownMenuTrigger'),
  DropdownMenuContent: passthrough('DropdownMenuContent'),
  DropdownMenuItem: menuItem,
}

const reanswers: AgentUIAction[] = [
  { type: 'reanswer', action_id: 'reanswer:again', label: '换个说法', mode: 'again' },
  { type: 'reanswer', action_id: 'reanswer:detailed', label: '更详细', mode: 'detailed' },
]

const envelope = (blocks: AgentUIBlock[]): AgentUIEnvelope => ({
  schema_version: 'crm.agent.ui.v1',
  message_id: 1,
  turn_id: 'acm_a',
  role: 'assistant',
  state: 'final',
  suggested_actions: reanswers,
  metadata: { display: 'MESSAGE', route: 'QUERY' },
  blocks,
})

const process: AgentUIBlock = {
  id: 'b_process',
  type: 'process',
  title: '查了什么',
  items: [{ key: 'query', title: '查询回款记录', status: 'COMPLETED', description: '过程说明不应被复制' }],
}
const answer: AgentUIEnvelope = envelope([
  process,
  { id: 'b_text', type: 'text', format: 'markdown', text: '本月回款率 **62%**。' },
  {
    id: 'b_metrics',
    type: 'metric_group',
    metrics: [
      { key: 'rate', label: '回款率', value: { kind: 'number', value: 62, display: '62%' } },
      { key: 'customers', label: '客户数', value: { kind: 'number', value: 3 } },
    ],
  },
  {
    id: 'b_table',
    type: 'table',
    columns: [{ key: 'customer', label: '客户', align: 'left' }, { key: 'amount', label: '金额', align: 'right' }],
    rows: [
      {
        id: 'r_1',
        cells: [
          { column_key: 'customer', value: { kind: 'text', value: '睿狐科技' } },
          { column_key: 'amount', value: { kind: 'money', value: 1200, display: '¥1,200.00' } },
        ],
      },
      { id: 'r_2', cells: [{ column_key: 'customer', value: { kind: 'text', value: 'A|B 公司' } }] },
    ],
  },
  {
    id: 'b_list',
    type: 'entity_list',
    entity_type: 'customer',
    total: 2,
    items: [
      { entity_ref: { ref_id: 'eref_c1', resource: 'customer', public_id: 'cus_1', display_name: '睿狐科技' } },
      { entity_ref: { ref_id: 'eref_c2', resource: 'customer', public_id: 'cus_2', display_name: '云杉科技' } },
    ],
  },
  { id: 'b_notice', type: 'notice', tone: 'info', title: '结果待核对', text: '请先刷新查看。' },
])

const ANSWER_MARKDOWN = [
  '本月回款率 **62%**。',
  '回款率：62%\n客户数：3',
  '| 客户 | 金额 |\n| --- | --- |\n| 睿狐科技 | ¥1,200.00 |\n| A\\|B 公司 |  |',
  '- 睿狐科技\n- 云杉科技',
  '结果待核对\n请先刷新查看。',
].join('\n\n')

const writeText = vi.fn()
let wrapper: VueWrapper | undefined

const mountActions = async (ui: AgentUIEnvelope, busy = false): Promise<VueWrapper> => {
  wrapper = mount(AssistantMessageActions, {
    props: { entry: { ui }, busy },
    global: { stubs },
  })
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
})
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
})

describe('AssistantMessageActions', () => {
  it('offers 有用 · 没用 · 复制 · 重新回答 · 编辑重问 · 这一轮的记录 with the entry\'s reanswer modes in the menu', async () => {
    const mounted = await mountActions(answer)

    expect(mounted.findAll('button').map((button) => button.text())).toEqual(['有用', '没用', '复制', '重新回答', '换个说法', '更详细', '编辑重问', '这一轮的记录'])
    expect(mounted.get('[data-assistant-feedback="useful"]').text()).toBe('有用')
    expect(mounted.get('[data-assistant-feedback="not_useful"]').text()).toBe('没用')
    expect(mounted.get('[data-assistant-copy]').text()).toBe('复制')
    expect(mounted.get('[data-assistant-open-trace]').text()).toBe('这一轮的记录')
  })

  it('hands feedback, reanswer, edit-reask and open-trace back to the host', async () => {
    const mounted = await mountActions(answer)

    await mounted.get('[data-assistant-feedback="useful"]').trigger('click')
    await mounted.get('[data-assistant-feedback="not_useful"]').trigger('click')
    await mounted.get('[data-assistant-edit-reask]').trigger('click')
    await mounted.get('[data-assistant-open-trace]').trigger('click')
    await mounted.findAll('[data-menu-stub]')[1]?.trigger('click')

    expect(mounted.emitted('feedback')).toEqual([['useful'], ['not_useful']])
    expect(mounted.emitted('edit-reask')).toEqual([[]])
    expect(mounted.emitted('open-trace')).toEqual([[]])
    expect(mounted.emitted('reanswer')).toEqual([['reanswer:detailed']])
  })

  it('copies the answer text, metrics, table and record list as markdown and leaves the process block out', async () => {
    const mounted = await mountActions(answer)

    await mounted.get('[data-assistant-copy]').trigger('click')
    await flushPromises()

    expect(writeText).toHaveBeenCalledOnce()
    expect(writeText).toHaveBeenCalledWith(ANSWER_MARKDOWN)
    expect(toast.success).toHaveBeenCalledWith('已复制回答')
  })

  it('disables every action while the host is busy', async () => {
    const mounted = await mountActions(answer)
    await mounted.setProps({ busy: true })

    // The real menu is closed while busy and its trigger is disabled; only the row buttons are on screen.
    expect(mounted.findAll('button:not([data-menu-stub])').every((button) => button.attributes('disabled') !== undefined)).toBe(true)
  })

  it('keeps 复制 disabled when the answer has nothing to copy besides its process block', async () => {
    const mounted = await mountActions(envelope([process]))

    expect(mounted.get('[data-assistant-copy]').attributes('disabled')).toBeDefined()
    expect(mounted.get('[data-assistant-feedback="useful"]').attributes('disabled')).toBeUndefined()
  })
})

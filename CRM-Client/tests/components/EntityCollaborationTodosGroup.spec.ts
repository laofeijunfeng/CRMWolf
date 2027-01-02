/**
 * 线索详情里的「协作待办」卡（电脑端）：1 行 = 1 条，先看两条；勾选即完成；已收口的收在底部；取不到时写明并可重试。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import type { FollowUpTaskItem } from '@/api/followUpTask'

const api = vi.hoisted(() => ({ list: vi.fn(), transition: vi.fn(), createCollaborationTodo: vi.fn() }))
vi.mock('@/api/followUpTask', async (importOriginal) => ({
  ...await importOriginal<Record<string, unknown>>(),
  followUpTaskApi: api,
}))
vi.mock('vue-sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }))

import EntityCollaborationTodosGroup from '@/components/todo/EntityCollaborationTodosGroup.vue'

const todo = (id: number, overrides: Partial<FollowUpTaskItem> = {}): FollowUpTaskItem => ({
  id: String(id),
  public_id: `fut_${id}`,
  customer: null,
  owner_id: '7',
  owner_info: { id: '7', name: '周宁' },
  creator_id: '7',
  title: `待办 ${id}`,
  status: 'OPEN',
  due_at: '2099-01-01T10:00:00Z',
  can_operate: true,
  ...overrides,
})

const mounted: VueWrapper[] = []
const mountGroup = async (items: FollowUpTaskItem[]): Promise<VueWrapper> => {
  api.list.mockResolvedValue({ items, total: items.length })
  const wrapper = mount(EntityCollaborationTodosGroup, {
    props: { entityType: 'LEAD', entityId: 'LEAD-001', entityLabel: '星河科技' },
    global: { stubs: { CollaborationTodoCreateDialog: true, AssigneePicker: true } },
  })
  mounted.push(wrapper)
  await flushPromises()
  return wrapper
}
const rowTitles = (wrapper: VueWrapper): string[] => wrapper.findAll('.rec__name').map((name) => name.text())
const button = (wrapper: VueWrapper, text: string): ReturnType<VueWrapper['get']> => {
  const found = wrapper.findAll('button').find((item) => item.text() === text)
  if (found === undefined) throw new Error(`没有「${text}」按钮：${wrapper.text()}`)
  return found
}

describe('EntityCollaborationTodosGroup desktop card', () => {
  beforeEach(() => {
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: false, media: query, onchange: null,
      addListener: vi.fn(), removeListener: vi.fn(),
      addEventListener: vi.fn(), removeEventListener: vi.fn(), dispatchEvent: vi.fn(),
    }))
  })

  afterEach(() => {
    while (mounted.length > 0) mounted.pop()?.unmount()
    vi.clearAllMocks()
    vi.unstubAllGlobals()
  })

  it('shows two rows, expands the rest in place, and ticking one completes it', async () => {
    const wrapper = await mountGroup([todo(1), todo(2), todo(3)])
    expect(rowTitles(wrapper)).toEqual(['待办 1', '待办 2'])

    await button(wrapper, '展开其余 1 条待办').trigger('click')
    expect(rowTitles(wrapper)).toEqual(['待办 1', '待办 2', '待办 3'])

    api.transition.mockResolvedValue({ executed: true })
    await wrapper.get('[data-testid="entity-todo-check-fut_2"]').trigger('click')
    await flushPromises()
    expect(api.transition.mock.calls).toEqual([['fut_2', { action: 'complete', reason: 'detail_sheet_checkbox_complete' }]])
    expect(wrapper.emitted('changed')).toHaveLength(1)
  })

  it('is one compact line without any todo and keeps 新建待办', async () => {
    const wrapper = await mountGroup([])
    expect(wrapper.text()).toContain('还没有协作待办')
    expect(rowTitles(wrapper)).toEqual([])

    await button(wrapper, '新建待办').trigger('click')
    expect(wrapper.find('[data-testid="entity-todo-inline-form"]').exists()).toBe(true)
  })

  it('keeps finished ones behind 展开已收口待办 and says nothing is open', async () => {
    const wrapper = await mountGroup([todo(1, { status: 'COMPLETED' })])
    expect(wrapper.text()).toContain('没有未完成的待办')
    expect(rowTitles(wrapper)).toEqual([])

    await button(wrapper, '展开已收口待办（1）').trigger('click')
    expect(rowTitles(wrapper)).toEqual(['待办 1'])
    expect(wrapper.get('[data-testid="entity-todo-check-fut_1"]').attributes('disabled')).toBeDefined()
  })

  it('says the list failed to load instead of looking empty, and retries', async () => {
    api.list.mockRejectedValueOnce(new Error('network'))
    const wrapper = mount(EntityCollaborationTodosGroup, {
      props: { entityType: 'LEAD', entityId: 'LEAD-001' },
      global: { stubs: { CollaborationTodoCreateDialog: true, AssigneePicker: true } },
    })
    mounted.push(wrapper)
    await flushPromises()
    expect(wrapper.text()).toContain('加载失败')
    expect(wrapper.text()).not.toContain('还没有协作待办')

    api.list.mockResolvedValue({ items: [todo(1)], total: 1 })
    await wrapper.get('[aria-label="重试加载协作待办"]').trigger('click')
    await flushPromises()
    expect(rowTitles(wrapper)).toEqual(['待办 1'])
  })
})

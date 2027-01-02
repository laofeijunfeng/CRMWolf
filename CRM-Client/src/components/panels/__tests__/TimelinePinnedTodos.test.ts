import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { FollowUpTaskItem, FollowUpTaskListResponse } from '@/api/followUpTask'

const { listTodos, getDetail, toastInfo } = vi.hoisted(() => ({
  listTodos: vi.fn(),
  getDetail: vi.fn(),
  toastInfo: vi.fn(),
}))

vi.mock('@/api/followUpTask', () => ({
  followUpTaskApi: { list: listTodos, getDetail, transition: vi.fn() },
}))
vi.mock('vue-sonner', () => ({ toast: { info: toastInfo, success: vi.fn(), error: vi.fn() } }))

import TimelinePinnedTodos from '@/components/panels/TimelinePinnedTodos.vue'

const todo = (id: number, overrides: Partial<FollowUpTaskItem> = {}): FollowUpTaskItem => ({
  id: String(id),
  public_id: `fut_${id}`,
  customer: null,
  owner_id: '1',
  creator_id: '1',
  title: `待办 ${id}`,
  business_type: 'CUSTOMER_FOLLOW_UP',
  business_type_label: '客户跟进',
  status: 'OPEN',
  due_at: '2027-02-01T18:00:00',
  due_at_granularity: 'DATETIME',
  ...overrides,
})

const todos = (from: number, to: number): FollowUpTaskItem[] =>
  Array.from({ length: to - from + 1 }, (_, index) => todo(from + index))

const page = (
  items: FollowUpTaskItem[],
  total: number,
  buckets: Partial<FollowUpTaskListResponse> = {},
): Partial<FollowUpTaskListResponse> => ({ items, total, overdue_count: 0, due_today_count: 0, ...buckets })

const mountTodos = async (): Promise<VueWrapper> => {
  const wrapper = mount(TimelinePinnedTodos, {
    props: { customerId: 'cus_1' },
    attachTo: document.body,
    global: { stubs: { CollaborationTodoCreateDialog: true } },
  })
  await flushPromises()
  return wrapper
}

const testId = (id: string): string => `[data-testid="${id}"]`
const locate = async (wrapper: VueWrapper, publicId: string): Promise<void> => {
  await (wrapper.vm as unknown as { locateTodo: (id: string) => Promise<void> }).locateTodo(publicId)
  await flushPromises()
}

describe('TimelinePinnedTodos (CRM-338)', () => {
  let wrapper: VueWrapper

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(2027, 0, 2, 14, 0, 0) })
    listTodos.mockReset()
    getDetail.mockReset()
    toastInfo.mockReset()
    Element.prototype.scrollIntoView = vi.fn()
  })

  afterEach(() => {
    wrapper.unmount()
    vi.useRealTimers()
  })

  it('labels a day-level deadline as due today, matching the header counts', async () => {
    listTodos.mockResolvedValue(page([
      todo(1, { due_at: '2027-01-02T00:00:00', due_at_granularity: 'DATE' }),
      todo(2, { due_at: '2027-01-01T00:00:00', due_at_granularity: 'DATE' }),
    ], 2, { overdue_count: 1, due_today_count: 1 }))
    wrapper = await mountTodos()
    await wrapper.get(testId('timeline-pinned-todos-header')).trigger('click')

    expect(wrapper.get(testId('timeline-pinned-todos-overdue-badge')).text()).toContain('1')
    expect(wrapper.get(testId('timeline-pinned-todos-today-badge')).text()).toContain('1')
    expect(wrapper.get(testId('timeline-pinned-todo-row-fut_1')).text()).toContain('今日')
    expect(wrapper.get(testId('timeline-pinned-todo-row-fut_1')).text()).not.toContain('逾期')
    expect(wrapper.get(testId('timeline-pinned-todo-row-fut_2')).text()).toContain('逾期 1 天')
  })

  it('reports the full total beyond the first page and only breaks it down once every row is loaded', async () => {
    listTodos.mockResolvedValueOnce(page(todos(1, 30), 45, { overdue_count: 7 }))
    wrapper = await mountTodos()

    expect(wrapper.get(testId('timeline-pinned-todos-open-badge')).text()).toContain('45')
    expect(wrapper.get(testId('timeline-pinned-todos-overdue-badge')).text()).toContain('7')
    expect(wrapper.find(testId('timeline-pinned-todos-breakdown')).exists()).toBe(false)

    await wrapper.get(testId('timeline-pinned-todos-header')).trigger('click')
    const collaboration = { business_type: 'PRESALES_SUPPORT', business_type_label: '售前支持' }
    listTodos.mockResolvedValueOnce(page(
      todos(31, 45).map((item) => ({ ...item, ...collaboration })),
      45,
      { overdue_count: 7 },
    ))
    await wrapper.get(testId('timeline-pinned-todos-load-more')).trigger('click')
    await flushPromises()

    expect(listTodos).toHaveBeenLastCalledWith(expect.objectContaining({ skip: 30 }))
    expect(wrapper.findAll('li')).toHaveLength(45)
    expect(wrapper.find(testId('timeline-pinned-todos-load-more')).exists()).toBe(false)
    expect(wrapper.get(testId('timeline-pinned-todos-breakdown')).text()).toContain('含客户跟进 30、售前支持 15')
  })

  it('does not repeat the total as a breakdown when every todo is of the same type', async () => {
    listTodos.mockResolvedValue(page(todos(1, 3), 3))
    wrapper = await mountTodos()

    expect(wrapper.get(testId('timeline-pinned-todos-open-badge')).text()).toContain('3')
    expect(wrapper.find(testId('timeline-pinned-todos-breakdown')).exists()).toBe(false)
  })

  it('loads further pages to locate a todo and says so when it is no longer open', async () => {
    listTodos.mockResolvedValueOnce(page(todos(1, 30), 31))
    listTodos.mockResolvedValueOnce(page(todos(31, 31), 31))
    wrapper = await mountTodos()

    await locate(wrapper, 'fut_31')
    expect(wrapper.get(testId('timeline-pinned-todo-row-fut_31')).classes()).toContain('bg-brand/10')
    expect(toastInfo).not.toHaveBeenCalled()

    getDetail.mockResolvedValueOnce(todo(99, { status: 'COMPLETED' }))
    await locate(wrapper, 'fut_99')
    expect(wrapper.find(testId('timeline-pinned-todo-row-fut_99')).exists()).toBe(false)
    expect(toastInfo).toHaveBeenCalledOnce()
  })

  it('keeps 加载更多 usable when the list refreshes while a page is still loading', async () => {
    listTodos.mockResolvedValueOnce(page(todos(1, 30), 45))
    wrapper = await mountTodos()
    await wrapper.get(testId('timeline-pinned-todos-header')).trigger('click')

    let resolveStalePage: (value: unknown) => void = () => undefined
    listTodos.mockReturnValueOnce(new Promise((resolve) => { resolveStalePage = resolve }))
    await wrapper.get(testId('timeline-pinned-todos-load-more')).trigger('click')

    listTodos.mockResolvedValueOnce(page(todos(2, 31), 44))
    await (wrapper.vm as unknown as { refresh: () => Promise<void> }).refresh()
    resolveStalePage(page(todos(31, 45), 45))
    await flushPromises()

    expect(wrapper.findAll('li')).toHaveLength(30)
    expect(wrapper.get(testId('timeline-pinned-todos-open-badge')).text()).toContain('44')
    expect(wrapper.get(testId('timeline-pinned-todos-load-more')).attributes('disabled')).toBeUndefined()
  })
})

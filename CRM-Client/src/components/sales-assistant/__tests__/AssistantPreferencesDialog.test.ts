import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { AmbiguityTerm, AssistantPreferenceView, ConventionView } from '@/schemas/assistantSettings'
import type { MetricRequestView } from '@/schemas/assistantMetricRequest'

const apiMocks = vi.hoisted(() => ({
  getPreferences: vi.fn(),
  savePreferences: vi.fn(),
  listAmbiguityTerms: vi.fn(),
  listConventions: vi.fn(),
  createConvention: vi.fn(),
  updateConvention: vi.fn(),
  publishConvention: vi.fn(),
  setConventionEnabled: vi.fn(),
  deleteConvention: vi.fn(),
  listMyMetricRequests: vi.fn(),
}))
const confirmDelete = vi.hoisted(() => vi.fn())
const confirmDiscardChanges = vi.hoisted(() => vi.fn())
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))

vi.mock('@/api/assistantSettings', () => ({ assistantSettingsApi: apiMocks }))
vi.mock('@/api/assistantMetricRequests', () => ({ listMyMetricRequests: apiMocks.listMyMetricRequests }))
vi.mock('@/utils/confirmDialog', () => ({ confirmDelete, confirmDiscardChanges }))
vi.mock('vue-sonner', () => ({ toast }))

import AssistantPreferencesDialog from '../AssistantPreferencesDialog.vue'

const TERMS: AmbiguityTerm[] = [{
  key: 'performance',
  term: '业绩',
  candidates: [
    { value: 'signed', label: '有效合同签约额', definition: '已签合同金额' },
    { value: 'amount', label: '合同金额', definition: '合同总金额' }
  ]
}]

const PREFERENCE_VIEW: AssistantPreferenceView = {
  role_text: '华东区销售，负责 12 家客户',
  answer_style_text: '',
  default_meanings: [{ ambiguity_key: 'performance', value: 'signed', term: '业绩', label: '有效合同签约额' }],
  feedback_sharing: 'never',
  updated_at: '2026-12-18T09:30:00'
}

const convention = (overrides: Partial<ConventionView> = {}): ConventionView => ({
  public_id: 'atc_1',
  kind: 'guidance',
  title: '回答先给结论',
  body: '先给结论，再给依据。',
  draft_body: null,
  status: 'published',
  enabled: true,
  version: 2,
  published_at: '2026-12-01T08:00:00',
  last_modified_time: '2026-12-01T08:00:00',
  ...overrides
})

const draftConvention = (overrides: Partial<ConventionView> = {}): ConventionView => convention({
  status: 'draft', enabled: false, version: 1, published_at: null, ...overrides
})

const httpError = (status: number, detail?: string): Error => Object.assign(new Error(`Request failed with status code ${status}`), {
  isAxiosError: true,
  response: { status, data: detail === undefined ? {} : { detail } }
})

let wrapper: VueWrapper | undefined

const mountDialog = async (canManageConventions: boolean): Promise<VueWrapper> => {
  wrapper?.unmount()
  wrapper = mount(AssistantPreferencesDialog, { props: { open: true, canManageConventions }, attachTo: document.body })
  await flushPromises()
  return wrapper
}

const conventionsSection = (): HTMLElement => {
  const heading = Array.from(document.body.querySelectorAll('h3')).find(node => node.textContent?.trim() === '团队约定')
  if (heading === undefined) throw new Error('conventions card not rendered')
  const section = heading.closest('section')
  if (section === null) throw new Error('conventions card not rendered')
  return section
}

const buttonsWithText = (label: string, scope: ParentNode): HTMLButtonElement[] => Array.from(scope.querySelectorAll<HTMLButtonElement>('button'))
  .filter(candidate => candidate.textContent?.trim() === label)

const getButtonByText = (label: string, scope: ParentNode = document.body): HTMLButtonElement => {
  const button = buttonsWithText(label, scope)[0]
  if (button === undefined) throw new Error(`button not rendered: ${label}`)
  return button
}

const clickButton = async (label: string, scope?: ParentNode): Promise<void> => {
  await new DOMWrapper(getButtonByText(label, scope)).trigger('click')
  await flushPromises()
}

const metricRequestsSection = (): HTMLElement => {
  const heading = Array.from(document.body.querySelectorAll('h3')).find(node => node.textContent?.trim() === '我的口径申请')
  const section = heading?.closest('section')
  if (section === undefined || section === null) throw new Error('metric requests card not rendered')
  return section
}

const metricRequest = (overrides: Partial<MetricRequestView> = {}): MetricRequestView => ({
  public_id: 'amr_1',
  title: '大合同占比',
  definition_text: '合同 · 大合同占比 · 合同金额 ≥ ¥100万',
  resource: 'contract',
  status: 'PENDING',
  threshold_field: 'total_amount',
  threshold_value: '≥ 1000000',
  admin_note: null,
  created_time: '2026-12-20T08:00:00Z',
  updated_time: '2026-12-20T08:00:00Z',
  ...overrides
})

/** 字段标签在必填时带一个星号，按去掉星号后的文字找。 */
const getFieldByLabel = (label: string): HTMLElement => {
  const caption = Array.from(document.body.querySelectorAll('label'))
    .find(candidate => (candidate.textContent ?? '').replace('*', '').trim() === label)
  if (caption === undefined) throw new Error(`label not rendered: ${label}`)
  const field = document.getElementById(caption.htmlFor)
  if (field === null) throw new Error(`field not rendered: ${label}`)
  return field
}

const setField = async (label: string, value: string): Promise<void> => {
  await new DOMWrapper(getFieldByLabel(label)).setValue(value)
}

const conventionRow = (title: string): HTMLLIElement => {
  const row = Array.from(conventionsSection().querySelectorAll<HTMLLIElement>('li'))
    .find(candidate => candidate.querySelector('button span')?.textContent?.trim() === title)
  if (row === undefined) throw new Error(`convention row not rendered: ${title}`)
  return row
}

const metaTexts = (): string[] => Array.from(document.body.querySelectorAll('[data-convention-meta]'))
  .map(node => node.textContent?.trim() ?? '')

const badgeLabels = (): string[] => Array.from(document.body.querySelectorAll('[role="status"]'))
  .map(node => node.getAttribute('aria-label') ?? '')

const alertTexts = (): string[] => Array.from(document.body.querySelectorAll('[role="alert"]'))
  .map(node => node.textContent?.trim() ?? '')

const requestClose = async (): Promise<void> => {
  const mounted = wrapper
  if (mounted === undefined) throw new Error('dialog not mounted')
  const dialogVm = mounted.findComponent({ name: 'Dialog' }).vm as { $emit: (event: string, value: boolean) => void }
  dialogVm.$emit('update:open', false)
  await flushPromises()
}

beforeEach(() => {
  vi.clearAllMocks()
  apiMocks.getPreferences.mockResolvedValue(PREFERENCE_VIEW)
  apiMocks.savePreferences.mockResolvedValue(PREFERENCE_VIEW)
  apiMocks.listAmbiguityTerms.mockResolvedValue(TERMS)
  apiMocks.listConventions.mockResolvedValue([])
  apiMocks.listMyMetricRequests.mockResolvedValue([])
})

afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  document.body.innerHTML = ''
})

describe('AssistantPreferencesDialog · 我的偏好', () => {
  it('loads the saved preferences and shows a default meaning as one sentence', async () => {
    await mountDialog(false)

    expect(apiMocks.getPreferences).toHaveBeenCalledOnce()
    expect(apiMocks.listAmbiguityTerms).toHaveBeenCalledOnce()
    expect((getFieldByLabel('我的角色和负责范围') as HTMLTextAreaElement).value).toBe('华东区销售，负责 12 家客户')
    expect(getFieldByLabel('希望回答怎么写').getAttribute('placeholder')).toBe('例如：先给结论，尽量短')

    const caption = Array.from(document.body.querySelectorAll('span'))
      .find(node => node.textContent?.trim() === '常用说法的默认含义')
    if (caption === undefined) throw new Error('default meaning caption not rendered')
    const group = document.body.querySelector(`[aria-labelledby="${caption.id}"]`)
    expect(group?.textContent?.replace(/\s+/g, '')).toContain('我说业绩时，默认指有效合同签约额')

    expect(getFieldByLabel('点「没用」时是否把这段对话用于改进').textContent?.trim()).toBe('不分享')
  })

  it('says there is nothing to set up while no ambiguous term is registered', async () => {
    apiMocks.listAmbiguityTerms.mockResolvedValue([])
    apiMocks.getPreferences.mockResolvedValue({ ...PREFERENCE_VIEW, default_meanings: [] })

    await mountDialog(false)

    expect(document.body.textContent).toContain('暂时没有可设置的说法')
    expect(document.body.querySelector('[aria-label="添加一条默认含义"]')).toBeNull()
  })

  it('saves the whole preference set through PUT, toasts and reports the change', async () => {
    apiMocks.savePreferences.mockResolvedValue({ ...PREFERENCE_VIEW, role_text: '华东区销售' })
    const mounted = await mountDialog(false)

    await setField('我的角色和负责范围', ' 华东区销售 ')
    await clickButton('保存')

    expect(apiMocks.savePreferences).toHaveBeenCalledWith({
      role_text: '华东区销售',
      answer_style_text: '',
      default_meanings: [{ ambiguity_key: 'performance', value: 'signed' }],
      feedback_sharing: 'never'
    })
    expect(toast.success).toHaveBeenCalledWith('偏好已保存')
    expect(mounted.emitted('changed')).toEqual([[]])
    expect((getFieldByLabel('我的角色和负责范围') as HTMLTextAreaElement).value).toBe('华东区销售')
  })

  it('shows the server explanation inline when the save is rejected', async () => {
    apiMocks.savePreferences.mockRejectedValue(httpError(422, '「业绩」的默认含义里有未登记的选项'))
    const mounted = await mountDialog(false)

    await clickButton('保存')

    expect(alertTexts()).toContain('「业绩」的默认含义里有未登记的选项')
    expect(mounted.emitted('changed')).toBeUndefined()
  })

  it('drops a removed default meaning from the saved set', async () => {
    await mountDialog(false)
    const removeButton = document.body.querySelector<HTMLButtonElement>('[aria-label="删除第 1 条默认含义"]')
    if (removeButton === null) throw new Error('remove button not rendered')

    await new DOMWrapper(removeButton).trigger('click')
    await clickButton('保存')

    expect(apiMocks.savePreferences).toHaveBeenCalledWith(expect.objectContaining({ default_meanings: [] }))
  })

  it('closes an untouched dialog directly and guards unsaved edits with a discard confirmation', async () => {
    confirmDiscardChanges.mockResolvedValue(false)
    const untouched = await mountDialog(false)
    await requestClose()
    expect(confirmDiscardChanges).not.toHaveBeenCalled()
    expect(untouched.emitted('update:open')).toEqual([[false]])

    const edited = await mountDialog(false)
    await setField('希望回答怎么写', '先给结论')
    await requestClose()
    expect(confirmDiscardChanges).toHaveBeenCalledWith('close')
    expect(edited.emitted('update:open')).toBeUndefined()

    confirmDiscardChanges.mockResolvedValue(true)
    await requestClose()
    expect(edited.emitted('update:open')).toEqual([[false]])
  })
})

describe('AssistantPreferencesDialog · 团队约定', () => {
  it('lets a member read a published convention without any write control', async () => {
    apiMocks.listConventions.mockResolvedValue([convention()])

    await mountDialog(false)

    expect(conventionsSection().textContent).toContain('管理员维护，全团队生效')
    expect(conventionsSection().textContent).not.toContain('先给结论，再给依据。')
    for (const label of ['新建', '编辑', '发布', '关闭', '启用', '删除']) {
      expect(buttonsWithText(label, conventionsSection())).toHaveLength(0)
    }

    await clickButton('回答先给结论')
    expect(conventionsSection().textContent).toContain('先给结论，再给依据。')
  })

  it('names the status and meta line of every convention state', async () => {
    apiMocks.listConventions.mockResolvedValue([
      convention({ public_id: 'atc_1', title: '回答先给结论' }),
      draftConvention({ public_id: 'atc_2', title: '还没发布的约定' }),
      convention({ public_id: 'atc_3', title: '改过没发布的约定', draft_body: '改过的正文' }),
      convention({ public_id: 'atc_4', title: '已停用的约定', enabled: false }),
      convention({
        public_id: 'atc_5', title: '报价口径', kind: 'knowledge', status: 'disabled', enabled: false, published_at: '2026-11-20T08:00:00'
      })
    ])

    await mountDialog(false)

    expect(metaTexts()).toEqual([
      '指导 · 管理员 12-01 发布',
      '指导 · 还没发布',
      '指导 · 有未发布的修改',
      '指导 · 已关闭'
    ])
    expect(badgeLabels()).toEqual(['生效中', '草稿', '生效中', '已关闭'])

    await new DOMWrapper(getButtonByText('知识')).trigger('mousedown', { button: 0 })
    await flushPromises()

    expect(metaTexts()).toEqual(['知识 · 已关闭'])
    expect(badgeLabels()).toEqual(['已关闭'])
  })

  it('lets an admin draft a convention under the active tab and publish it from the list', async () => {
    apiMocks.createConvention.mockResolvedValue(draftConvention({ public_id: 'atc_9', kind: 'knowledge', title: '报价口径' }))
    apiMocks.publishConvention.mockResolvedValue(convention({ public_id: 'atc_9', kind: 'knowledge', title: '报价口径' }))
    const mounted = await mountDialog(true)

    await new DOMWrapper(getButtonByText('知识')).trigger('mousedown', { button: 0 })
    await flushPromises()
    await clickButton('新建')
    await setField('标题', '报价口径')
    await setField('正文', '按标准报价')
    await clickButton('保存草稿')

    expect(apiMocks.createConvention).toHaveBeenCalledWith({ kind: 'knowledge', title: '报价口径', body: '按标准报价' })
    expect(buttonsWithText('保存草稿', document.body)).toHaveLength(0)
    expect(metaTexts()).toEqual(['知识 · 还没发布'])
    expect(badgeLabels()).toEqual(['草稿'])
    expect(toast.success).toHaveBeenCalledWith('草稿已保存')

    await clickButton('发布', conventionRow('报价口径'))

    expect(apiMocks.publishConvention).toHaveBeenCalledWith('atc_9', 1)
    expect(badgeLabels()).toEqual(['生效中'])
    expect(mounted.emitted('changed')).toHaveLength(2)
  })

  it('publishes straight from the editor and keeps the draft when the limit rejects it', async () => {
    apiMocks.createConvention.mockResolvedValue(draftConvention())
    apiMocks.publishConvention.mockRejectedValue(httpError(422, '生效中的指导合计已超过 3 万字'))
    const mounted = await mountDialog(true)

    await clickButton('新建')
    // The editor is created by this click; focus follows once it is on screen.
    expect(document.activeElement).toBe(getFieldByLabel('标题'))
    await setField('标题', '回答先给结论')
    await setField('正文', '先给结论，再给依据。')
    await clickButton('发布')

    expect(apiMocks.createConvention).toHaveBeenCalledOnce()
    expect(apiMocks.publishConvention).toHaveBeenCalledWith('atc_1', 1)
    expect(alertTexts().join('|')).toContain('生效中的指导合计已超过 3 万字')
    expect(document.activeElement?.textContent?.trim()).toBe('生效中的指导合计已超过 3 万字')
    expect(badgeLabels()).toEqual(['草稿'])
    expect(mounted.emitted('changed')).toHaveLength(1)
    expect((getFieldByLabel('正文') as HTMLTextAreaElement).value).toBe('先给结论，再给依据。')

    // 再次发布沿用已保存的草稿，不会重复新建。
    apiMocks.publishConvention.mockResolvedValue(convention())
    await clickButton('发布')

    expect(apiMocks.createConvention).toHaveBeenCalledOnce()
    expect(apiMocks.publishConvention).toHaveBeenCalledTimes(2)
    expect(badgeLabels()).toEqual(['生效中'])
  })

  it('edits a convention from its unpublished draft and only submits the changed fields', async () => {
    apiMocks.listConventions.mockResolvedValue([convention({ draft_body: '改过的正文' })])
    apiMocks.updateConvention.mockResolvedValue(convention({ title: '回答先给结论，再给依据', version: 3 }))
    await mountDialog(true)

    await clickButton('编辑', conventionRow('回答先给结论'))
    expect(document.activeElement).toBe(getFieldByLabel('标题'))
    expect((getFieldByLabel('正文') as HTMLTextAreaElement).value).toBe('改过的正文')
    await setField('标题', '回答先给结论，再给依据')
    await clickButton('保存草稿')

    expect(apiMocks.updateConvention).toHaveBeenCalledWith('atc_1', {
      title: '回答先给结论，再给依据',
      expected_version: 2
    })
  })

  it('retires, re-enables and deletes conventions, asking before the delete', async () => {
    const items = [
      convention({ public_id: 'atc_1', title: '生效中的约定' }),
      convention({ public_id: 'atc_2', title: '已停用的约定', enabled: false, version: 5 })
    ]
    apiMocks.listConventions.mockResolvedValue(items)
    apiMocks.setConventionEnabled.mockImplementation(async (publicId: string, input: { enabled: boolean }) => {
      const current = items.find(item => item.public_id === publicId) ?? convention()
      return { ...current, enabled: input.enabled }
    })
    apiMocks.deleteConvention.mockResolvedValue(undefined)
    confirmDelete.mockResolvedValue(false)
    const mounted = await mountDialog(true)

    await clickButton('关闭', conventionRow('生效中的约定'))
    expect(apiMocks.setConventionEnabled).toHaveBeenCalledWith('atc_1', { enabled: false, expected_version: 2 })
    expect(badgeLabels()).toEqual(['已关闭', '已关闭'])

    await clickButton('启用', conventionRow('已停用的约定'))
    expect(apiMocks.setConventionEnabled).toHaveBeenLastCalledWith('atc_2', { enabled: true, expected_version: 5 })

    await clickButton('删除', conventionRow('生效中的约定'))
    expect(confirmDelete).toHaveBeenCalledWith('约定「生效中的约定」')
    expect(apiMocks.deleteConvention).not.toHaveBeenCalled()

    confirmDelete.mockResolvedValue(true)
    await clickButton('删除', conventionRow('生效中的约定'))

    expect(apiMocks.deleteConvention).toHaveBeenCalledWith('atc_1', 2)
    expect(() => conventionRow('生效中的约定')).toThrow()
    expect(conventionRow('已停用的约定')).toBeTruthy()
    expect(mounted.emitted('changed')).toHaveLength(3)
  })

  it('shows a skeleton while loading, an empty note when there is nothing, and a retry after a failure', async () => {
    // This project targets ES2020, so Promise.withResolvers is not available.
    apiMocks.listConventions.mockReturnValue(new Promise<ConventionView[]>(() => undefined))
    await mountDialog(false)
    expect(conventionsSection().querySelector('[aria-busy="true"][aria-label="正在加载团队约定"]')).not.toBeNull()

    apiMocks.listConventions.mockRejectedValueOnce(httpError(500))
    await mountDialog(false)
    expect(alertTexts().join('|')).toContain('团队约定加载失败')

    apiMocks.listConventions.mockResolvedValue([])
    await clickButton('重试')
    expect(conventionsSection().textContent).toContain('还没有团队约定')
  })

  it('offers the same retry when the preferences themselves cannot be loaded', async () => {
    apiMocks.getPreferences.mockRejectedValueOnce(httpError(500))
    await mountDialog(false)
    expect(alertTexts().join('|')).toContain('偏好加载失败')

    await clickButton('重试')
    expect(getFieldByLabel('我的角色和负责范围')).toBeTruthy()
  })
})

describe('AssistantPreferencesDialog · 我的口径申请', () => {
  it('lists the member\'s own requests with the caliber, the status and the reason the admin wrote', async () => {
    apiMocks.listMyMetricRequests.mockResolvedValue([
      metricRequest(),
      metricRequest({ public_id: 'amr_2', status: 'APPROVED', admin_note: '团队确认' }),
      metricRequest({ public_id: 'amr_3', status: 'REJECTED', admin_note: '门槛不清，请写明金额' }),
      metricRequest({ public_id: 'amr_4', status: 'RETIRED', admin_note: '门槛定错了' }),
    ])
    await mountDialog(false)

    const rows = Array.from(metricRequestsSection().querySelectorAll('li'))
    expect(rows.map(row => row.getAttribute('data-request-status'))).toEqual(['PENDING', 'APPROVED', 'REJECTED', 'RETIRED'])
    expect(rows[0]?.textContent).toContain('大合同占比')
    expect(rows[0]?.textContent).toContain('合同 · 大合同占比 · 合同金额 ≥ ¥100万')
    expect(rows[0]?.querySelector('[data-testid="metric-request-note"]')).toBeNull()
    expect(rows[1]?.querySelector('[data-testid="metric-request-note"]')?.textContent).toContain('处理备注：团队确认')
    expect(rows[2]?.querySelector('[data-testid="metric-request-note"]')?.textContent).toContain('未通过原因：门槛不清，请写明金额')
    expect(rows[3]?.querySelector('[data-testid="metric-request-note"]')?.textContent).toContain('停用原因：门槛定错了')
    // Status badges stay the only status roles, so the existing badge assertions keep their meaning.
    expect(metricRequestsSection().querySelectorAll('[role="status"]')).toHaveLength(4)
    expect(metricRequestsSection().textContent).toContain('这里只有你自己的')
  })

  it('says so when nothing was submitted, and offers a retry after a failed load', async () => {
    await mountDialog(false)
    expect(metricRequestsSection().querySelector('[data-testid="metric-requests-empty"]')?.textContent).toBe('还没有提交过口径申请')

    apiMocks.listMyMetricRequests.mockRejectedValueOnce(httpError(500))
    await mountDialog(false)
    expect(metricRequestsSection().textContent).toContain('口径申请加载失败')
    expect(metricRequestsSection().querySelector('[role="alert"]')).not.toBeNull()

    apiMocks.listMyMetricRequests.mockResolvedValue([metricRequest()])
    const retry = buttonsWithText('重试', metricRequestsSection())[0]
    if (retry === undefined) throw new Error('retry not rendered')
    await new DOMWrapper(retry).trigger('click')
    await flushPromises()
    expect(metricRequestsSection().querySelectorAll('li')).toHaveLength(1)
  })
})

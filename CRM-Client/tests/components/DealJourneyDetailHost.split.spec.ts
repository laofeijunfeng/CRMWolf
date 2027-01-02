/**
 * 独立旅程抽屉（layout="split"）：旅程是一级，留作左栏目录；六类单据都是二级，开在右栏（路径 旅程 › 记录名），
 * 回款记录也直接从旅程里打开，不先经过它的回款计划。
 * 并排右栏里的旅程宿主见 DealJourneyDetailHost.pane.spec.ts；手机 5 层栈见 DealJourneyDetailHost.spec.ts。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { defineComponent, h, type PropType } from 'vue'
import type { ContractListResponse } from '@/api/contract'
import type { DealJourney } from '@/api/dealJourney'
import type { PaymentPlanResponse, PaymentRecordInfo } from '@/api/payment'

const contractApi = vi.hoisted(() => ({ getContract: vi.fn(), deleteContract: vi.fn() }))
const approvalGenericApi = vi.hoisted(() => ({ submitApproval: vi.fn(), cancelApproval: vi.fn() }))
const paymentApi = vi.hoisted(() => ({ getPaymentRecordDetail: vi.fn(), updatePaymentRecord: vi.fn() }))
const confirmDelete = vi.hoisted(() => vi.fn())
const handleApiError = vi.hoisted(() => vi.fn())
const toast = vi.hoisted(() => ({ success: vi.fn() }))
const journeyRefresh = vi.hoisted(() => vi.fn())
const planRefresh = vi.hoisted(() => vi.fn())
const askOpportunity = vi.hoisted(() => vi.fn())

vi.mock('@/api/contract', () => ({ default: contractApi }))
vi.mock('@/api/approvalGeneric', () => ({ default: approvalGenericApi }))
vi.mock('@/api/payment', () => ({ default: paymentApi }))
vi.mock('@/utils/confirmDialog', () => ({ confirmDelete }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError }))
vi.mock('vue-sonner', () => ({ toast }))
vi.mock('@/stores/approval', () => ({ useApprovalStore: () => ({ submitEntity: vi.fn() }) }))

vi.mock('@/components/panels/DealJourneyDetailContent.vue', () => ({
  default: defineComponent({
    name: 'DealJourneyDetailContent',
    props: {
      customerId: { type: String, required: true },
      journeyId: { type: String, required: true },
      journey: { type: Object as PropType<DealJourney | null>, default: null },
      embedded: Boolean,
      showBreadcrumb: Boolean,
      hideFooter: Boolean,
      activeRecord: { type: Object as PropType<{ kind: string; id: string | number } | null>, default: null },
    },
    emits: ['close', 'refresh', 'view-contract', 'view-payment-plan', 'view-payment-record', 'view-invoice', 'view-license', 'view-opportunity', 'record-deleted'],
    setup(props, { expose }) {
      expose({ refresh: journeyRefresh, canDeleteLicenseApplication: true })
      return () => h('div', {
        'data-testid': 'journey-content',
        'data-hide-footer': String(props.hideFooter),
        'data-active-record': props.activeRecord === null ? '' : `${props.activeRecord.kind}:${props.activeRecord.id}`,
      })
    },
  }),
}))

vi.mock('@/components/panels/InvoiceDetailSheet.vue', () => ({
  default: defineComponent({
    name: 'InvoiceDetailSheet',
    props: { invoiceId: { type: Number, default: null }, visible: Boolean, embedded: Boolean },
    emits: ['update:visible', 'refresh', 'back', 'view-journey'],
    setup: props => () => h('div', { 'data-testid': 'invoice-content', 'data-invoice-id': String(props.invoiceId ?? '') }),
  }),
}))

vi.mock('@/components/panels/LicenseApplicationDetailContent.vue', () => ({
  default: defineComponent({
    name: 'LicenseApplicationDetailContent',
    props: { applicationId: { type: Number, default: null }, application: { type: Object, default: null }, canDelete: Boolean },
    emits: ['refresh', 'close', 'deleted'],
    setup: () => () => h('div', { 'data-testid': 'license-content' }),
  }),
}))

vi.mock('@/components/panels/OpportunityDetailContent.vue', () => ({
  default: defineComponent({
    name: 'OpportunityDetailContent',
    props: { opportunityId: { type: String, default: null }, embedded: Boolean, showBreadcrumb: Boolean, hideJourneyLink: Boolean },
    emits: ['back', 'close', 'refresh', 'edit', 'view-journey'],
    setup(props, { expose }) {
      expose({ canAskAssistant: true, askAssistant: askOpportunity })
      return () => h('div', { 'data-testid': 'opportunity-content', 'data-opportunity-id': props.opportunityId ?? '' })
    },
  }),
}))

vi.mock('@/components/panels/ContractDetailContent.vue', () => ({
  default: defineComponent({
    name: 'ContractDetailContent',
    props: { contractId: { type: Number, default: null }, embedded: Boolean, showBreadcrumb: Boolean },
    emits: ['back', 'close', 'approve', 'reject', 'view-journey', 'refresh'],
    setup: props => () => h('div', { 'data-testid': 'contract-content', 'data-contract-id': String(props.contractId ?? '') }),
  }),
}))

vi.mock('@/components/panels/PaymentPlanDetailContent.vue', () => ({
  default: defineComponent({
    name: 'PaymentPlanDetailContent',
    props: { planId: { type: Number, default: null }, visible: Boolean, embedded: Boolean, hideJourneyLink: Boolean },
    emits: ['update:visible', 'close', 'refresh', 'deleted', 'record-click', 'view-approval', 'view-customer', 'view-contract', 'view-journey'],
    setup(props, { expose }) {
      expose({ refresh: planRefresh })
      return () => h('div', { 'data-testid': 'plan-content', 'data-plan-id': String(props.planId ?? '') })
    },
  }),
}))

vi.mock('@/components/panels/PaymentRecordDetailContent.vue', () => ({
  default: defineComponent({
    name: 'PaymentRecordDetailContent',
    props: { recordId: { type: Number, default: null }, visible: Boolean, embedded: Boolean, record: Object, stageName: String, approval: Object },
    emits: ['update:visible', 'close', 'refresh', 'edit', 'resubmit', 'view-journey'],
    setup: props => () => h('div', {
      'data-testid': 'record-content',
      'data-record-id': String(props.recordId ?? ''),
      'data-stage-name': props.stageName,
    }),
  }),
}))

vi.mock('@/components/dialogs/ContractFormDialog.vue', () => ({
  default: defineComponent({ name: 'ContractFormDialog', setup: () => () => h('div') }),
}))
vi.mock('@/components/dialogs/EditRecordDialog.vue', () => ({
  default: defineComponent({ name: 'EditRecordDialog', setup: () => () => h('div') }),
}))

import DealJourneyDetailHost from '@/components/business-journey/DealJourneyDetailHost.vue'
import DealJourneyDetailContent from '@/components/panels/DealJourneyDetailContent.vue'
import ContractDetailContent from '@/components/panels/ContractDetailContent.vue'
import PaymentPlanDetailContent from '@/components/panels/PaymentPlanDetailContent.vue'

const contract = {
  id: 31,
  contract_number: 'CON-31',
  contract_name: '旅程合同',
  customer_id: 'cus_test',
  customer_name: '测试客户',
  status: 'APPROVED',
  approval_phase: 'approved',
} as unknown as ContractListResponse

const plan = {
  id: 41,
  contract_id: 31,
  contract_name: '旅程合同',
  stage_name: '首款',
  planned_amount: 50000,
  due_date: '2026-09-15',
  status: 'PARTIAL',
  payment_records: [],
  customer_id: 'cus_test',
  customer_name: '测试客户',
  created_time: '2026-09-01T00:00:00',
  last_modified_time: '2026-09-01T00:00:00',
} as unknown as PaymentPlanResponse

const record = { id: 51, actual_amount: 50000, payment_date: '2026-09-15' } as PaymentRecordInfo

interface HostExpose {
  nodes: { label: string }[]
  back: () => Promise<void>
  navigate: (index: number) => Promise<void>
  splitMode: 'single' | 'split' | 'replace'
}

const host = (wrapper: VueWrapper): HostExpose => wrapper.vm as unknown as HostExpose
const labels = (wrapper: VueWrapper): string[] => host(wrapper).nodes.map((node) => node.label)
/** 右栏抬头里可点的上级段 + 当前段，按出现顺序（目录抬头是关闭行，没有路径） */
const pathText = (wrapper: VueWrapper): string[] => {
  const head = wrapper.get('[data-testid="split-focus"] .split-head')
  return head.findAll('.split-head__seg, .split-head__cur').map((segment) => segment.text())
}
const stubViewport = (matches: (query: string) => boolean): void => {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: matches(query),
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }))
}

const mountStandalone = () => mount(DealJourneyDetailHost, {
  props: { customerId: 'cus_test', customerName: '测试客户', journeyId: 'djy_test', journeyName: '华东续约旅程', layout: 'split', maxDepth: 3 },
  global: { plugins: [createPinia()] },
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('DealJourneyDetailHost as a standalone split (journey is level 1)', () => {
  it('starts as a single drawer: the journey alone, no right pane, no footer change', () => {
    stubViewport((query) => query === '(min-width: 1280px)')
    const wrapper = mountStandalone()

    expect(host(wrapper).splitMode).toBe('single')
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="journey-content"]').isVisible()).toBe(true)
    expect(wrapper.get('[data-testid="journey-content"]').attributes('data-hide-footer')).toBe('false')
  })

  it('a record picked from the journey opens beside it (level 2): no path — the journey is the left pane — leading ×, journey footer hidden', async () => {
    stubViewport((query) => query === '(min-width: 1280px)')
    const wrapper = mountStandalone()
    wrapper.getComponent(DealJourneyDetailContent).vm.$emit('view-contract', contract)
    await flushPromises()

    expect(host(wrapper).splitMode).toBe('split')
    expect(wrapper.get('[data-testid="detail-split-sheet"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="contract-content"]').attributes('data-contract-id')).toBe('31')
    // 旅程仍在左栏（同一个实例，不重建），只是不带底栏
    expect(wrapper.get('[data-testid="journey-content"]').isVisible()).toBe(true)
    expect(wrapper.get('[data-testid="journey-content"]').attributes('data-hide-footer')).toBe('true')
    expect(wrapper.get('[data-testid="journey-content"]').attributes('data-active-record')).toBe('contract:31')
    expect(labels(wrapper)).toEqual(['华东续约旅程', '旅程合同'])
    // 二级不画路径：一级就在左边，抬头只有 ×
    expect(pathText(wrapper)).toEqual([])
    expect(wrapper.find('.split-head__title').exists()).toBe(false)
    // 没下钻：行首是 ×（关闭右栏）
    expect(wrapper.get('[data-testid="split-pane-back"]').attributes('aria-label')).toBe('关闭右栏')
  })

  it('on a narrow desktop the record replaces the sheet in place, and ‹ goes back to the journey', async () => {
    stubViewport((query) => query === '(max-width: 767px)')
    const wrapper = mountStandalone()
    wrapper.getComponent(DealJourneyDetailContent).vm.$emit('view-contract', contract)
    await flushPromises()

    expect(host(wrapper).splitMode).toBe('replace')
    expect(wrapper.get('[data-testid="detail-split-replace"]').exists()).toBe(true)
    // 二级不画路径：行首「‹」退回旅程就够了
    expect(pathText(wrapper)).toEqual([])
    expect(wrapper.get('[data-testid="split-pane-back"]').attributes('aria-label')).toBe('返回上一级')

    await wrapper.get('[data-testid="split-pane-back"]').trigger('click')
    await flushPromises()
    expect(host(wrapper).splitMode).toBe('single')
  })

  it('回款计划 and 回款记录 both open straight from the journey, one replacing the other (CRM-340)', async () => {
    stubViewport((query) => query === '(min-width: 1280px)')
    const wrapper = mountStandalone()
    const journey = wrapper.getComponent(DealJourneyDetailContent)
    journey.vm.$emit('view-payment-plan', plan.id, plan)
    await flushPromises()
    // 不像手机的 5 层面包屑那样在计划前插入合同节点
    expect(labels(wrapper)).toEqual(['华东续约旅程', '首款'])

    journey.vm.$emit('view-payment-record', record, plan)
    await flushPromises()
    expect(labels(wrapper)).toEqual(['华东续约旅程', '回款记录 #51'])
    expect(wrapper.find('[data-testid="plan-content"]').exists()).toBe(false)
    const content = wrapper.get('[data-testid="record-content"]')
    expect(content.attributes('data-record-id')).toBe('51')
    expect(content.attributes('data-stage-name')).toBe('首款')
    expect(wrapper.get('[data-testid="journey-content"]').attributes('data-active-record')).toBe('payment-record:51')
    // 仍是二级：行首是 ×，关掉就回到单抽屉
    expect(wrapper.get('[data-testid="split-pane-back"]').attributes('aria-label')).toBe('关闭右栏')
    await host(wrapper).back()
    expect(host(wrapper).splitMode).toBe('single')
  })

  it('deleting the plan open on the right returns to the journey; deleting another one leaves the right pane alone', async () => {
    stubViewport((query) => query === '(min-width: 1280px)')
    const wrapper = mountStandalone()
    const journey = wrapper.getComponent(DealJourneyDetailContent)
    const openPlan = async () => {
      journey.vm.$emit('view-payment-plan', plan.id, plan)
      await flushPromises()
    }

    // 在左栏行尾删
    await openPlan()
    journey.vm.$emit('record-deleted', 'payment-plan', 99)
    await flushPromises()
    expect(host(wrapper).splitMode).toBe('split')
    journey.vm.$emit('record-deleted', 'payment-plan', plan.id)
    await flushPromises()
    expect(host(wrapper).splitMode).toBe('single')
    expect(wrapper.get('[data-testid="journey-content"]').attributes('data-active-record')).toBe('')
    // 左栏删的，旅程自己会重读，宿主不再催一次
    expect(journeyRefresh).not.toHaveBeenCalled()

    // 在右栏底栏删：旅程还不知道，要重读
    await openPlan()
    wrapper.getComponent(PaymentPlanDetailContent).vm.$emit('deleted')
    await flushPromises()
    expect(host(wrapper).splitMode).toBe('single')
    expect(journeyRefresh).toHaveBeenCalledOnce()
  })

  it('an action taken on a journey row reloads the document open on the right, without reloading the journey again', async () => {
    stubViewport((query) => query === '(min-width: 1280px)')
    const wrapper = mountStandalone()
    const journey = wrapper.getComponent(DealJourneyDetailContent)
    journey.vm.$emit('refresh')
    await flushPromises()
    expect(planRefresh).not.toHaveBeenCalled()

    journey.vm.$emit('view-payment-plan', plan.id, plan)
    await flushPromises()
    journey.vm.$emit('refresh')
    await flushPromises()
    expect(planRefresh).toHaveBeenCalledOnce()
    expect(journeyRefresh).not.toHaveBeenCalled()
    expect(wrapper.emitted('refresh')).toHaveLength(2)
  })

  it('offers 问助手 in the right pane header only for a document that can be handed to the assistant', async () => {
    stubViewport((query) => query === '(min-width: 1280px)')
    const wrapper = mountStandalone()
    const journey = wrapper.getComponent(DealJourneyDetailContent)
    const askButton = () => wrapper.get('[data-testid="split-focus"]').find('[data-ask-assistant]')

    journey.vm.$emit('view-payment-plan', plan.id, plan)
    await flushPromises()
    expect(askButton().exists()).toBe(false)

    journey.vm.$emit('view-opportunity', { id: 'opp_test_88', opportunity_name: 'CRM 升级项目' })
    await flushPromises()
    await askButton().trigger('click')
    expect(askOpportunity).toHaveBeenCalledOnce()
  })

  it('× on the right pane root closes it and the journey keeps the last record marked', async () => {
    stubViewport((query) => query === '(min-width: 1280px)')
    const wrapper = mountStandalone()
    wrapper.getComponent(DealJourneyDetailContent).vm.$emit('view-contract', contract)
    await flushPromises()

    await host(wrapper).back()

    expect(host(wrapper).splitMode).toBe('single')
    expect(wrapper.find('[data-testid="contract-content"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="journey-content"]').attributes('data-active-record')).toBe('contract:31')
  })

  it('the close row × closes the whole journey sheet, alone and with a record open', async () => {
    stubViewport((query) => query === '(min-width: 1280px)')
    const wrapper = mountStandalone()
    // 一级单抽屉：关闭行就是抽屉第一行
    expect(wrapper.get('[data-testid="split-directory"] > :first-child').classes()).toContain('split-head')
    expect(wrapper.find('[data-testid="split-pane-back"]').exists()).toBe(false)

    wrapper.getComponent(DealJourneyDetailContent).vm.$emit('view-contract', contract)
    await flushPromises()
    // 并排后同一个「×」还在左上角同一格；右栏行首是另一个按钮
    expect(wrapper.findAll('[aria-label="关闭业务旅程详情"]')).toHaveLength(1)
    expect(wrapper.get('[data-testid="split-pane-back"]').attributes('aria-label')).toBe('关闭右栏')

    await wrapper.get('[aria-label="关闭业务旅程详情"]').trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(1)
  })

  it('hides its own breadcrumb header in split layout (the split header draws the path)', async () => {
    stubViewport((query) => query === '(min-width: 1280px)')
    const wrapper = mountStandalone()
    wrapper.getComponent(DealJourneyDetailContent).vm.$emit('view-contract', contract)
    await flushPromises()

    expect(wrapper.find('[data-testid="detail-context-host"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="detail-context-header"]').exists()).toBe(false)
  })
})

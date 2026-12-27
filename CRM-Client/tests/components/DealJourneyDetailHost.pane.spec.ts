/**
 * 并排右栏里的 DealJourneyDetailHost：hideHeader + maxDepth=2（客户 › 旅程 › 单据，路径最多三段）。
 * 独立旅程页 / 手机端的 5 层下钻栈见 DealJourneyDetailHost.spec.ts。
 */
import type { VueWrapper } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { defineComponent, h, type PropType } from 'vue'
import type { ContractListResponse } from '@/api/contract'
import type { DealJourney } from '@/api/dealJourney'
import type { PaymentPlanResponse, PaymentRecordInfo } from '@/api/payment'
import type { DetailContextNode } from '@/types/detailContext'

const contractApi = vi.hoisted(() => ({ getContract: vi.fn(), deleteContract: vi.fn() }))
const approvalGenericApi = vi.hoisted(() => ({ submitApproval: vi.fn(), cancelApproval: vi.fn() }))
const paymentApi = vi.hoisted(() => ({ getPaymentRecordDetail: vi.fn(), updatePaymentRecord: vi.fn() }))
const confirmDelete = vi.hoisted(() => vi.fn())
const handleApiError = vi.hoisted(() => vi.fn())
const toast = vi.hoisted(() => ({ success: vi.fn() }))
const journeyRefresh = vi.hoisted(() => vi.fn())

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
      activeRecord: { type: Object as PropType<{ kind: string; id: string | number } | null>, default: null },
    },
    emits: ['close', 'refresh', 'view-contract', 'view-payment-plan', 'view-invoice', 'view-license', 'view-opportunity'],
    setup(props, { expose }) {
      expose({ refresh: journeyRefresh, canDeleteLicenseApplication: true })
      return () => h('div', {
        'data-testid': 'journey-content',
        'data-active-record': props.activeRecord === null ? '' : `${props.activeRecord.kind}:${props.activeRecord.id}`,
      })
    },
  }),
}))

vi.mock('@/components/crmwolf/DetailContextHost.vue', () => ({
  default: defineComponent({
    name: 'DetailContextHost',
    props: {
      nodes: { type: Array as PropType<readonly DetailContextNode[]>, default: () => [] },
      canGoBack: { type: Boolean, default: false },
      showHeader: { type: Boolean, default: true },
    },
    emits: ['back', 'close', 'navigate'],
    setup: (props, { slots }) => () => h('div', {
      'data-testid': 'detail-context-host',
      'data-show-header': String(props.showHeader),
    }, [slots.directory?.(), slots.focus?.()]),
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
    setup: (props, { emit }) => () => h('button', {
      type: 'button',
      'data-testid': 'license-content',
      'data-license-id': String(props.applicationId ?? ''),
      'data-can-delete': String(props.canDelete),
      onClick: () => emit('deleted'),
    }),
  }),
}))

vi.mock('@/components/panels/OpportunityDetailContent.vue', () => ({
  default: defineComponent({
    name: 'OpportunityDetailContent',
    props: { opportunityId: { type: String, default: null }, embedded: Boolean, showBreadcrumb: Boolean, hideJourneyLink: Boolean },
    emits: ['back', 'close', 'refresh', 'edit', 'view-journey'],
    setup: props => () => h('div', {
      'data-testid': 'opportunity-content',
      'data-opportunity-id': props.opportunityId ?? '',
      'data-hide-journey-link': String(props.hideJourneyLink),
    }),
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
    props: { planId: { type: Number, default: null }, visible: Boolean, embedded: Boolean },
    emits: ['update:visible', 'close', 'refresh', 'record-click', 'view-approval', 'view-customer', 'view-contract', 'view-journey'],
    setup: props => () => h('div', { 'data-testid': 'plan-content', 'data-plan-id': String(props.planId ?? '') }),
  }),
}))

vi.mock('@/components/panels/PaymentRecordDetailContent.vue', () => ({
  default: defineComponent({
    name: 'PaymentRecordDetailContent',
    props: { recordId: { type: Number, default: null }, visible: Boolean, embedded: Boolean, record: Object, stageName: String, approval: Object },
    emits: ['update:visible', 'close', 'refresh', 'edit', 'resubmit', 'view-journey'],
    setup: () => () => h('div', { 'data-testid': 'record-content' }),
  }),
}))

vi.mock('@/components/dialogs/ContractFormDialog.vue', () => ({
  default: defineComponent({
    name: 'ContractFormDialog',
    props: { open: Boolean, customerId: String, customerName: String, customerLocked: Boolean, contract: Object, fixedOpportunity: Object },
    emits: ['update:open', 'success'],
    setup: () => () => h('div'),
  }),
}))
vi.mock('@/components/dialogs/EditRecordDialog.vue', () => ({
  default: defineComponent({
    name: 'EditRecordDialog',
    props: { open: Boolean, record: Object, submitting: Boolean },
    emits: ['update:open', 'submit'],
    setup: () => () => h('div'),
  }),
}))

import DealJourneyDetailHost from '@/components/business-journey/DealJourneyDetailHost.vue'
import DealJourneyDetailContent from '@/components/panels/DealJourneyDetailContent.vue'
import ContractDetailContent from '@/components/panels/ContractDetailContent.vue'
import PaymentPlanDetailContent from '@/components/panels/PaymentPlanDetailContent.vue'
import PaymentRecordDetailContent from '@/components/panels/PaymentRecordDetailContent.vue'
import InvoiceDetailSheet from '@/components/panels/InvoiceDetailSheet.vue'
import OpportunityDetailContent from '@/components/panels/OpportunityDetailContent.vue'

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

interface PaneExpose {
  nodes: { label: string }[]
  back: () => Promise<void>
  navigate: (index: number) => Promise<void>
}

const pane = (wrapper: VueWrapper): PaneExpose => wrapper.vm as unknown as PaneExpose
const labels = (wrapper: VueWrapper): string[] => pane(wrapper).nodes.map((node) => node.label)

const mountPane = () => mount(DealJourneyDetailHost, {
  props: { customerId: 'cus_test', customerName: '测试客户', journeyId: 'djy_test', journeyName: '华东续约旅程', embedded: true, hideHeader: true, maxDepth: 2 },
  global: { plugins: [createPinia()] },
})

describe('DealJourneyDetailHost as the split pane', () => {
  it('starts on the journey with its own breadcrumb header hidden', () => {
    const wrapper = mountPane()

    expect(wrapper.get('[data-testid="detail-context-host"]').attributes('data-show-header')).toBe('false')
    expect(labels(wrapper)).toEqual(['华东续约旅程'])
    expect(wrapper.find('[data-testid="contract-content"]').exists()).toBe(false)
  })

  it('opens a document as the second path segment and swaps sibling documents instead of stacking a third', async () => {
    const wrapper = mountPane()
    const journey = wrapper.findComponent(DealJourneyDetailContent)

    journey.vm.$emit('view-contract', contract)
    await flushPromises()
    // 路径末段是记录名（v3 图 75：客户 › 旅程 › 年度授权合同），不写泛称
    expect(labels(wrapper)).toEqual(['华东续约旅程', '旅程合同'])
    expect(wrapper.get('[data-testid="contract-content"]').attributes('data-contract-id')).toBe('31')
    // 打开的记录回传给旅程内容：‹ 回旅程时它的入口行保持展开、那行高亮
    expect(wrapper.get('[data-testid="journey-content"]').attributes('data-active-record')).toBe('contract:31')

    wrapper.findComponent(DealJourneyDetailContent).vm.$emit('view-payment-plan', plan.id, plan)
    await flushPromises()
    expect(labels(wrapper)).toEqual(['华东续约旅程', '首款'])
    expect(wrapper.find('[data-testid="contract-content"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="plan-content"]').attributes('data-plan-id')).toBe('41')
    expect(wrapper.get('[data-testid="journey-content"]').attributes('data-active-record')).toBe('payment-plan:41')
  })

  it('an invoice names the path by its invoice number, falling back to the application number', async () => {
    const wrapper = mountPane()
    wrapper.findComponent(DealJourneyDetailContent).vm.$emit('view-invoice', { id: 77, application_number: 'INV-77', invoice_number: 'NO-2026-0077' })
    await flushPromises()
    expect(labels(wrapper)).toEqual(['华东续约旅程', 'NO-2026-0077'])
    expect(wrapper.get('[data-testid="journey-content"]').attributes('data-active-record')).toBe('invoice:77')

    await pane(wrapper).back()
    expect(labels(wrapper)).toEqual(['华东续约旅程'])
    // 回到旅程：刚打开的那条仍是当前记录（那一行高亮、展开块保持）
    expect(wrapper.get('[data-testid="journey-content"]').attributes('data-active-record')).toBe('invoice:77')
  })

  it('the opportunity entry row opens the opportunity as the record of the pane', async () => {
    const wrapper = mountPane()
    wrapper.findComponent(DealJourneyDetailContent).vm.$emit('view-opportunity', { id: 'opp_test_88', opportunity_name: 'CRM 升级项目' })
    await flushPromises()

    expect(labels(wrapper)).toEqual(['华东续约旅程', 'CRM 升级项目'])
    const opportunity = wrapper.get('[data-testid="opportunity-content"]')
    expect(opportunity.attributes('data-opportunity-id')).toBe('opp_test_88')
    // 从旅程打开：抬头右侧不再放「所属旅程 ›」
    expect(opportunity.attributes('data-hide-journey-link')).toBe('true')

    wrapper.findComponent(OpportunityDetailContent).vm.$emit('view-journey')
    await flushPromises()
    expect(labels(wrapper)).toEqual(['华东续约旅程'])
  })

  it('an invoice picked from the journey swaps the pane to the invoice detail and ‹ returns to the journey', async () => {
    const wrapper = mountPane()
    wrapper.findComponent(DealJourneyDetailContent).vm.$emit('view-invoice', { id: 77, application_number: 'INV-77' })
    await flushPromises()

    expect(labels(wrapper)).toEqual(['华东续约旅程', 'INV-77'])
    expect(wrapper.get('[data-testid="invoice-content"]').attributes('data-invoice-id')).toBe('77')
    expect(wrapper.findComponent(DealJourneyDetailContent).isVisible()).toBe(false)

    await pane(wrapper).back()
    expect(labels(wrapper)).toEqual(['华东续约旅程'])
    expect(wrapper.find('[data-testid="invoice-content"]').exists()).toBe(false)
  })

  it('closes the invoice pane when the invoice sheet asks to close', async () => {
    const wrapper = mountPane()
    wrapper.findComponent(DealJourneyDetailContent).vm.$emit('view-invoice', { id: 77 })
    await flushPromises()

    wrapper.findComponent(InvoiceDetailSheet).vm.$emit('update:visible', false)
    await flushPromises()
    expect(labels(wrapper)).toEqual(['华东续约旅程'])
  })

  it('a license picked from the journey swaps the pane to the license detail; deleting it returns to the journey', async () => {
    const wrapper = mountPane()
    wrapper.findComponent(DealJourneyDetailContent).vm.$emit('view-license', { id: 9, application_number: 'LIC-9' })
    await flushPromises()

    expect(labels(wrapper)).toEqual(['华东续约旅程', 'LIC-9'])
    const license = wrapper.get('[data-testid="license-content"]')
    expect(license.attributes('data-license-id')).toBe('9')
    // 删除门控来自旅程详情的财务权
    expect(license.attributes('data-can-delete')).toBe('true')

    await license.trigger('click')
    await flushPromises()
    expect(labels(wrapper)).toEqual(['华东续约旅程'])
    expect(journeyRefresh).toHaveBeenCalled()
  })

  it('the record last opened stays marked after ‹ back to the journey until the journey changes', async () => {
    const wrapper = mountPane()
    wrapper.findComponent(DealJourneyDetailContent).vm.$emit('view-payment-plan', plan.id, plan)
    await flushPromises()
    await pane(wrapper).back()

    // 回到旅程：刚打开的那条还高亮（旅程内容按 activeRecord 画）
    expect(labels(wrapper)).toEqual(['华东续约旅程'])
    expect(wrapper.get('[data-testid="journey-content"]').attributes('data-active-record')).toBe('payment-plan:41')

    await wrapper.setProps({ journeyId: 'djy_other', journeyName: '另一条旅程' })
    await flushPromises()
    // 换到别的旅程：全部收起，不再有当前记录
    expect(wrapper.get('[data-testid="journey-content"]').attributes('data-active-record')).toBe('')
  })

  it('stops at two segments: a payment record stays a row action inside the plan', async () => {
    const wrapper = mountPane()
    wrapper.findComponent(DealJourneyDetailContent).vm.$emit('view-payment-plan', plan.id, plan)
    await flushPromises()

    wrapper.findComponent(PaymentPlanDetailContent).vm.$emit('record-click', record)
    await flushPromises()

    expect(labels(wrapper)).toEqual(['华东续约旅程', '首款'])
    expect(wrapper.find('[data-testid="record-content"]').exists()).toBe(false)
  })

  it('back and navigate walk the path one segment at a time and the hero journey link returns to the journey', async () => {
    const wrapper = mountPane()
    wrapper.findComponent(DealJourneyDetailContent).vm.$emit('view-contract', contract)
    await flushPromises()

    wrapper.findComponent(ContractDetailContent).vm.$emit('view-journey')
    await flushPromises()
    expect(labels(wrapper)).toEqual(['华东续约旅程'])

    wrapper.findComponent(DealJourneyDetailContent).vm.$emit('view-contract', contract)
    await flushPromises()
    await pane(wrapper).back()
    expect(labels(wrapper)).toEqual(['华东续约旅程'])

    wrapper.findComponent(DealJourneyDetailContent).vm.$emit('view-contract', contract)
    await flushPromises()
    // 路径里的「旅程」段：并排容器把路径下标减一后交给宿主
    await pane(wrapper).navigate(0)
    expect(labels(wrapper)).toEqual(['华东续约旅程'])
  })
})

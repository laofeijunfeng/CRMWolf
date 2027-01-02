import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import OpportunityDetailContent from '@/components/panels/OpportunityDetailContent.vue'
import { LicenseType, OpportunityStatus, PurchaseType } from '@/api/opportunity'
import type * as OpportunityApiModule from '@/api/opportunity'
import type { Opportunity } from '@/api/opportunity'
import { ASSISTANT_CONTEXT_RECORD_KEY } from '@/components/sales-assistant/assistantContextRecord'

const OPPORTUNITY_PUBLIC_ID = 'opp_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
const CUSTOMER_PUBLIC_ID = 'cus_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'

const opportunityApi = vi.hoisted(() => ({
  getOpportunity: vi.fn(),
  markAsWon: vi.fn(),
  markAsLost: vi.fn(),
}))
const contractApi = vi.hoisted(() => ({ getContractByOpportunity: vi.fn() }))
const approvalGenericApi = vi.hoisted(() => ({ submitApproval: vi.fn() }))
const customerApi = vi.hoisted(() => ({ getCustomerDetail: vi.fn(), getCustomerMembers: vi.fn() }))
const paymentApi = vi.hoisted(() => ({ getPaymentPlans: vi.fn() }))
const invoiceApi = vi.hoisted(() => ({ getInvoiceApplications: vi.fn() }))
const licenseApplicationApi = vi.hoisted(() => ({ list: vi.fn() }))
const deploymentApi = vi.hoisted(() => ({ list: vi.fn() }))
const handleApiError = vi.hoisted(() => vi.fn())
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn() }))

const routerPush = vi.hoisted(() => vi.fn())

const passthrough = vi.hoisted(() => ({ template: '<div><slot /></div>' }))

/** 链接替身把目标路由写进 data-to：断言「问助手」带着哪条记录，不依赖真实路由器。 */
vi.mock('vue-router', () => ({
  RouterLink: {
    props: { to: { type: [String, Object], required: true } },
    template: '<a :data-to="JSON.stringify(to)"><slot /></a>',
  },
  useRouter: (): { push: typeof routerPush } => ({ push: routerPush }),
}))
vi.mock('@/api/opportunity', async (importOriginal) => ({
  ...(await importOriginal<typeof OpportunityApiModule>()),
  opportunityApi,
}))
vi.mock('@/api/contract', () => ({ default: contractApi }))
vi.mock('@/api/approvalGeneric', () => ({ default: approvalGenericApi }))
vi.mock('@/api/customer', () => ({ default: customerApi }))
vi.mock('@/api/payment', () => ({ default: paymentApi }))
vi.mock('@/api/invoice', () => ({ default: invoiceApi }))
vi.mock('@/api/licenseApplication', () => ({ default: licenseApplicationApi }))
vi.mock('@/api/deployment', () => ({ default: deploymentApi }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError }))
vi.mock('vue-sonner', () => ({ toast }))
vi.mock('@/stores/permissions', () => ({
  usePermissionStore: (): { hasAnyPermission: () => boolean; hasPermission: () => boolean } => ({ hasAnyPermission: (): boolean => true, hasPermission: (): boolean => true }),
}))
vi.mock('@/stores/user', () => ({
  useUserStore: (): { userInfo: { id: string } } => ({ userInfo: { id: '9' } }),
}))
vi.mock('@/components/ui/card', () => ({ Card: passthrough, CardHeader: passthrough, CardContent: passthrough }))
vi.mock('@/components/ui/badge', () => ({ Badge: { template: '<span><slot /></span>' } }))
vi.mock('@/components/ui/separator', () => ({ Separator: { template: '<hr />' } }))
vi.mock('@/components/ui/scroll-area', () => ({ ScrollArea: passthrough }))
vi.mock('@/components/ui/dialog', () => ({
  Dialog: { props: ['open'], template: '<div v-if="open" role="dialog"><slot /></div>' },
  DialogContent: passthrough,
  DialogHeader: passthrough,
  DialogTitle: passthrough,
  DialogDescription: passthrough,
  DialogFooter: passthrough,
}))
vi.mock('@/components/ui/input', () => ({ Input: { template: '<input />' } }))
vi.mock('@/components/ui/label', () => ({ Label: { template: '<label><slot /></label>' } }))
vi.mock('@/components/ui/textarea', () => ({ Textarea: { template: '<textarea />' } }))
vi.mock('@/components/ui/date-picker', () => ({ DatePicker: { template: '<input type="date" />' } }))
vi.mock('@/components/OpportunityStageStepper.vue', () => ({ default: { template: '<div>stage stepper</div>' } }))
vi.mock('@/components/ApprovalProcessGeneric.vue', () => ({ default: true }))
vi.mock('@/components/dialogs/OpportunityFormDialog.vue', () => ({ default: true }))

interface StashedContextRecord {
  kind?: string
  id?: string
  name?: string
  at?: number
}

/** 助手页从 sessionStorage 读取「当前记录」；名称只能走这里，地址栏里只有 id。 */
const expectStashed = (kind: string, id: string, name: string): void => {
  const record = JSON.parse(sessionStorage.getItem(ASSISTANT_CONTEXT_RECORD_KEY) ?? 'null') as StashedContextRecord | null
  expect(record).toMatchObject({ kind, id, name })
  expect(typeof record?.at).toBe('number')
}

const opportunityFixture = (): Opportunity => ({
  id: OPPORTUNITY_PUBLIC_ID,
  public_id: OPPORTUNITY_PUBLIC_ID,
  opportunity_number: 'OPP-88',
  opportunity_name: 'CRM 升级项目',
  customer_id: CUSTOMER_PUBLIC_ID,
  customer_name: '上海测试客户',
  procurement_method_id: null,
  total_amount: 320000,
  user_count: 20,
  unit_price: 16000,
  license_type: LicenseType.SUBSCRIPTION,
  subscription_years: 1,
  purchase_type: PurchaseType.NEW,
  decision_maker_count: 1,
  expected_closing_date: '2026-08-30',
  procurement_stage_id: 1,
  stage_name: '方案沟通',
  win_probability: 50,
  owner_id: '9',
  status: OpportunityStatus.FOLLOW_UP,
  approval_phase: 'draft',
  creator_id: '9',
  created_time: '2026-07-15T00:00:00.000Z',
  updated_time: '2026-07-15T00:00:00.000Z',
  version: 1,
  customer_info: { id: CUSTOMER_PUBLIC_ID, account_name: '上海测试客户' },
}) as unknown as Opportunity

let wrapper: VueWrapper | undefined

const renderDetail = async (props: Record<string, unknown> = {}): Promise<VueWrapper> => {
  wrapper = mount(OpportunityDetailContent, {
    attachTo: document.body,
    props: { opportunityId: OPPORTUNITY_PUBLIC_ID, ...props },
  })
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  vi.clearAllMocks()
  sessionStorage.clear()
  opportunityApi.getOpportunity.mockResolvedValue(opportunityFixture())
  contractApi.getContractByOpportunity.mockRejectedValue({ response: { status: 404 } })
  approvalGenericApi.submitApproval.mockResolvedValue({ approval_id: 99 })
  customerApi.getCustomerDetail.mockResolvedValue({ id: CUSTOMER_PUBLIC_ID, account_name: '上海测试客户', owner_id: '9' })
  customerApi.getCustomerMembers.mockResolvedValue([])
  paymentApi.getPaymentPlans.mockResolvedValue([])
  invoiceApi.getInvoiceApplications.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 100 })
  licenseApplicationApi.list.mockResolvedValue([])
  deploymentApi.list.mockResolvedValue([])
})

afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  document.body.innerHTML = ''
})

describe('OpportunityDetailContent 「问助手」', () => {
  const exposed = (mounted: VueWrapper): { askAssistant: () => void; canAskAssistant: boolean } =>
    mounted.vm as unknown as { askAssistant: () => void; canAskAssistant: boolean }

  it('links to the assistant from the mobile bar with the opportunity as the current record and stashes its name', async () => {
    const mounted = await renderDetail()

    // 手机顶栏的链接还在正文里；电脑端的按钮由宿主放在关闭行
    const entries = mounted.findAll('[data-ask-assistant]')
    expect(entries).toHaveLength(1)
    const entry = entries[0]
    expect(entry?.element.tagName).toBe('A')
    const target = entry?.attributes('data-to')
    if (target === undefined) throw new Error('link target not rendered')
    expect(JSON.parse(target)).toEqual({ path: '/assistant', query: { ctx: `opportunity:${OPPORTUNITY_PUBLIC_ID}` } })

    await entry?.trigger('click')

    expectStashed('opportunity', OPPORTUNITY_PUBLIC_ID, 'CRM 升级项目')
  })

  it('exposes the same action for the close row on desktop', async () => {
    const mounted = await renderDetail()
    expect(exposed(mounted).canAskAssistant).toBe(true)

    exposed(mounted).askAssistant()

    expect(routerPush.mock.calls).toEqual([[{ path: '/assistant', query: { ctx: `opportunity:${OPPORTUNITY_PUBLIC_ID}` } }]])
    expectStashed('opportunity', OPPORTUNITY_PUBLIC_ID, 'CRM 升级项目')
  })

  it('offers no entry before the opportunity is loaded or in the read-only view', async () => {
    // This project targets ES2020, so Promise.withResolvers is not available.
    opportunityApi.getOpportunity.mockReturnValue(new Promise<Opportunity>(() => undefined))
    const loading = await renderDetail()
    expect(loading.find('[data-ask-assistant]').exists()).toBe(false)
    expect(exposed(loading).canAskAssistant).toBe(false)
    loading.unmount()
    wrapper = undefined

    opportunityApi.getOpportunity.mockResolvedValue(opportunityFixture())
    const readonly = await renderDetail({ readonly: true })
    expect(readonly.find('[data-ask-assistant]').exists()).toBe(false)
    expect(exposed(readonly).canAskAssistant).toBe(false)
  })
})

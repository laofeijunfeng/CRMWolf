/**
 * 客户详情「客户信息」页签的资料卡（桌面）：1 行 = 1 条记录，超过 2 条原地展开，
 * 0 条压成一行，行内动作常显。手机分支沿用旧皮肤，不在这里。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { h } from 'vue'
import ContactsPanel from '@/components/panels/ContactsPanel.vue'
import InvoicesPanel from '@/components/panels/InvoicesPanel.vue'
import CustomerTradePartiesPanel from '@/components/panels/CustomerTradePartiesPanel.vue'
import CustomerMembersPanel from '@/components/panels/CustomerMembersPanel.vue'
import LicensePanel from '@/components/panels/LicensePanel.vue'
import CustomerRelationsPanel from '@/components/panels/CustomerRelationsPanel.vue'
import type { ContactResponse } from '@/api/customer'
import type { InvoiceTitleResponse } from '@/api/invoice'

const clipboard = vi.hoisted(() => ({ copyToClipboard: vi.fn() }))
vi.mock('@/utils/clipboard', () => clipboard)
vi.mock('@/composables/useMobileViewport', async () => {
  const { ref } = await import('vue')
  return { useMobileViewport: () => ref(false) }
})
vi.mock('@/components/ui/tooltip', () => ({
  Tooltip: { setup: (_, { slots }) => () => h('div', slots.default?.()) },
  TooltipTrigger: { setup: (_, { slots }) => () => h('div', slots.default?.()) },
  TooltipContent: { setup: () => () => null },
  TooltipProvider: { setup: (_, { slots }) => () => h('div', slots.default?.()) },
}))

const rows = (wrapper: VueWrapper) => wrapper.findAll('[data-list-card-row-id]')
const buttonByText = (wrapper: VueWrapper, text: string) => wrapper.findAll('button').find((button) => button.text() === text)

const contact = (id: number, overrides: Partial<ContactResponse> = {}): ContactResponse => ({
  id, name: `联系人${id}`, position: null, mobile: null, email: null, is_primary: false, is_decision_maker: false, ...overrides,
} as unknown as ContactResponse)

const title = (id: number, overrides: Partial<InvoiceTitleResponse> = {}): InvoiceTitleResponse => ({
  id, customer_id: 'cus_1', title_type: 'COMPANY', title: '星衡智能科技有限公司', taxpayer_id: '91330000733796106P',
  bank_name: '招商银行北京中关村支行', bank_account: '1202026209900068812', address: '北京市海淀区中关村软件园二期 9 号楼', phone: '010-88075998',
  is_default: false, created_time: '', last_modified_time: '', ...overrides,
})

const tradeParty = (id: number, overrides: Record<string, unknown> = {}) => ({
  id, is_default: false, invoice_title_count: 1,
  trade_party: { id: `cus_${id}`, public_id: `cus_${id}`, account_name: `主体${id}`, city: '北京' },
  ...overrides,
}) as never

beforeEach(() => {
  clipboard.copyToClipboard.mockReset()
})

describe('联系人', () => {
  it('shows two contacts and unfolds the rest in place; folding back works too', async () => {
    const wrapper = mount(ContactsPanel, { props: { customerId: 'cus_1', contacts: [contact(1), contact(2), contact(3)] } })
    expect(rows(wrapper)).toHaveLength(2)
    const more = () => wrapper.get('[data-testid="detail-more-bar"]')
    expect(more().text()).toBe('展开其余 1 位联系人')

    await more().trigger('click')
    expect(rows(wrapper)).toHaveLength(3)
    expect(more().text()).toBe('收起')
    await more().trigger('click')
    expect(rows(wrapper)).toHaveLength(2)
  })

  it('copies phone and email on click and keeps set-primary off the primary contact', async () => {
    const primary = contact(1, { name: '张启明', position: 'CTO', mobile: '13800138000', email: 'qiming@example.com', is_primary: true, is_decision_maker: true })
    const other = contact(2, { name: '林思琪' })
    const wrapper = mount(ContactsPanel, { props: { customerId: 'cus_1', contacts: [primary, other] } })

    const first = rows(wrapper)[0]
    expect(first?.text()).toContain('主要联系人')
    expect(first?.text()).toContain('决策者')
    expect(first?.text()).toContain('CTO')
    await first?.get('[aria-label="复制联系电话 13800138000"]').trigger('click')
    await first?.get('[aria-label="复制邮箱 qiming@example.com"]').trigger('click')
    expect(clipboard.copyToClipboard.mock.calls.map(([value]) => value)).toEqual(['13800138000', 'qiming@example.com'])

    expect(wrapper.find('[aria-label="将 张启明 设为主要联系人"]').exists()).toBe(false)
    await wrapper.get('[aria-label="将 林思琪 设为主要联系人"]').trigger('click')
    await wrapper.get('[aria-label="编辑联系人 林思琪"]').trigger('click')
    await wrapper.get('[aria-label="删除联系人 林思琪"]').trigger('click')
    expect(wrapper.emitted('set-primary')).toEqual([[2]])
    expect(wrapper.emitted('edit')).toEqual([[other]])
    expect(wrapper.emitted('delete')).toEqual([[2]])
  })

  it('shrinks to one line when empty and drops every action in read-only mode', () => {
    const empty = mount(ContactsPanel, { props: { customerId: 'cus_1', contacts: [] } })
    expect(empty.get('[role="status"]').text()).toBe('还没有联系人')
    expect(buttonByText(empty, '添加联系人')).toBeDefined()

    const readonly = mount(ContactsPanel, {
      props: { customerId: 'cus_1', contacts: [contact(1)], showAdd: false, canEdit: false, canDelete: false, canSetPrimary: false },
    })
    expect(readonly.findAll('button')).toHaveLength(0)
  })
})

describe('开票信息', () => {
  const mountTitles = (titles: InvoiceTitleResponse[], props: Record<string, unknown> = {}) => mount(InvoicesPanel, {
    props: { customerId: 'cus_1', invoiceTitles: titles, invoiceApplications: [], showInvoiceApplications: false, showTitleApplyAction: false, ...props },
  })

  it('copies every billing field on its own, the full value under its own name', async () => {
    const wrapper = mountTitles([title(8, { is_default: true })])
    const fields = wrapper.findAll('.copyable-text')
    for (const field of fields) await field.trigger('click')
    expect(clipboard.copyToClipboard.mock.calls.map(([value, label]) => [label, value])).toEqual([
      ['税号', '91330000733796106P'],
      ['开户银行', '招商银行北京中关村支行'],
      ['银行账号', '1202026209900068812'],
      ['电话', '010-88075998'],
      ['地址', '北京市海淀区中关村软件园二期 9 号楼'],
    ])
  })

  it('copies the whole billing text, and edits, deletes and sets default with the title id', async () => {
    const other = title(7, { title: '星衡云智' })
    const wrapper = mountTitles([title(8, { is_default: true }), other])

    await wrapper.get('[aria-label="复制 星衡云智 的全部开票信息"]').trigger('click')
    expect(clipboard.copyToClipboard).toHaveBeenCalledTimes(1)
    expect(String(clipboard.copyToClipboard.mock.calls[0]?.[0])).toContain('91330000733796106P')

    // 默认抬头没有「设为默认」
    expect(wrapper.findAll('[aria-label$="设为默认发票抬头"]')).toHaveLength(1)
    await wrapper.get('[aria-label="将 星衡云智 设为默认发票抬头"]').trigger('click')
    await wrapper.get('[aria-label="编辑发票抬头 星衡云智"]').trigger('click')
    await wrapper.get('[aria-label="删除发票抬头 星衡云智"]').trigger('click')
    expect(wrapper.emitted('set-default')).toEqual([[7]])
    expect(wrapper.emitted('edit')).toEqual([[other]])
    expect(wrapper.emitted('delete')).toEqual([[7]])
  })

  it('a failed load is one line with 重试, never「还没有开票信息」', async () => {
    const wrapper = mountTitles([], { state: 'error' })
    expect(wrapper.get('[role="status"]').text()).toBe('加载失败')
    expect(wrapper.text()).not.toContain('还没有开票信息')
    await wrapper.get('[aria-label="重试加载开票信息"]').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
  })
})

describe('交易主体', () => {
  it('names the default party without the redundant「签约主体」, hides set-default on it, forwards remove and view-customer', async () => {
    const wrapper = mount(CustomerTradePartiesPanel, { props: { tradeParties: [tradeParty(3, { is_default: true, invoice_title_count: 2 }), tradeParty(4)] } })
    const [first, second] = rows(wrapper)
    expect(first?.text()).toContain('默认')
    expect(first?.text()).toContain('北京 · 抬头 2 个')
    expect(wrapper.text()).not.toContain('签约主体')
    expect(first?.find('[aria-label="将 主体3 设为默认交易主体"]').exists()).toBe(false)

    await second?.get('[aria-label="将 主体4 设为默认交易主体"]').trigger('click')
    await first?.get('[aria-label="移除交易主体 主体3"]').trigger('click')
    await buttonByText(wrapper, '主体3')?.trigger('click')
    expect(wrapper.emitted('set-default')).toEqual([[4]])
    expect(wrapper.emitted('remove')).toHaveLength(1)
    expect(wrapper.emitted('view-customer')).toEqual([['cus_3']])
  })

  it('is plain text when the customer cannot be opened (审批下钻只读)', () => {
    const wrapper = mount(CustomerTradePartiesPanel, {
      props: { tradeParties: [tradeParty(3)], showAdd: false, canSetDefault: false, canRemove: false, canNavigate: false },
    })
    expect(wrapper.text()).toContain('主体3')
    expect(buttonByText(wrapper, '主体3')).toBeUndefined()
  })
})

describe('团队成员', () => {
  const member = (id: number, canManage: boolean) => ({
    id, customer_id: 'cus_1', user_id: `u${id}`, member_role: 'SALES', access_level: id === 1 ? 'EDIT' : 'FOLLOW_UP', remark: '华东',
    created_time: '2026-10-01T00:00:00', updated_time: '', can_manage: canManage, user_info: { id: `u${id}`, name: `成员${id}` },
  })

  it('writes role, join date and remark, and keeps row actions behind can_manage', () => {
    const wrapper = mount(CustomerMembersPanel, {
      props: { customerId: 'cus_1', members: [member(1, true), member(2, false)] as never, canManageMembers: true },
    })
    expect(wrapper.get('h3').text()).toContain('团队成员')
    const [first, second] = rows(wrapper)
    expect(first?.text()).toContain('销售 · 2026-10-01 · 华东')
    expect(first?.text()).toContain('可编辑客户')
    expect(first?.find('[aria-label="编辑成员 成员1"]').exists()).toBe(true)
    expect(first?.find('[aria-label="移除成员 成员1"]').exists()).toBe(true)
    expect(second?.find('[aria-label="编辑成员 成员2"]').exists()).toBe(false)
  })

  it('readonly hides 添加成员 and every row action even when the server says can_manage', () => {
    const wrapper = mount(CustomerMembersPanel, {
      props: { customerId: 'cus_1', members: [member(1, true)] as never, canManageMembers: true, readonly: true },
    })
    expect(wrapper.findAll('button')).toHaveLength(0)
  })
})

describe('部署环境', () => {
  const deployment = (overrides: Record<string, unknown> = {}) => ({
    id: 1, deployment_name: '生产环境', server_address: 'prod-bj-01.example.internal', authorized_users: 100, is_default: true, ...overrides,
  }) as never
  const mountDeployments = (props: Record<string, unknown>) => mount(LicensePanel, {
    props: { customerId: 'cus_1', licenseApplications: [], deployments: [deployment()], showLicenseApplications: false, ...props },
  })

  it('copies the address, counts users and gates delete', async () => {
    const wrapper = mountDeployments({})
    const row = rows(wrapper)[0]
    expect(row?.text()).toContain('生产环境')
    expect(row?.text()).toContain('默认')
    expect(row?.text()).toContain('授权人数 100 人')
    await row?.get('[aria-label="复制部署地址 prod-bj-01.example.internal"]').trigger('click')
    expect(clipboard.copyToClipboard.mock.calls[0]?.[0]).toBe('prod-bj-01.example.internal')
    await row?.get('[aria-label="删除部署信息 生产环境"]').trigger('click')
    expect(wrapper.emitted('delete-deployment')).toEqual([[1]])

    const readonly = mountDeployments({ showAddDeployment: false, canDeleteDeployment: false })
    expect(readonly.find('[aria-label^="删除部署信息"]').exists()).toBe(false)
    expect(buttonByText(readonly, '添加部署环境')).toBeUndefined()
  })
})

describe('关联客户', () => {
  it('shows the relation, the related customer license summary and the remark on one row', () => {
    const relation = {
      id: 5, relation_type: 'SUBSIDIARY', direction: 'SUBSIDIARY', remark: '华东子公司',
      related_customer: {
        id: 'cus_sub', public_id: 'cus_sub', account_name: '宁德子公司', city: '宁德', derived_status: 'ACTIVE', derived_status_label: '',
        license_status: 'OFFICIAL', license_expiry_date: '2027-11-01', license_is_permanent: false, license_product_count: 2,
      },
    }
    const wrapper = mount(CustomerRelationsPanel, { props: { relations: [relation as never] } })
    expect(rows(wrapper)).toHaveLength(1)
    expect(rows(wrapper)[0]?.text()).toContain('正式授权 · 共 2 个产品 · 到期 2027-11-01 · 宁德 · 备注：华东子公司')
  })
})

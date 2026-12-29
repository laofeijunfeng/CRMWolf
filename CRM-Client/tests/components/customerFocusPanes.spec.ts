import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { h, nextTick } from 'vue'
import PaperList from '@/components/ui/detail-sheet/PaperList.vue'
import CustomerLicensesPane from '@/components/panels/CustomerLicensesPane.vue'
import CustomerInvoiceTitlesPane from '@/components/panels/CustomerInvoiceTitlesPane.vue'
import CustomerTradePartiesPane from '@/components/panels/CustomerTradePartiesPane.vue'
import CustomerDeploymentsPane from '@/components/panels/CustomerDeploymentsPane.vue'
import CustomerRelationsPane from '@/components/panels/CustomerRelationsPane.vue'
import CustomerMembersPanel from '@/components/panels/CustomerMembersPanel.vue'
import type { CustomerDetailLicenseItem } from '@/utils/licenseStatus'
import type { InvoiceTitleResponse } from '@/api/invoice'

const licenseApplicationApi = vi.hoisted(() => ({ list: vi.fn(), exportDocument: vi.fn() }))
const downloadBlob = vi.hoisted(() => vi.fn())
const clipboard = vi.hoisted(() => ({ copyToClipboard: vi.fn() }))
vi.mock('@/api/licenseApplication', () => ({ default: licenseApplicationApi }))
vi.mock('@/utils/downloadBlob', () => ({ downloadBlob }))
vi.mock('@/utils/clipboard', () => clipboard)

vi.mock('@/components/ui/tooltip', () => ({
  Tooltip: { setup: (_, { slots }) => () => h('div', [slots.default?.(), slots.content?.()]) },
  TooltipTrigger: { setup: (_, { slots }) => () => h('div', slots.default?.()) },
  TooltipContent: { setup: (_, { slots }) => () => h('span', slots.default?.()) },
  TooltipProvider: { setup: (_, { slots }) => () => h('div', slots.default?.()) },
}))
vi.mock('@/composables/useMobileViewport', () => ({ useMobileViewport: () => false }))

const stubs = {
  CopyableText: { props: { value: String, label: String, mono: Boolean }, setup: (props) => () => h('button', { class: 'copyable', type: 'button' }, props.value) },
  FieldHelpTip: { setup: () => () => null },
}

describe('PaperList expansion', () => {
  it('renders the row-expand block only for the expanded row and marks that row aria-expanded', async () => {
    const wrapper = mount(PaperList, {
      props: {
        columns: [{ key: 'a', label: 'A', width: '1fr' }],
        items: [{ id: 'x' }, { id: 'y' }],
        interactive: true,
        expandedId: 'x',
      },
      slots: { row: () => h('span', 'row'), 'row-expand': ({ item }) => h('div', { class: 'expand' }, `expand ${item.id}`) },
    })
    expect(wrapper.findAll('.plist__expander')).toHaveLength(2)
    expect(wrapper.findAll('.expand')).toHaveLength(1)
    expect(wrapper.get('.expand').text()).toBe('expand x')
    expect(wrapper.get('[data-paper-row-id="x"]').attributes('aria-expanded')).toBe('true')
    expect(wrapper.get('[data-paper-row-id="y"]').attributes('aria-expanded')).toBe('false')
    // 收起的那一块不可聚焦
    expect(wrapper.findAll('.plist__expander-inner')[1]?.attributes('inert')).toBe('true')

    await wrapper.setProps({ expandedId: 'y' })
    expect(wrapper.get('.expand').text()).toBe('expand y')
    wrapper.unmount()
  })

  it('renders no expander at all without the row-expand slot', () => {
    const wrapper = mount(PaperList, {
      props: { columns: [{ key: 'a', label: 'A', width: '1fr' }], items: [{ id: 'x' }] },
      slots: { row: () => h('span', 'row') },
    })
    expect(wrapper.find('.plist__expander').exists()).toBe(false)
    wrapper.unmount()
  })
})

const license = (overrides: Partial<CustomerDetailLicenseItem> = {}): CustomerDetailLicenseItem => ({
  product_public_id: 'prd_hifox',
  product_name: 'Hifox',
  license_type: 'OFFICIAL',
  license_is_permanent: false,
  expiry_date: '2099-11-01',
  authorized_users: 100,
  issued_on: '2026-11-03',
  product_is_active: true,
  ...overrides,
})

describe('CustomerLicensesPane', () => {
  it('expands a product row in place, reads the records once and keeps them when another row opens', async () => {
    licenseApplicationApi.list.mockReset().mockResolvedValue([
      { id: 1, product_public_id: 'prd_hifox', application_number: 'LIC-1', license_type: 'OFFICIAL', authorized_users: 100, expiry_date: null, is_permanent: true, status: 'ISSUED', deployment_name: '生产', contract_name: '合同 A' },
      { id: 2, product_public_id: 'prd_apifox', application_number: 'LIC-2', license_type: 'TRIAL', authorized_users: 1, expiry_date: '2027-01-01', is_permanent: false, status: 'DRAFT', deployment_name: null, contract_name: null },
    ])
    const wrapper = mount(CustomerLicensesPane, {
      props: { customerId: 'cus_1', licenses: [license(), license({ product_public_id: 'prd_apifox', product_name: 'Apifox' })], canCreateOpportunity: false, canEditCustomer: false, today: new Date('2026-12-20') },
      global: { stubs },
    })
    expect(wrapper.findAll('.plist__row')).toHaveLength(2)
    expect(wrapper.get('[data-paper-row-id="prd_hifox"]').text()).toContain('Hifox')
    expect(wrapper.get('[data-paper-row-id="prd_hifox"]').text()).toContain('有效')

    await wrapper.get('[data-paper-row-id="prd_hifox"]').trigger('click')
    await flushPromises()
    expect(licenseApplicationApi.list).toHaveBeenCalledTimes(1)
    const records = wrapper.get('[data-testid="customer-license-records-prd_hifox"]')
    expect(records.text()).toContain('申请记录 · Hifox')
    expect(records.text()).toContain('LIC-1')
    expect(records.text()).not.toContain('LIC-2')

    await wrapper.get('[data-paper-row-id="prd_apifox"]').trigger('click')
    await flushPromises()
    expect(licenseApplicationApi.list).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[data-testid="customer-license-records-prd_hifox"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="customer-license-records-prd_apifox"]').text()).toContain('LIC-2')
    wrapper.unmount()
  })

  it('downloads an expanded issued license record with the unified naming format and customer fallback', async () => {
    const blob = new Blob(['docx'])
    downloadBlob.mockReset()
    licenseApplicationApi.exportDocument.mockReset().mockResolvedValue({ blob, contentDisposition: null })
    licenseApplicationApi.list.mockReset().mockResolvedValue([
      { id: 1, product_public_id: 'prd_hifox', application_number: 'LIC-1', license_type: 'OFFICIAL', authorized_users: 100, expiry_date: null, is_permanent: true, status: 'ISSUED', customer_name: null, deployment_name: '生产', contract_name: '合同 A' },
    ])
    const wrapper = mount(CustomerLicensesPane, {
      props: { customerId: 'cus_1', customerName: '星云/制造:科技*有限公司', licenses: [license()], canCreateOpportunity: false, canEditCustomer: false, today: new Date('2026-12-20') },
      global: { stubs },
    })

    await wrapper.get('[data-paper-row-id="prd_hifox"]').trigger('click')
    await flushPromises()
    await wrapper.get('[aria-label="下载 LIC-1"]').trigger('click')
    await flushPromises()

    expect(licenseApplicationApi.exportDocument).toHaveBeenCalledWith(1)
    expect(downloadBlob).toHaveBeenCalledWith(blob, expect.stringMatching(/^私有化部署License-星云制造科技有限公司_\d{8}\.docx$/))
    wrapper.unmount()
  })

  it('offers 发起续费 only for a renewable active product and edit-customer for an unspecified manual license', async () => {
    const wrapper = mount(CustomerLicensesPane, {
      props: {
        customerId: 'cus_1',
        canCreateOpportunity: true,
        canEditCustomer: true,
        today: new Date('2026-12-20'),
        licenses: [
          license(),
          license({ product_public_id: 'prd_perm', product_name: '永久', license_is_permanent: true, expiry_date: null }),
          license({ product_public_id: null, product_name: null }),
          license({ product_public_id: 'prd_stage', product_name: '在途', renewal_opportunity: { stage_name: '方案沟通' } as never }),
        ],
      },
      global: { stubs },
    })
    const row = (id: string) => wrapper.get(`[data-paper-row-id="${id}"]`)
    expect(row('prd_hifox').find('[aria-label="为 Hifox 发起续费"]').exists()).toBe(true)
    expect(row('prd_perm').find('[aria-label^="为"]').exists()).toBe(false)
    expect(row('prd_stage').find('[aria-label^="为"]').exists()).toBe(false)
    expect(row('prd_stage').text()).toContain('方案沟通')
    expect(row('unspecified').find('[aria-label="手工登记的授权，去编辑客户"]').exists()).toBe(true)

    await row('prd_hifox').get('[aria-label="为 Hifox 发起续费"]').trigger('click')
    expect(wrapper.emitted('renew')?.[0]?.[0]).toMatchObject({ product_public_id: 'prd_hifox' })
    // 行尾按钮不冒泡成「展开」
    expect(wrapper.emitted('row-click')).toBeUndefined()
    wrapper.unmount()
  })
})

describe('CustomerInvoiceTitlesPane', () => {
  it('edits, deletes and sets default with the title id and copies the whole billing text', async () => {
    const title: InvoiceTitleResponse = {
      id: 7, customer_id: 'cus_1', title_type: 'COMPANY', title: '星衡智能', taxpayer_id: '91310000MA1FL000X',
      bank_name: '招商银行', bank_account: '6225 0000 0000 0000', address: '上海市浦东新区', phone: '021-12345678',
      is_default: false, created_time: '', last_modified_time: '',
    }
    const wrapper = mount(CustomerInvoiceTitlesPane, {
      props: { titles: [title], canEditTitle: true, canDeleteTitle: true, canSetDefaultTitle: true },
      global: { stubs },
    })
    expect(wrapper.get('.plist__head').text()).toBe('抬头 · 税号开户行 · 账号地址 · 电话操作')
    expect(wrapper.get('.plist__row').text()).toContain('星衡智能')
    expect(wrapper.get('.plist__row').text()).toContain('企业')
    await wrapper.get('[aria-label="将 星衡智能 设为默认发票抬头"]').trigger('click')
    await wrapper.get('[aria-label="编辑发票抬头 星衡智能"]').trigger('click')
    await wrapper.get('[aria-label="删除发票抬头 星衡智能"]').trigger('click')
    await wrapper.get('[aria-label="复制 星衡智能 的全部开票信息"]').trigger('click')
    expect(wrapper.emitted('set-default')).toEqual([[7]])
    expect(wrapper.emitted('edit')).toEqual([[title]])
    expect(wrapper.emitted('delete')).toEqual([[7]])
    expect(clipboard.copyToClipboard).toHaveBeenCalledTimes(1)
    expect(String(clipboard.copyToClipboard.mock.calls[0]?.[0])).toContain('91310000MA1FL000X')
    wrapper.unmount()
  })

  it('copies every billing field on its own, the full value under its own name', async () => {
    clipboard.copyToClipboard.mockReset()
    const wrapper = mount(CustomerInvoiceTitlesPane, {
      props: {
        titles: [{
          id: 8, customer_id: 'cus_1', title_type: 'COMPANY', title: '杭州海康威视数字技术股份有限公司', taxpayer_id: '91330000733796106P',
          bank_name: '中国工商银行股份有限公司杭州高新支行', bank_account: '1202026209900068812', address: '杭州市滨江区阡陌路555号', phone: '0571-88075998',
          is_default: true, created_time: '', last_modified_time: '',
        }],
      },
      // 真的 CopyableText：点的就是用户看到的那五个字段
      global: { stubs: { FieldHelpTip: stubs.FieldHelpTip } },
    })
    const fields = wrapper.findAll('.plist__row .copyable-text')
    expect(fields.map((field) => field.attributes('aria-label'))).toEqual([
      '复制税号 91330000733796106P',
      '复制开户银行 中国工商银行股份有限公司杭州高新支行',
      '复制银行账号 1202026209900068812',
      '复制电话 0571-88075998',
      '复制地址 杭州市滨江区阡陌路555号',
    ])
    for (const field of fields) await field.trigger('click')
    expect(clipboard.copyToClipboard.mock.calls.map(([value, label]) => [label, value])).toEqual([
      ['税号', '91330000733796106P'],
      ['开户银行', '中国工商银行股份有限公司杭州高新支行'],
      ['银行账号', '1202026209900068812'],
      ['电话', '0571-88075998'],
      ['地址', '杭州市滨江区阡陌路555号'],
    ])
    wrapper.unmount()
  })
})

describe('CustomerTradePartiesPane / CustomerDeploymentsPane / CustomerRelationsPane', () => {
  it('names the default party, hides set-default on it and forwards remove / view-customer', async () => {
    const party = { id: 3, is_default: true, invoice_title_count: 2, trade_party: { id: 'cus_other', public_id: 'cus_other', account_name: '华宇智算', city: '杭州', derived_status: 'ACTIVE', derived_status_label: '合作中', license_status: 'NONE', license_is_permanent: false } }
    const wrapper = mount(CustomerTradePartiesPane, { props: { tradeParties: [party as never], canSetDefault: true, canRemove: true, canNavigate: true }, global: { stubs } })
    const row = wrapper.get('.plist__row')
    expect(row.text()).toContain('华宇智算')
    expect(row.text()).toContain('默认')
    expect(row.text()).toContain('杭州')
    expect(row.text()).toContain('2 个')
    expect(row.find('[aria-label^="将"]').exists()).toBe(false)
    await row.get('[aria-label="移除交易主体 华宇智算"]').trigger('click')
    await row.get('button.plist__name').trigger('click')
    expect(wrapper.emitted('remove')).toHaveLength(1)
    expect(wrapper.emitted('view-customer')).toEqual([['cus_other']])
    wrapper.unmount()
  })

  it('deployments: address is copyable, users are counted, delete is gated', async () => {
    const wrapper = mount(CustomerDeploymentsPane, { props: { deployments: [{ id: 1, deployment_name: '生产环境', server_address: '10.0.0.1:8080', authorized_users: null, is_default: true } as never], canDelete: true }, global: { stubs } })
    expect(wrapper.get('.plist__row').text()).toContain('生产环境')
    expect(wrapper.get('.plist__row').text()).toContain('默认')
    expect(wrapper.get('.plist__row').text()).toContain('-')
    await wrapper.get('[aria-label="删除部署信息 生产环境"]').trigger('click')
    expect(wrapper.emitted('delete')).toEqual([[1]])
    wrapper.unmount()
    const readonly = mount(CustomerDeploymentsPane, { props: { deployments: [{ id: 1, deployment_name: '生产环境', server_address: '', is_default: false } as never], canDelete: false }, global: { stubs } })
    expect(readonly.find('[aria-label^="删除部署信息"]').exists()).toBe(false)
    readonly.unmount()
  })

  it('relations: direction chip, license summary, edit / delete / view-customer', async () => {
    const relation = { id: 5, relation_type: 'SUBSIDIARY', direction: 'SUBSIDIARY', remark: '华东子公司', related_customer: { id: 'cus_sub', public_id: 'cus_sub', account_name: '宁德子公司', city: '宁德', derived_status: 'ACTIVE', derived_status_label: '', license_status: 'OFFICIAL', license_expiry_date: '2027-11-01', license_is_permanent: false, license_product_count: 2 } }
    const wrapper = mount(CustomerRelationsPane, { props: { relations: [relation as never], canEdit: true, canDelete: true, canNavigate: true }, global: { stubs } })
    const row = wrapper.get('.plist__row')
    expect(row.text()).toContain('宁德子公司')
    expect(row.text()).toContain('备注：华东子公司')
    expect(row.text()).toContain('正式授权 · 共 2 个产品 · 到期 2027-11-01 · 宁德')
    await row.get('[aria-label="编辑关联 宁德子公司"]').trigger('click')
    await row.get('[aria-label="解除关联 宁德子公司"]').trigger('click')
    await row.get('button.plist__name').trigger('click')
    expect(wrapper.emitted('edit')).toHaveLength(1)
    expect(wrapper.emitted('delete')).toHaveLength(1)
    expect(wrapper.emitted('view-customer')).toEqual([['cus_sub']])
    wrapper.unmount()
  })
})

describe('CustomerMembersPanel paper mode', () => {
  it('draws the paper table without the group title and keeps row actions behind can_manage', () => {
    const member = (id: number, canManage: boolean) => ({ id, customer_id: 'cus_1', user_id: `u${id}`, member_role: 'SALES', access_level: 'EDIT', remark: '华东', created_time: '2026-10-01T00:00:00', updated_time: '', can_manage: canManage, user_info: { id: `u${id}`, name: '周远' } })
    const wrapper = mount(CustomerMembersPanel, {
      props: { customerId: 'cus_1', members: [member(1, true), member(2, false)] as never, canManageMembers: true, paper: true },
      global: { stubs },
    })
    expect(wrapper.find('.grp__title').exists()).toBe(false)
    expect(wrapper.get('[data-testid="customer-members-paper"]').text()).toContain('成员权限加入时间操作')
    const rows = wrapper.findAll('.plist__row')
    expect(rows[0]?.text()).toContain('周远')
    expect(rows[0]?.text()).toContain('销售 · 华东')
    expect(rows[0]?.text()).toContain('可编辑客户')
    expect(rows[0]?.find('[aria-label="编辑成员 周远"]').exists()).toBe(true)
    expect(rows[1]?.find('[aria-label="编辑成员 周远"]').exists()).toBe(false)
    wrapper.unmount()
  })
})

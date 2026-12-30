import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import CampaignInlineCell from '@/components/campaigns/CampaignInlineCell.vue'
import EntityCampaignBacklinkBar from '@/components/campaigns/EntityCampaignBacklinkBar.vue'
import {
  buildCampaignFocusRoute,
  formatCampaignBatchReceipt,
  formatCampaignColumnsPreview,
} from '@/components/campaigns/campaignUtils'
import { canAccessBusinessPath, canShowBusinessNavItem } from '@/businessNavigation'

const getEntityBacklinksMock = vi.hoisted(() => vi.fn())
const toastErrorMock = vi.hoisted(() => vi.fn())

vi.mock('vue-sonner', () => ({
  toast: {
    error: toastErrorMock,
    success: vi.fn(),
    info: vi.fn(),
  },
}))

vi.mock('vue-router', () => ({
  RouterLink: {
    props: { to: { type: [String, Object], required: true } },
    template: '<a :data-to="JSON.stringify(to)"><slot /></a>',
  },
}))

vi.mock('@/api/campaignList', () => ({
  campaignListApi: {
    getEntityBacklinks: getEntityBacklinksMock,
  },
}))

describe('campaignUtils', () => {
  it('formats deduplicated batch add receipt with entity unit', () => {
    expect(
      formatCampaignBatchReceipt({
        campaign_list_id: 'cml_1',
        campaign_list_name: 'Q2 老客户续费攻坚',
        entity_type: 'CUSTOMER',
        total_requested: 4,
        added_count: 3,
        skipped_count: 1,
        rejected_count: 0,
        visible_item_count: 18,
        results: [],
      }),
    ).toBe('「Q2 老客户续费攻坚」：成功加入 3 家，跳过 1 家已在清单中')
  })

  it('formats custom columns preview and focus route', () => {
    expect(
      formatCampaignColumnsPreview({
        columns: [
          { id: 'cmc_1', column_key: 'progress', name: '攻坚进度', field_type: 'SINGLE_SELECT', sort_order: 0, options: [] },
          { id: 'cmc_2', column_key: 'blocker', name: '本周卡点', field_type: 'SHORT_TEXT', sort_order: 1, options: [] },
          { id: 'cmc_3', column_key: 'exec', name: '介入高管', field_type: 'TEAM_MEMBER', sort_order: 2, options: [] },
        ],
      }),
    ).toBe('攻坚进度（单选）、本周卡点（短文本）、介入高管（成员）')

    expect(buildCampaignFocusRoute('cml_abc', 'cus_123')).toEqual({
      path: '/campaigns',
      query: { list: 'cml_abc', focus: 'cus_123' },
    })
  })

  it('formats DEAL_JOURNEY batch receipt and allows pure customer collaborators to navigate to /campaigns', () => {
    expect(
      formatCampaignBatchReceipt({
        campaign_list_id: 'cml_dj',
        campaign_list_name: 'Q2 华东大单冲刺',
        entity_type: 'DEAL_JOURNEY',
        total_requested: 3,
        added_count: 2,
        skipped_count: 1,
        rejected_count: 0,
        visible_item_count: 12,
        results: [],
      }),
    ).toBe('「Q2 华东大单冲刺」：成功加入 2 个，跳过 1 个已在清单中')

    const noPerms = (): boolean => false
    expect(canAccessBusinessPath('/campaigns', noPerms)).toBe(true)
    expect(canShowBusinessNavItem('/campaigns', noPerms)).toBe(false)
  })
})

describe('EntityCampaignBacklinkBar', () => {
  let wrappers: VueWrapper[] = []

  beforeEach(() => {
    vi.clearAllMocks()
  })

  afterEach(() => {
    wrappers.forEach((w) => w.unmount())
    wrappers = []
  })

  it('renders active campaign pills and navigates to focused row on click', async () => {
    getEntityBacklinksMock.mockResolvedValue({
      entity_type: 'CUSTOMER',
      entity_public_id: 'cus_hanhai',
      archived_count: 1,
      active_lists: [
        {
          campaign_list_id: 'cml_renewal',
          campaign_list_name: 'Q2 老客户续费攻坚',
          entity_type: 'CUSTOMER',
          scope: 'TEAM',
          item_id: 'cmi_1',
          entity_public_id: 'cus_hanhai',
          primary_status_label: '报价中',
          primary_status_tone: 'info',
          secondary_tag_label: '需总监介入',
          secondary_tag_tone: 'warning',
          blocker_text: '客户要求按 200 坐席保底价再降 8%',
          blocker_column_name: '本周卡点',
          tags: [],
          updated_time: '2026-12-28T10:00:00',
        },
      ],
    })

    const wrapper = mount(EntityCampaignBacklinkBar, {
      props: { entityType: 'CUSTOMER', entityId: 'cus_hanhai' },
    })
    wrappers.push(wrapper)
    await flushPromises()

    expect(wrapper.find('[data-testid="entity-campaign-backlink-bar"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('Q2 老客户续费攻坚')
    expect(wrapper.text()).toContain('报价中')
    expect(wrapper.text()).toContain('需总监介入')
    expect(wrapper.text()).toContain('客户要求按 200 坐席保底价再降 8%')
    expect(wrapper.text()).toContain('已归档历史清单（1）')

    const pill = wrapper.get('[data-testid="campaign-backlink-pill-cml_renewal"]')
    expect(JSON.parse(pill.attributes('data-to') ?? 'null')).toEqual({
      path: '/campaigns',
      query: { list: 'cml_renewal', focus: 'cus_hanhai' },
    })
    await pill.trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['cml_renewal']])
  })

  it('hides bar when readonly, embedded, or no active lists remain', async () => {
    getEntityBacklinksMock.mockResolvedValue({
      entity_type: 'CUSTOMER',
      entity_public_id: 'cus_archived_only',
      archived_count: 2,
      active_lists: [],
    })

    const wEmpty = mount(EntityCampaignBacklinkBar, {
      props: { entityType: 'CUSTOMER', entityId: 'cus_archived_only' },
    })
    wrappers.push(wEmpty)
    await flushPromises()
    expect(wEmpty.find('[data-testid="entity-campaign-backlink-bar"]').exists()).toBe(false)

    const wReadonly = mount(EntityCampaignBacklinkBar, {
      props: { entityType: 'CUSTOMER', entityId: 'cus_hanhai', readonly: true },
    })
    wrappers.push(wReadonly)
    await flushPromises()
    expect(getEntityBacklinksMock).toHaveBeenCalledTimes(1)
    expect(wReadonly.find('[data-testid="entity-campaign-backlink-bar"]').exists()).toBe(false)
  })

  it('renders DEAL_JOURNEY backlink with sourceHint and semantic primary status tone', async () => {
    getEntityBacklinksMock.mockResolvedValue({
      entity_type: 'DEAL_JOURNEY',
      entity_public_id: 'djy_huadong',
      archived_count: 0,
      active_lists: [
        {
          campaign_list_id: 'cml_sprint',
          campaign_list_name: 'Q2 华东大单冲刺',
          entity_type: 'DEAL_JOURNEY',
          scope: 'TEAM',
          item_id: 'cmi_dj',
          entity_public_id: 'djy_huadong',
          primary_status_label: '有延期风险',
          primary_status_tone: 'danger',
          secondary_tag_label: null,
          secondary_tag_tone: 'neutral',
          blocker_text: '客户要求本月底前上线并签补充协议',
          blocker_column_name: '本周卡点',
          tags: [],
          updated_time: '2026-12-30T10:00:00',
        },
      ],
    })

    const wrapper = mount(EntityCampaignBacklinkBar, {
      props: {
        entityType: 'DEAL_JOURNEY',
        entityId: 'djy_huadong',
        sourceHint: '来自所属业务旅程',
      },
    })
    wrappers.push(wrapper)
    await flushPromises()

    expect(wrapper.get('[data-testid="campaign-backlink-source-hint"]').text()).toContain('来自所属业务旅程')
    const pill = wrapper.get('[data-testid="campaign-backlink-pill-cml_sprint"]')
    expect(pill.html()).toContain('text-tone-danger')
    expect(JSON.parse(pill.attributes('data-to') ?? 'null')).toEqual({
      path: '/campaigns',
      query: { list: 'cml_sprint', focus: 'djy_huadong' },
    })
  })
})

describe('CampaignInlineCell', () => {
  let wrappers: VueWrapper[] = []

  beforeEach(() => {
    vi.clearAllMocks()
  })

  afterEach(() => {
    wrappers.forEach((w) => w.unmount())
    wrappers = []
  })

  it('surfaces backend 409 read-only detail instead of generic version conflict copy', async () => {
    const onSave = vi.fn().mockRejectedValue({
      response: {
        status: 409,
        data: { detail: '已归档的专题清单为只读状态，不可修改专属列' },
      },
    })

    const wrapper = mount(CampaignInlineCell, {
      props: {
        column: {
          id: 'cmc_text',
          column_key: 'weekly_blocker',
          name: '本周卡点',
          field_type: 'SHORT_TEXT',
          sort_order: 0,
          options: [],
        },
        value: '旧卡点',
        display: { label: '旧卡点', tone: 'neutral', is_legacy_option: false },
        editable: true,
        onSave,
        testId: 'cell-blocker',
      },
    })
    wrappers.push(wrapper)

    await wrapper.get('[data-testid="cell-blocker-trigger"]').trigger('click')
    const input = wrapper.get('[data-testid="cell-blocker-input"]')
    await input.setValue('新卡点')
    await input.trigger('keydown', { key: 'Enter' })
    await flushPromises()

    expect(onSave).toHaveBeenCalledTimes(1)
    expect(toastErrorMock).toHaveBeenCalledWith('已归档的专题清单为只读状态，不可修改专属列')
  })

  it('supports SINGLE_SELECT option picking and clearing through InlineEditCell', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    const wrapper = mount(CampaignInlineCell, {
      attachTo: document.body,
      props: {
        column: {
          id: 'cmc_select',
          column_key: 'renewal_intent',
          name: '续费意向',
          field_type: 'SINGLE_SELECT',
          sort_order: 0,
          options: [
            { value: 'risk', label: '有风险', tone: 'danger' },
            { value: 'locked', label: '已锁定续费', tone: 'success' },
          ],
        },
        value: 'risk',
        display: { label: '有风险', tone: 'danger', is_legacy_option: false },
        editable: true,
        onSave,
        testId: 'cell-intent',
      },
    })
    wrappers.push(wrapper)

    await wrapper.get('[data-testid="cell-intent-trigger"]').trigger('click')
    await flushPromises()
    document.body.querySelector<HTMLButtonElement>('[data-testid="cell-intent-opt-locked"]')?.click()
    await flushPromises()
    expect(onSave).toHaveBeenCalledWith('locked')

    await wrapper.get('[data-testid="cell-intent-trigger"]').trigger('click')
    await flushPromises()
    document.body.querySelector<HTMLButtonElement>('[data-testid="cell-intent-clear"]')?.click()
    await flushPromises()
    expect(onSave).toHaveBeenCalledWith(null)
  })

  it('renders PersonAvatar with real avatarUrl and supports member search for TEAM_MEMBER columns', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    const wrapper = mount(CampaignInlineCell, {
      attachTo: document.body,
      props: {
        column: {
          id: 'cmc_member',
          column_key: 'support_owner',
          name: '协同支持',
          field_type: 'TEAM_MEMBER',
          sort_order: 1,
          options: [],
        },
        value: 'u_1',
        display: {
          label: '周明哲',
          tone: 'neutral',
          is_legacy_option: false,
          member: {
            id: 'u_1',
            name: '周明哲',
            avatar_url: 'https://cdn.example.com/zhou.png',
            is_active: true,
          },
        },
        teamMembers: [
          { id: 'u_1', name: '周明哲', avatar_url: 'https://cdn.example.com/zhou.png', is_active: true },
          { id: 'u_2', name: '苏晚晴', avatar_url: 'https://cdn.example.com/su.png', is_active: true },
        ],
        editable: true,
        onSave,
        testId: 'cell-support',
      },
    })
    wrappers.push(wrapper)

    const avatarComp = wrapper.findComponent({ name: 'PersonAvatar' })
    expect(avatarComp.exists()).toBe(true)
    expect(avatarComp.props('avatarUrl')).toBe('https://cdn.example.com/zhou.png')

    await wrapper.get('[data-testid="cell-support-trigger"]').trigger('click')
    await flushPromises()
    const searchInput = document.body.querySelector<HTMLInputElement>('[data-testid="cell-support-search"]')
    expect(searchInput).not.toBeNull()
    if (searchInput) {
      searchInput.value = '苏晚晴'
      searchInput.dispatchEvent(new Event('input'))
    }
    await flushPromises()
    expect(document.body.querySelector('[data-testid="cell-support-member-u_1"]')).toBeNull()
    document.body.querySelector<HTMLButtonElement>('[data-testid="cell-support-member-u_2"]')?.click()
    await flushPromises()
    expect(onSave).toHaveBeenCalledWith('u_2')
  })

  it('keeps archived/readonly cells non-editable without firing onSave', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    const wrapper = mount(CampaignInlineCell, {
      props: {
        column: {
          id: 'cmc_select',
          column_key: 'renewal_intent',
          name: '续费意向',
          field_type: 'SINGLE_SELECT',
          sort_order: 0,
          options: [{ value: 'risk', label: '有风险', tone: 'danger' }],
        },
        value: 'risk',
        display: { label: '有风险', tone: 'danger', is_legacy_option: false },
        editable: false,
        disabledReason: '已归档清单为只读状态，恢复后可继续编辑',
        onSave,
        testId: 'cell-readonly',
      },
    })
    wrappers.push(wrapper)

    expect(wrapper.find('[data-testid="cell-readonly-trigger"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="cell-readonly-readonly"]').exists()).toBe(true)
    expect(onSave).not.toHaveBeenCalled()
  })
})

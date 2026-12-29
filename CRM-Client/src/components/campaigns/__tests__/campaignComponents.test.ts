import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import CampaignInlineCell from '@/components/campaigns/CampaignInlineCell.vue'
import EntityCampaignBacklinkBar from '@/components/campaigns/EntityCampaignBacklinkBar.vue'
import {
  buildCampaignFocusRoute,
  formatCampaignBatchReceipt,
  formatCampaignColumnsPreview,
} from '@/components/campaigns/campaignUtils'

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
})

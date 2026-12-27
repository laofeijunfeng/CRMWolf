import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref, type Ref } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import GlobalSearchModal from '@/components/global-search/GlobalSearchModal.vue'
import type { PermissionResponse } from '@/schemas/auth'
import { useApprovalStore } from '@/stores/approval'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { useGlobalSearchStore } from '@/stores/globalSearch'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { takeAssistantSearchPrompt } from '@/components/sales-assistant/assistantSearchPrompt'

const routerMock = vi.hoisted(() => ({
  push: vi.fn().mockResolvedValue(undefined),
}))

const apiMocks = vi.hoisted(() => ({
  quickSearch: vi.fn(),
  searchActivities: vi.fn(),
  listRecentViews: vi.fn(),
  recordRecentView: vi.fn().mockResolvedValue({ recorded: true }),
}))

const conversationApiMock = vi.hoisted(() => ({
  createConversation: vi.fn().mockResolvedValue({ public_id: 'conv_new_01' }),
}))

vi.mock('vue-router', () => ({
  useRouter: (): typeof routerMock => routerMock,
}))

vi.mock('@/api/globalSearch', () => ({
  globalSearchApi: apiMocks,
}))

vi.mock('@/api/assistantConversations', () => ({
  assistantConversationsApi: conversationApiMock,
}))

const mobileViewportRef = ref(false)

vi.mock('@/composables/useMobileViewport', () => ({
  useMobileViewport: (): Ref<boolean> => mobileViewportRef,
}))

const makePermission = (code: string): PermissionResponse => ({
  id: 1,
  code,
  name: code,
  resource: code.split(':')[0] ?? code,
  action: 'view',
})

const dialogStubs = {
  Dialog: {
    props: ['open'],
    template: '<div v-if="open" data-test-dialog><slot /></div>',
  },
  DialogContent: {
    inheritAttrs: false,
    template: '<div data-test-dialog-content><slot /></div>',
  },
  DialogTitle: { template: '<div><slot /></div>' },
  DialogDescription: { template: '<div><slot /></div>' },
  Teleport: true,
}

describe('GlobalSearchModal', () => {
  beforeEach(() => {
    mobileViewportRef.value = false
    vi.useFakeTimers()
    vi.clearAllMocks()
    window.sessionStorage.clear()
    const pinia = createPinia()
    setActivePinia(pinia)

    apiMocks.listRecentViews.mockResolvedValue({
      items: [
        {
          entity_type: 'customer',
          entity_id: 'cus_yunshan01',
          open_target_type: 'customer',
          open_target_id: 'cus_yunshan01',
          open_customer_id: null,
          title: '云杉智算科技有限公司',
          subtitle: '客户 · 北京 · 王销售',
          code: null,
          badge: null,
          monogram: '云',
          viewed_at: new Date().toISOString(),
        },
      ],
    })
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  const mountModal = (
    permissionCodes: string[] = ['customer:view:all', 'contract:view:all'],
  ): VueWrapper => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const permStore = usePermissionStore()
    permStore.loadState = 'ready'
    permStore.permissions = permissionCodes.map(makePermission)

    const approvalStore = useApprovalStore()
    approvalStore.pendingCount = 3
    const confirmationStore = useFollowUpConfirmationStore()
    confirmationStore.pendingCount = 5

    return mount(GlobalSearchModal, {
      global: {
        plugins: [pinia],
        stubs: dialogStubs,
      },
    })
  }

  it('renders zero-input recent views and permission-gated quick pages with live badges', async () => {
    const wrapper = mountModal(['customer:view:all', 'contract:view:own'])
    const searchStore = useGlobalSearchStore()
    searchStore.openModal()
    await flushPromises()

    expect(apiMocks.listRecentViews).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).toContain('最近看过')
    expect(wrapper.text()).toContain('云杉智算科技有限公司')
    expect(wrapper.text()).toContain('审批中心')
    expect(wrapper.text()).toContain('3 条待我审批')
    expect(wrapper.text()).toContain('客户追踪')
    expect(wrapper.text()).toContain('5 条待确认')
    expect(wrapper.text()).toContain('销售助手')
    expect(wrapper.text()).toContain('支持拼音首字母，如 yskj')
    expect(wrapper.find('[role="tablist"]').exists()).toBe(true)
  })
  it('debounces Tier-1 quick search, never auto-calls activities while typing, and opens detail sheet in place', async () => {
    apiMocks.quickSearch.mockResolvedValue({
      query: '云杉',
      selected_type: 'all',
      counts: { all: 2, customer: 1, contact: 1, opportunity: 0, contract: 0, invoice: 0 },
      groups: [
        {
          entity_type: 'customer',
          label: '客户',
          total: 1,
          items: [
            {
              entity_type: 'customer',
              entity_id: 'cus_yunshan01',
              open_target_type: 'customer',
              open_target_id: 'cus_yunshan01',
              title: '云杉智算科技有限公司',
              title_highlights: [{ start: 0, end: 2 }],
              matched_alias: '云杉科技',
              matched_alias_highlights: [{ start: 0, end: 2 }],
              subtitle_parts: [{ text: '北京', highlights: [], mono: false }],
              badge: { label: '授权剩 12 天', tone: 'warning' },
              monogram: '云',
            },
          ],
        },
        {
          entity_type: 'contact',
          label: '联系人',
          total: 1,
          items: [
            {
              entity_type: 'contact',
              entity_id: '301',
              open_target_type: 'customer',
              open_target_id: 'cus_yunshan01',
              open_hint: '打开所属客户',
              title: '张伟',
              title_highlights: [],
              title_tag: '主联系人',
              subtitle_parts: [
                { text: '云杉智算科技有限公司', highlights: [{ start: 0, end: 2 }], mono: false },
                { text: '138****6621', highlights: [], mono: true },
              ],
              monogram: '张',
            },
          ],
        },
      ],
    })

    const wrapper = mountModal()
    const searchStore = useGlobalSearchStore()
    searchStore.openModal()
    await flushPromises()

    const input = wrapper.get('input[aria-label="全站搜索"]')
    await input.setValue('云杉')
    expect(apiMocks.quickSearch).not.toHaveBeenCalled()

    vi.advanceTimersByTime(160)
    await flushPromises()

    expect(apiMocks.quickSearch).toHaveBeenCalledTimes(1)
    expect(apiMocks.searchActivities).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('云杉智算科技有限公司')
    expect(wrapper.text()).toContain('主联系人')
    expect(wrapper.text()).toContain('138****6621')

    await input.trigger('keydown', { key: 'ArrowDown' })
    await input.trigger('keydown', { key: 'Enter' })
    await flushPromises()

    expect(searchStore.modalOpen).toBe(false)
    expect(searchStore.activeSheet).toEqual({
      type: 'customer',
      customerId: 'cus_yunshan01',
      targetPanel: 'customer-info',
      targetActivityId: null,
    })
    expect(apiMocks.recordRecentView).toHaveBeenCalledWith('contact', '301')
    expect(routerMock.push).not.toHaveBeenCalled()
  })

  it('triggers Tier-2 activity search on-demand and opens customer timeline at targetActivityId', async () => {
    apiMocks.quickSearch.mockResolvedValue({
      query: '私有化部署',
      selected_type: 'all',
      counts: { all: 0, customer: 0, contact: 0, opportunity: 0, contract: 0, invoice: 0 },
      groups: [],
    })
    apiMocks.searchActivities.mockResolvedValue({
      query: '私有化部署',
      mode_used: 'hybrid',
      degraded_reason: null,
      scope_label: '仅含你有权查看的客户',
      total: 1,
      items: [
        {
          activity_id: 901,
          customer_public_id: 'cus_yunshan01',
          customer_name: '云杉智算科技有限公司',
          customer_monogram: '云',
          activity_kind: 'ONLINE_MEETING',
          activity_kind_label: '会议纪要',
          is_meeting: true,
          match_source: 'semantic',
          occurred_at: '2026-12-18T15:00:00',
          author_name: '王销售',
          snippet: '确认私有化部署方案，二期预算约48万',
          highlight_terms: ['私有化部署'],
        },
      ],
    })

    const wrapper = mountModal()
    const searchStore = useGlobalSearchStore()
    searchStore.openModal()
    await flushPromises()

    const input = wrapper.get('input[aria-label="全站搜索"]')
    await input.setValue('私有化部署')
    vi.advanceTimersByTime(160)
    await flushPromises()

    expect(apiMocks.searchActivities).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('未找到与「私有化部署」相关的单据')

    await input.trigger('keydown', { key: 'Enter' })
    await flushPromises()

    expect(apiMocks.searchActivities).toHaveBeenCalledWith(
      expect.objectContaining({ q: '私有化部署' }),
    )
    expect(wrapper.text()).toContain('会议纪要')
    expect(wrapper.text()).toContain('语义相近')

    await input.trigger('keydown', { key: 'Enter' })
    expect(searchStore.activeSheet).toEqual({
      type: 'customer',
      customerId: 'cus_yunshan01',
      targetPanel: 'followup',
      targetActivityId: 901,
    })
  })

  it('hands off 0-hit query to a new Sales Assistant conversation with stashed prefill text', async () => {
    apiMocks.quickSearch.mockResolvedValue({
      query: '这个季度哪些客户预算超过50万',
      selected_type: 'all',
      counts: { all: 0, customer: 0, contact: 0, opportunity: 0, contract: 0, invoice: 0 },
      groups: [],
    })

    const wrapper = mountModal()
    const searchStore = useGlobalSearchStore()
    searchStore.openModal()
    await flushPromises()

    await wrapper.get('input[aria-label="全站搜索"]').setValue('这个季度哪些客户预算超过50万')
    vi.advanceTimersByTime(160)
    await flushPromises()

    const handoffBtn = wrapper
      .findAll('button')
      .find(btn => btn.text().includes('去销售助手问'))
    expect(handoffBtn).toBeDefined()
    if (handoffBtn !== undefined) {
      await handoffBtn.trigger('click')
    }
    await flushPromises()

    expect(conversationApiMock.createConversation).toHaveBeenCalledTimes(1)
    expect(routerMock.push).toHaveBeenCalledWith({
      path: '/assistant',
      query: { c: 'conv_new_01' },
    })
    expect(takeAssistantSearchPrompt()).toBe('这个季度哪些客户预算超过50万')
  })

  it('resets modal and activeSheet when teamStore.switchRevision increments', async () => {
    mountModal()
    const searchStore = useGlobalSearchStore()
    const teamStore = useTeamStore()
    searchStore.openCustomerSheet('cus_yunshan01')
    searchStore.openModal()
    expect(searchStore.modalOpen).toBe(true)
    expect(searchStore.activeSheet).not.toBeNull()

    teamStore.switchRevision += 1
    await flushPromises()

    expect(searchStore.modalOpen).toBe(false)
    expect(searchStore.activeSheet).toBeNull()
  })

  it('does not open stale previous results when pressing Enter before debounce settles, and footer CTA clicks open item', async () => {
    apiMocks.quickSearch
      .mockResolvedValueOnce({
        query: '云',
        selected_type: 'all',
        counts: { all: 1, customer: 1, contact: 0, opportunity: 0, contract: 0, invoice: 0 },
        groups: [
          {
            entity_type: 'customer',
            label: '客户',
            total: 1,
            items: [
              {
                entity_type: 'customer',
                entity_id: 'cus_old',
                open_target_type: 'customer',
                open_target_id: 'cus_old',
                title: '旧客户',
                title_highlights: [],
                subtitle_parts: [],
                monogram: '旧',
              },
            ],
          },
        ],
      })
      .mockResolvedValueOnce({
        query: '云杉',
        selected_type: 'all',
        counts: { all: 1, customer: 1, contact: 0, opportunity: 0, contract: 0, invoice: 0 },
        groups: [
          {
            entity_type: 'customer',
            label: '客户',
            total: 1,
            items: [
              {
                entity_type: 'customer',
                entity_id: 'cus_yunshan01',
                open_target_type: 'customer',
                open_target_id: 'cus_yunshan01',
                title: '云杉智算科技有限公司',
                title_highlights: [],
                subtitle_parts: [],
                monogram: '云',
              },
            ],
          },
        ],
      })

    const wrapper = mountModal()
    const searchStore = useGlobalSearchStore()
    searchStore.openModal()
    await flushPromises()

    const input = wrapper.get('input[aria-label="全站搜索"]')
    await input.setValue('云')
    vi.advanceTimersByTime(160)
    await flushPromises()
    expect(apiMocks.quickSearch).toHaveBeenCalledTimes(1)

    // Type further and immediately hit Enter before 150ms debounce fires
    await input.setValue('云杉')
    await input.trigger('keydown', { key: 'Enter' })
    await flushPromises()

    // Must NOT have opened the stale 'cus_old' item; instead flushed search for '云杉'
    expect(searchStore.activeSheet).toBeNull()
    expect(apiMocks.quickSearch).toHaveBeenCalledTimes(2)
    expect(apiMocks.quickSearch).toHaveBeenLastCalledWith(
      expect.objectContaining({ q: '云杉' }),
    )

    // Now clicking the footer primary button opens the fresh item
    const primaryBtn = wrapper.get('[data-testid="gs-footer-primary-btn"]')
    await primaryBtn.trigger('click')
    expect(searchStore.activeSheet).toEqual({
      type: 'customer',
      customerId: 'cus_yunshan01',
      targetPanel: null,
      targetActivityId: null,
    })
  })

  it('mounts dedicated GlobalSearchMobilePage on mobile viewport with 2-line curated cards and floating follow-up bar', async () => {
    mobileViewportRef.value = true
    apiMocks.quickSearch.mockResolvedValue({
      query: '客路',
      selected_type: 'all',
      counts: { all: 3, customer: 0, contact: 1, opportunity: 0, contract: 1, invoice: 1 },
      groups: [
        {
          entity_type: 'contact',
          label: '联系人',
          total: 1,
          items: [
            {
              entity_type: 'contact',
              entity_id: '401',
              open_target_type: 'customer',
              open_target_id: 'cus_kelu01',
              open_hint: '打开所属客户',
              title: '孔先生',
              title_highlights: [],
              title_tag: '主联系人',
              subtitle_parts: [
                { text: '深圳市客路网络科技有限公司', highlights: [{ start: 3, end: 5 }], mono: false },
                { text: '138****9327', highlights: [], mono: true },
              ],
              monogram: '孔',
            },
          ],
        },
        {
          entity_type: 'invoice',
          label: '发票',
          total: 1,
          items: [
            {
              entity_type: 'invoice',
              entity_id: '501',
              open_target_type: 'invoice',
              open_target_id: '501',
              title: '深圳市客路网络科技有限公司',
              title_highlights: [{ start: 3, end: 5 }],
              code: 'INV202607050001',
              code_highlights: [],
              subtitle_parts: [
                { text: '深圳市客路网络科技有限公司', highlights: [{ start: 3, end: 5 }], mono: false },
                { text: '深圳市客路网络科技有限公司-200人1年订阅-合同', highlights: [{ start: 3, end: 5 }], mono: false },
                { text: '¥67,500', highlights: [], mono: true },
                { text: '开票 2026-07-06', highlights: [], mono: false },
              ],
              badge: { label: '已开票', tone: 'success' },
            },
          ],
        },
      ],
    })
    apiMocks.searchActivities.mockResolvedValue({
      query: '客路',
      mode_used: 'hybrid',
      degraded_reason: null,
      scope_label: '含全部客户',
      total: 1,
      items: [
        {
          activity_id: 991,
          customer_public_id: 'cus_kelu01',
          customer_name: '深圳市客路网络科技有限公司',
          customer_monogram: '深',
          activity_kind: 'PHONE_FOLLOW_UP',
          activity_kind_label: '跟进记录',
          is_meeting: false,
          occurred_at: '2026-12-10T10:00:00Z',
          author_name: 'Eddie',
          match_source: 'keyword',
          snippet: '确认客路今年私有化扩容计划',
          highlight_terms: ['客路'],
        },
      ],
    })

    const wrapper = mountModal()
    const searchStore = useGlobalSearchStore()
    searchStore.openModal()
    await flushPromises()

    // Desktop Dialog must NOT be mounted on mobile; dedicated mobile page mounts instead
    expect(wrapper.find('[data-test-dialog]').exists()).toBe(false)
    const mobilePage = wrapper.get('[data-testid="mobile-global-search-page"]')
    expect(mobilePage.text()).toContain('最近看过')
    expect(mobilePage.text()).toContain('常用页面直达')

    const input = mobilePage.get('input[aria-label="全站搜索"]')
    await input.setValue('客路')
    vi.advanceTimersByTime(160)
    await flushPromises()

    expect(mobilePage.text()).toContain('所属客户')
    expect(mobilePage.text()).toContain('138****9327')
    expect(mobilePage.text()).toContain('INV202607050001')
    expect(mobilePage.text()).toContain('¥67,500')
    expect(mobilePage.text()).not.toContain('200人1年订阅-合同')
    expect(apiMocks.searchActivities).not.toHaveBeenCalled()

    // Tap floating bottom follow-up bar -> runs Tier-2 on demand
    await mobilePage.get('[data-testid="mobile-gs-activities-bar"]').trigger('click')
    await flushPromises()
    expect(apiMocks.searchActivities).toHaveBeenCalledWith(expect.objectContaining({ q: '客路' }))
    expect(mobilePage.text()).toContain('确认客路今年私有化扩容计划')
  })

  it('flushes debounce on mobile keyboard submit, hides floating dock on 0-hit, and preserves body scroll lock on sheet handoff', async () => {
    mobileViewportRef.value = true
    apiMocks.quickSearch
      .mockResolvedValueOnce({
        query: '不存在的单据',
        selected_type: 'all',
        counts: { all: 0, customer: 0, contact: 0, opportunity: 0, contract: 0, invoice: 0 },
        groups: [],
      })
      .mockResolvedValueOnce({
        query: '客路',
        selected_type: 'all',
        counts: { all: 1, customer: 1, contact: 0, opportunity: 0, contract: 0, invoice: 0 },
        groups: [
          {
            entity_type: 'customer',
            label: '客户',
            total: 1,
            items: [
              {
                entity_type: 'customer',
                entity_id: 'cus_kelu01',
                open_target_type: 'customer',
                open_target_id: 'cus_kelu01',
                title: '深圳市客路网络科技有限公司',
                title_highlights: [{ start: 3, end: 5 }],
                subtitle_parts: [{ text: '华东', highlights: [], mono: false }],
                monogram: '深',
              },
            ],
          },
        ],
      })

    document.body.style.overflow = ''
    const wrapper = mountModal()
    const searchStore = useGlobalSearchStore()
    searchStore.openModal()
    await flushPromises()
    expect(document.body.style.overflow).toBe('hidden')

    const mobilePage = wrapper.get('[data-testid="mobile-global-search-page"]')
    const input = mobilePage.get('input[aria-label="全站搜索"]')
    const form = mobilePage.get('form')

    // Submit before 150ms debounce fires -> must flush immediately without waiting for timer
    await input.setValue('不存在的单据')
    await form.trigger('submit')
    await flushPromises()
    expect(apiMocks.quickSearch).toHaveBeenCalledTimes(1)
    expect(apiMocks.quickSearch).toHaveBeenLastCalledWith(expect.objectContaining({ q: '不存在的单据' }))

    // On 0-hit, empty card carries both CTAs and floating bottom dock must NOT duplicate it
    expect(mobilePage.find('[data-testid="mobile-gs-activities-bar"]').exists()).toBe(false)

    // Search a hit and tap card -> hands off to DetailSheet without wiping body scroll lock
    await input.setValue('客路')
    await form.trigger('submit')
    await flushPromises()
    expect(mobilePage.find('[data-testid="mobile-gs-activities-bar"]').exists()).toBe(true)

    await mobilePage.get('[role="option"]').trigger('click')
    await flushPromises()
    expect(searchStore.activeSheet).toEqual({
      type: 'customer',
      customerId: 'cus_kelu01',
      targetPanel: null,
      targetActivityId: null,
    })
    expect(document.body.style.overflow).toBe('hidden')
    document.body.style.overflow = ''
  })
})

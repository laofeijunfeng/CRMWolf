import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref, type Ref } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { ClipboardCheck, ListChecks, Stamp } from 'lucide-vue-next'
import GlobalSearchModal from '@/components/global-search/GlobalSearchModal.vue'
import { recentEntityIcon } from '@/components/global-search/useGlobalSearchSession'
import type { PermissionResponse } from '@/schemas/auth'
import { useApprovalStore } from '@/stores/approval'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { useGlobalSearchStore } from '@/stores/globalSearch'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { takeAssistantSearchPrompt } from '@/components/sales-assistant/assistantSearchPrompt'
import { ENTITY_TYPE_ICONS } from '@/utils/entityIcons'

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
    props: ['size', 'elevated', 'hideClose'],
    inheritAttrs: false,
    template: '<div data-test-dialog-content :data-size="size" :data-elevated="String(Boolean(elevated))"><slot /></div>',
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
    confirmationStore.urgentSummaryLoaded = true
    confirmationStore.urgentSummary.urgent_count = 5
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
    expect(wrapper.text()).toContain('待办中心')
    expect(wrapper.text()).toContain('5 条急项')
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

    // Mobile mounts dedicated GlobalSearchMobilePage inside full-screen elevated DialogContent
    const dialogContent = wrapper.get('[data-test-dialog-content]')
    expect(dialogContent.attributes('data-size')).toBe('full')
    expect(dialogContent.attributes('data-elevated')).toBe('true')
    expect(wrapper.find('[data-testid="gs-footer-primary-btn"]').exists()).toBe(false)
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

  it('flushes debounce on mobile keyboard submit, hides floating dock on 0-hit, and hands off cleanly to DetailSheet', async () => {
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

    const wrapper = mountModal()
    const searchStore = useGlobalSearchStore()
    searchStore.openModal()
    await flushPromises()

    const mobilePage = wrapper.get('[data-testid="mobile-global-search-page"]')
    const input = mobilePage.get('input[aria-label="全站搜索"]')
    const form = mobilePage.get('form')

    // Submit before 150ms debounce fires -> must flush immediately without waiting for timer
    await input.setValue('不存在的单据')
    await form.trigger('submit')
    await flushPromises()
    expect(apiMocks.quickSearch).toHaveBeenCalledTimes(1)
    expect(apiMocks.quickSearch).toHaveBeenLastCalledWith(expect.objectContaining({ q: '不存在的单据' }))

    // On 0-hit, empty card carries primary search-activities CTA + outline assistant CTA; floating dock hidden
    expect(mobilePage.find('[data-testid="mobile-gs-activities-bar"]').exists()).toBe(false)
    const mobilePrimaryButtons = mobilePage
      .findAll('button')
      .filter(btn => btn.classes().includes('bg-primary'))
    expect(mobilePrimaryButtons).toHaveLength(1)
    expect(mobilePrimaryButtons[0]?.text()).toContain('在跟进内容中搜')

    // Search a hit and tap card -> closes mobile search dialog and opens DetailSheet
    await input.setValue('客路')
    await form.trigger('submit')
    await flushPromises()
    expect(mobilePage.find('[data-testid="mobile-gs-activities-bar"]').exists()).toBe(true)

    await mobilePage.get('[role="option"]').trigger('click')
    await flushPromises()
    expect(searchStore.modalOpen).toBe(false)
    expect(searchStore.activeSheet).toEqual({
      type: 'customer',
      customerId: 'cus_kelu01',
      targetPanel: null,
      targetActivityId: null,
    })
  })

  it('does not hijack Tab key to cycle category tabs and renders Kbd without Tab shortcut hint', async () => {
    const wrapper = mountModal()
    const searchStore = useGlobalSearchStore()
    searchStore.openModal()
    await flushPromises()

    const input = wrapper.get('input[aria-label="全站搜索"]')
    const selectedBefore = wrapper.get('[role="tab"][aria-selected="true"]')
    expect(selectedBefore.text()).toContain('全部')

    const tabEvent = new KeyboardEvent('keydown', { key: 'Tab', cancelable: true, bubbles: true })
    input.element.dispatchEvent(tabEvent)
    await flushPromises()

    expect(tabEvent.defaultPrevented).toBe(false)
    expect(wrapper.get('[role="tab"][aria-selected="true"]').text()).toContain('全部')
    expect(wrapper.findAll('kbd').map(el => el.text())).toContain('Esc')
    expect(wrapper.text()).not.toContain('切分类')
  })

  it('enforces a single black capsule primary CTA synced with Enter across Tier-1 empty and Tier-2 empty', async () => {
    apiMocks.quickSearch.mockResolvedValue({
      query: '完全查不到的词',
      selected_type: 'all',
      counts: { all: 0, customer: 0, contact: 0, opportunity: 0, contract: 0, invoice: 0 },
      groups: [],
    })
    apiMocks.searchActivities.mockResolvedValue({
      query: '完全查不到的词',
      mode_used: 'keyword',
      degraded_reason: null,
      scope_label: '仅含你有权查看的客户',
      total: 0,
      items: [],
    })

    const wrapper = mountModal()
    const searchStore = useGlobalSearchStore()
    searchStore.openModal()
    await flushPromises()

    const input = wrapper.get('input[aria-label="全站搜索"]')
    await input.setValue('完全查不到的词')
    vi.advanceTimersByTime(160)
    await flushPromises()

    // Tier-1 empty: single black capsule primary CTA is "搜跟进内容", never bg-brand
    const primaryTier1 = wrapper.get('[data-testid="gs-footer-primary-btn"]')
    expect(primaryTier1.text()).toContain('搜跟进内容')
    expect(primaryTier1.classes()).toContain('bg-primary')
    expect(primaryTier1.classes()).toContain('rounded-pill')
    expect(primaryTier1.classes()).not.toContain('bg-brand')

    const assistantFooterTier1 = wrapper.get('[data-testid="gs-footer-assistant-btn"]')
    expect(assistantFooterTier1.classes()).not.toContain('bg-primary')
    expect(assistantFooterTier1.classes()).not.toContain('bg-brand')

    const tier1PrimaryButtons = wrapper
      .findAll('button')
      .filter(btn => btn.classes().includes('bg-primary'))
    expect(tier1PrimaryButtons).toHaveLength(1)

    // Pressing Enter triggers Tier-2 activity search (exact same action as primary CTA)
    await input.trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(apiMocks.searchActivities).toHaveBeenCalledWith(
      expect.objectContaining({ q: '完全查不到的词' }),
    )

    // Tier-2 empty: single black capsule primary CTA switches to "去销售助手问" and hides duplicate footer link
    const primaryTier2 = wrapper.get('[data-testid="gs-footer-primary-btn"]')
    expect(primaryTier2.text()).toContain('去销售助手问')
    expect(primaryTier2.classes()).toContain('bg-primary')
    expect(primaryTier2.classes()).toContain('rounded-pill')
    expect(primaryTier2.classes()).not.toContain('bg-brand')
    expect(wrapper.find('[data-testid="gs-footer-assistant-btn"]').exists()).toBe(false)

    const tier2PrimaryButtons = wrapper
      .findAll('button')
      .filter(btn => btn.classes().includes('bg-primary'))
    expect(tier2PrimaryButtons).toHaveLength(1)

    // Pressing Enter now hands off directly to Sales Assistant
    await input.trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(conversationApiMock.createConversation).toHaveBeenCalledTimes(1)
    expect(routerMock.push).toHaveBeenCalledWith({
      path: '/assistant',
      query: { c: 'conv_new_01' },
    })
  })

  it('uses unified ENTITY_TYPE_ICONS for invoice, approval, and tracking across search results and quick pages', async () => {
    expect(ENTITY_TYPE_ICONS.invoice).toBe(Stamp)
    expect(ENTITY_TYPE_ICONS.approval).toBe(ClipboardCheck)
    expect(ENTITY_TYPE_ICONS.tracking).toBe(ListChecks)
    expect(recentEntityIcon('invoice')).toBe(Stamp)
    expect(recentEntityIcon('deal_journey')).toBe(ENTITY_TYPE_ICONS.journey)

    apiMocks.quickSearch.mockResolvedValue({
      query: 'INV',
      selected_type: 'all',
      counts: { all: 1, customer: 0, contact: 0, opportunity: 0, contract: 0, invoice: 1 },
      groups: [
        {
          entity_type: 'invoice',
          label: '发票',
          total: 1,
          items: [
            {
              entity_type: 'invoice',
              entity_id: '701',
              open_target_type: 'invoice',
              open_target_id: '701',
              title: '云杉智算科技有限公司',
              title_highlights: [],
              code: 'INV20261201',
              code_highlights: [{ start: 0, end: 3 }],
              subtitle_parts: [],
              badge: { label: '已开票', tone: 'success' },
            },
          ],
        },
      ],
    })

    const wrapper = mountModal(['customer:view:all', 'contract:view:own'])
    const searchStore = useGlobalSearchStore()
    searchStore.openModal()
    await flushPromises()

    // Zero-input quick pages render unified ClipboardCheck (审批中心) and ListChecks (客户追踪)
    expect(wrapper.findComponent(ClipboardCheck).exists()).toBe(true)
    expect(wrapper.findComponent(ListChecks).exists()).toBe(true)

    // Invoice search result renders unified Stamp icon and StatusBadge
    const input = wrapper.get('input[aria-label="全站搜索"]')
    await input.setValue('INV')
    vi.advanceTimersByTime(160)
    await flushPromises()

    expect(wrapper.findComponent(Stamp).exists()).toBe(true)
    const statusBadge = wrapper.get('[role="status"]')
    expect(statusBadge.text()).toContain('已开票')
    expect(statusBadge.attributes('data-tone')).toBe('success')
  })

  it('steps ArrowDown 1-by-1 without skipping, keeps single data-active row & aria-activedescendant, and invokes Enter once', async () => {
    apiMocks.quickSearch.mockResolvedValue({
      query: '云杉',
      selected_type: 'all',
      counts: { all: 3, customer: 3, contact: 0, opportunity: 0, contract: 0, invoice: 0 },
      groups: [
        {
          entity_type: 'customer',
          label: '客户',
          total: 3,
          items: [
            { entity_type: 'customer', entity_id: 'cus_1', open_target_type: 'customer', open_target_id: 'cus_1', title: '云杉一号', title_highlights: [], subtitle_parts: [] },
            { entity_type: 'customer', entity_id: 'cus_2', open_target_type: 'customer', open_target_id: 'cus_2', title: '云杉二号', title_highlights: [], subtitle_parts: [] },
            { entity_type: 'customer', entity_id: 'cus_3', open_target_type: 'customer', open_target_id: 'cus_3', title: '云杉三号', title_highlights: [], subtitle_parts: [] },
          ],
        },
      ],
    })

    const wrapper = mountModal()
    const searchStore = useGlobalSearchStore()
    const openSpy = vi.spyOn(searchStore, 'openCustomerSheet')
    searchStore.openModal()
    await flushPromises()

    const input = wrapper.get('input[aria-label="全站搜索"]')
    expect(input.attributes('aria-controls')).toBe('global-search-listbox')
    expect(input.attributes('aria-expanded')).toBe('true')

    await input.setValue('云杉')
    vi.advanceTimersByTime(160)
    await flushPromises()

    expect(wrapper.findAll('[data-active="true"]')).toHaveLength(1)
    expect(input.attributes('aria-activedescendant')).toBe('gs-opt-quick-0')

    await input.trigger('keydown', { key: 'ArrowDown' })
    expect(wrapper.findAll('[data-active="true"]')).toHaveLength(1)
    expect(input.attributes('aria-activedescendant')).toBe('gs-opt-quick-1')

    await input.trigger('keydown', { key: 'ArrowDown' })
    expect(wrapper.findAll('[data-active="true"]')).toHaveLength(1)
    expect(input.attributes('aria-activedescendant')).toBe('gs-opt-quick-2')

    await input.trigger('keydown', { key: 'Enter' })
    expect(openSpy).toHaveBeenCalledTimes(1)
    expect(openSpy).toHaveBeenCalledWith('cus_3')
  })

  it('ignores Safari same-tick keydown Enter right after compositionend', async () => {
    apiMocks.quickSearch.mockResolvedValue({
      query: '云杉',
      selected_type: 'all',
      counts: { all: 1, customer: 1, contact: 0, opportunity: 0, contract: 0, invoice: 0 },
      groups: [
        {
          entity_type: 'customer',
          label: '客户',
          total: 1,
          items: [
            { entity_type: 'customer', entity_id: 'cus_1', open_target_type: 'customer', open_target_id: 'cus_1', title: '云杉一号', title_highlights: [], subtitle_parts: [] },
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
    vi.advanceTimersByTime(160)
    await flushPromises()

    await input.trigger('compositionstart')
    await input.trigger('compositionend')
    await input.trigger('keydown', { key: 'Enter' })
    expect(searchStore.activeSheet).toBeNull()

    vi.advanceTimersByTime(10)
    await input.trigger('keydown', { key: 'Enter' })
    expect(searchStore.activeSheet).toEqual({
      type: 'customer',
      customerId: 'cus_1',
      targetPanel: null,
      targetActivityId: null,
    })
  })

  it('switches primaryAction and Enter to retry when quickError occurs after a prior successful query', async () => {
    apiMocks.quickSearch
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
              { entity_type: 'customer', entity_id: 'cus_1', open_target_type: 'customer', open_target_id: 'cus_1', title: '云杉一号', title_highlights: [], subtitle_parts: [] },
            ],
          },
        ],
      })
      .mockRejectedValueOnce(new Error('network error'))
      .mockResolvedValueOnce({
        query: '云杉',
        selected_type: 'customer',
        counts: { all: 1, customer: 1, contact: 0, opportunity: 0, contract: 0, invoice: 0 },
        groups: [
          {
            entity_type: 'customer',
            label: '客户',
            total: 1,
            items: [
              { entity_type: 'customer', entity_id: 'cus_1', open_target_type: 'customer', open_target_id: 'cus_1', title: '云杉一号', title_highlights: [], subtitle_parts: [] },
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
    vi.advanceTimersByTime(160)
    await flushPromises()

    // Switch to 客户 tab whose fetch rejects while stale quickResponse remains
    const customerTab = wrapper.findAll('[role="tab"]').find((el) => el.text().includes('客户'))
    if (!customerTab) throw new Error('expected customer tab')
    await customerTab.trigger('click')
    await flushPromises()

    const primaryBtn = wrapper.get('[data-testid="gs-footer-primary-btn"]')
    expect(primaryBtn.text()).toContain('重新加载')
    await input.trigger('keydown', { key: 'Enter' })
    await flushPromises()

    expect(searchStore.activeSheet).toBeNull()
    expect(apiMocks.quickSearch).toHaveBeenCalledTimes(3)
  })

  it('moves active wash and data-active cleanly on ArrowDown without leaving stale highlight on item 0', async () => {
    apiMocks.quickSearch.mockResolvedValue({
      query: '客户',
      selected_type: 'all',
      counts: { all: 2, customer: 2, contact: 0, opportunity: 0, contract: 0, invoice: 0 },
      groups: [
        {
          entity_type: 'customer',
          label: '客户',
          total: 2,
          items: [
            { entity_type: 'customer', entity_id: 'cus_1', open_target_type: 'customer', open_target_id: 'cus_1', title: '客户甲', title_highlights: [], subtitle_parts: [] },
            { entity_type: 'customer', entity_id: 'cus_2', open_target_type: 'customer', open_target_id: 'cus_2', title: '客户乙', title_highlights: [], subtitle_parts: [] },
          ],
        },
      ],
    })

    const wrapper = mountModal()
    const searchStore = useGlobalSearchStore()
    searchStore.openModal()
    await flushPromises()

    const input = wrapper.get('input[aria-label="全站搜索"]')
    await input.setValue('客户')
    vi.advanceTimersByTime(160)
    await flushPromises()

    const initialOptions = wrapper.findAll('[role="option"]')
    expect(initialOptions).toHaveLength(2)
    expect(initialOptions[0]?.attributes('data-active')).toBe('true')
    expect(initialOptions[0]?.classes()).toContain('bg-wash-selected')
    expect(initialOptions[1]?.attributes('data-active')).toBeUndefined()

    await input.trigger('keydown', { key: 'ArrowDown' })
    await flushPromises()

    const nextOptions = wrapper.findAll('[role="option"]')
    expect(input.attributes('aria-activedescendant')).toBe('gs-opt-quick-1')
    expect(wrapper.findAll('[role="option"][data-active="true"]')).toHaveLength(1)
    expect(nextOptions[0]?.attributes('data-active')).toBeUndefined()
    expect(nextOptions[0]?.classes()).not.toContain('bg-wash-selected')
    expect(nextOptions[1]?.attributes('data-active')).toBe('true')
    expect(nextOptions[1]?.classes()).toContain('bg-wash-selected')
    expect(nextOptions[1]?.attributes('aria-selected')).toBe('true')
  })
})

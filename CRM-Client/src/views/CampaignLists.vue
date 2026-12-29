<script setup lang="ts">
/**
 * CampaignLists.vue - 专题作战清单工作台（CRM-320，对齐图 5）
 * - 左半：线索/客户/商机实时同步主数据（只读，点名称滑出原有详情抽屉）
 * - 右半：本清单 1–5 个专属列（桌面点格子行内即改，归档只读，移动端只读）
 * - 底部：权限内全量汇总条（翻页不变）
 * - 行末：详情 + 协作待办 + 移出本清单
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Archive,
  ArchiveRestore,
  Download,
  ExternalLink,
  Filter,
  ListChecks,
  MoreHorizontal,
  Plus,
  RotateCcw,
  SlidersHorizontal,
  Trash2,
} from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '@/components/ui/empty'
import {
  ErrorState,
  InputField,
  PersonAvatar,
  SelectField,
  StatusBadge,
} from '@/components/crmwolf'
import { campaignListApi } from '@/api/campaignList'
import type {
  CampaignColumn,
  CampaignColumnSummary,
  CampaignEntityType,
  CampaignList,
  CampaignListItemRow,
  CampaignListSummary,
  CampaignMemberBrief,
  CampaignTemplate,
} from '@/schemas/campaignList'
import CampaignAddItemsDialog from '@/components/campaigns/CampaignAddItemsDialog.vue'
import CampaignInlineCell from '@/components/campaigns/CampaignInlineCell.vue'
import CampaignListFormDialog from '@/components/campaigns/CampaignListFormDialog.vue'
import {
  CAMPAIGN_ENTITY_LABELS,
  CAMPAIGN_ENTITY_UNITS,
  campaignIndicatorBgClass,
  campaignTextToneClass,
  formatCampaignCurrency,
  normalizeCampaignTone,
} from '@/components/campaigns/campaignUtils'
import CollaborationTodoCreateDialog from '@/components/todo/CollaborationTodoCreateDialog.vue'
import type { TodoEntityOption } from '@/components/todo/todoUtils'
import CustomerDetailSheet from '@/components/panels/CustomerDetailSheet.vue'
import LeadDetailSheet from '@/components/panels/LeadDetailSheet.vue'
import OpportunityDetailSheet from '@/components/panels/OpportunityDetailSheet.vue'
import { useHeaderStore } from '@/stores/header'
import { usePageTitle } from '@/composables/usePageTitle'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { confirmDialog } from '@/utils/confirmDialog'
import { buildDataTableExportFileName, downloadBlob } from '@/utils/downloadBlob'
import { handleApiError } from '@/utils/errorHandler'

usePageTitle()

const route = useRoute()
const router = useRouter()
const headerStore = useHeaderStore()
const isMobile = useMobileViewport()

// ==================== Lists & Tabs State ====================
const listsLoading = ref(false)
const listsError = ref<string | null>(null)
const activeLists = ref<CampaignList[]>([])
const archivedLists = ref<CampaignList[]>([])
const canManageTeamLists = ref(false)
const allowedEntityTypes = ref<CampaignEntityType[]>([])
const templates = ref<CampaignTemplate[]>([])

const viewSection = ref<'ACTIVE' | 'ARCHIVED'>('ACTIVE')
const selectedListId = ref<string | null>(null)

// ==================== Active List Items State ====================
const itemsLoading = ref(false)
const itemsError = ref<string | null>(null)
const currentList = ref<CampaignList | null>(null)
const rows = ref<CampaignListItemRow[]>([])
const summary = ref<CampaignListSummary | null>(null)
const teamMembers = ref<CampaignMemberBrief[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const highlightedItemId = ref<string | null>(null)
const exporting = ref(false)

// Filters
const filterOpen = ref(false)
const searchKeyword = ref('')
const columnFilters = ref<Record<string, string>>({})

// Dialogs
const formDialogOpen = ref(false)
const formDialogMode = ref<'create' | 'edit'>('create')
const addItemsDialogOpen = ref(false)
const todoDialogOpen = ref(false)
const todoLockedEntity = ref<TodoEntityOption | null>(null)

// Detail sheets
const leadSheetOpen = ref(false)
const activeLeadId = ref<string | null>(null)
const customerSheetOpen = ref(false)
const activeCustomerId = ref<string | null>(null)
const opportunitySheetOpen = ref(false)
const activeOpportunityId = ref<string | null>(null)

let listsReqSeq = 0
let itemsReqSeq = 0
let highlightTimer: ReturnType<typeof setTimeout> | null = null
const displayedSectionLists = computed(() =>
  viewSection.value === 'ACTIVE' ? activeLists.value : archivedLists.value,
)

const activeEntityLabel = computed(() =>
  currentList.value ? CAMPAIGN_ENTITY_LABELS[currentList.value.entity_type] : '记录',
)

const activeUnitLabel = computed(() =>
  currentList.value ? CAMPAIGN_ENTITY_UNITS[currentList.value.entity_type] : '条',
)

const isArchivedList = computed(() => currentList.value?.status === 'ARCHIVED')

const canInlineEdit = computed(
  () => !isMobile.value && currentList.value !== null && currentList.value.can_edit_cells && !isArchivedList.value,
)

const activeFilterCount = computed(() => {
  let count = searchKeyword.value.trim() !== '' ? 1 : 0
  for (const val of Object.values(columnFilters.value)) {
    if (val && val.trim() !== '') count += 1
  }
  return count
})

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))

const pageNumbers = computed<number[]>(() => {
  const max = totalPages.value
  const cur = page.value
  const nums: number[] = []
  const start = Math.max(1, cur - 2)
  const end = Math.min(max, start + 4)
  for (let i = start; i <= end; i += 1) {
    nums.push(i)
  }
  return nums
})

const pageRangeStart = computed(() => (total.value === 0 ? 0 : (page.value - 1) * pageSize.value + 1))
const pageRangeEnd = computed(() => Math.min(total.value, page.value * pageSize.value))

const primarySelectColumn = computed<CampaignColumn | null>(
  () => currentList.value?.columns.find((col) => col.field_type === 'SINGLE_SELECT') ?? null,
)

const emptyStateMessage = computed(() => {
  if (activeFilterCount.value > 0) {
    return {
      title: '当前筛选条件下暂无记录',
      description: '清空搜索或专属列筛选条件后可查看本清单全部可见记录。',
    }
  }
  if (summary.value && summary.value.total_raw_count > 0 && summary.value.total_visible_count === 0) {
    return {
      title: '当前权限范围内暂无可见记录',
      description: '团队共享清单严格按你的业务查看权限展示记录，暂不含你可见的对象。',
    }
  }
  return {
    title: `本专题清单暂无${activeEntityLabel.value}`,
    description: currentList.value?.can_add_items === true
      ? `点击右上角「+ 添加${activeEntityLabel.value}」，或从${activeEntityLabel.value}管理列表批量勾选拉入。`
      : '暂无可展示的清单记录。',
  }
})

// ==================== Data Fetching ====================
async function loadLists(preferredListId?: string | null): Promise<void> {
  const seq = ++listsReqSeq
  listsLoading.value = true
  listsError.value = null
  try {
    const [collection, tplList] = await Promise.all([
      campaignListApi.list(),
      templates.value.length > 0 ? Promise.resolve(templates.value) : campaignListApi.listTemplates(),
    ])
    if (seq !== listsReqSeq) return
    templates.value = tplList
    canManageTeamLists.value = collection.can_manage_team_lists
    allowedEntityTypes.value = collection.allowed_entity_types
    activeLists.value = collection.items.filter((item) => item.status === 'ACTIVE')
    archivedLists.value = collection.items.filter((item) => item.status === 'ARCHIVED')

    const targetId =
      preferredListId
      ?? (typeof route.query['list'] === 'string' ? route.query['list'] : null)
      ?? selectedListId.value

    if (targetId !== null && targetId !== '') {
      const inActive = activeLists.value.find((item) => item.public_id === targetId)
      if (inActive) {
        viewSection.value = 'ACTIVE'
        selectedListId.value = inActive.public_id
        return
      }
      const inArchived = archivedLists.value.find((item) => item.public_id === targetId)
      if (inArchived) {
        viewSection.value = 'ARCHIVED'
        selectedListId.value = inArchived.public_id
        return
      }
    }

    if (viewSection.value === 'ACTIVE') {
      selectedListId.value = activeLists.value[0]?.public_id ?? null
    } else {
      selectedListId.value = archivedLists.value[0]?.public_id ?? null
    }
  } catch (error) {
    if (seq !== listsReqSeq) return
    listsError.value = '加载专题清单失败，请稍后重试'
    handleApiError(error, '加载专题清单')
  } finally {
    if (seq === listsReqSeq) listsLoading.value = false
  }
}
async function loadItems(options?: { focusEntityId?: string | null; resetPage?: boolean }): Promise<void> {
  const listId = selectedListId.value
  if (listId === null || listId === '') {
    currentList.value = null
    rows.value = []
    summary.value = null
    total.value = 0
    return
  }
  if (options?.resetPage === true) {
    page.value = 1
  }
  const seq = ++itemsReqSeq
  itemsLoading.value = true
  itemsError.value = null
  try {
    const cleanFilters: Record<string, string> = {}
    for (const [k, v] of Object.entries(columnFilters.value)) {
      if (v && v.trim() !== '') cleanFilters[k] = v.trim()
    }
    const res = await campaignListApi.listItems(listId, {
      page: page.value,
      page_size: pageSize.value,
      search: searchKeyword.value.trim() || undefined,
      column_filters: cleanFilters,
      focus_entity_id: options?.focusEntityId ?? null,
      auto_locate_focus: Boolean(options?.focusEntityId),
    })
    if (seq !== itemsReqSeq) return
    if (res.items.length === 0 && res.total > 0 && page.value > 1) {
      page.value = Math.max(1, Math.ceil(res.total / pageSize.value))
      await loadItems({ focusEntityId: options?.focusEntityId ?? null })
      return
    }
    currentList.value = res.campaign_list
    rows.value = res.items
    summary.value = res.summary
    teamMembers.value = res.team_members
    total.value = res.total
    page.value = res.page

    // Sync visible count back onto tab pill
    syncTabListMetadata(res.campaign_list)

    if (res.focus_found && res.focus_item_id !== null && res.focus_item_id !== undefined && res.focus_item_id !== '') {
      triggerRowHighlight(res.focus_item_id)
    }
    if (
      options?.focusEntityId !== undefined
      && options.focusEntityId !== null
      && options.focusEntityId.trim() !== ''
      && typeof route.query['focus'] === 'string'
      && route.query['focus'].trim() !== ''
    ) {
      void router.replace({ path: '/campaigns', query: { list: listId } })
    }
  } catch (error) {
    if (seq === itemsReqSeq) {
      itemsError.value = '加载专题清单记录失败，请稍后重试'
      handleApiError(error, '加载专题清单记录')
    }
  } finally {
    if (seq === itemsReqSeq) itemsLoading.value = false
  }
}

function syncTabListMetadata(updated: CampaignList): void {
  const targetArr = updated.status === 'ACTIVE' ? activeLists : archivedLists
  const idx = targetArr.value.findIndex((item) => item.public_id === updated.public_id)
  if (idx >= 0) {
    targetArr.value[idx] = updated
  }
}

function triggerRowHighlight(itemPublicId: string): void {
  if (highlightTimer !== null) {
    clearTimeout(highlightTimer)
    highlightTimer = null
  }
  highlightedItemId.value = itemPublicId
  void nextTick(() => {
    const el = window.document.querySelector<HTMLElement>(`[data-campaign-row-id="${itemPublicId}"]`)
    el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  })
  highlightTimer = setTimeout(() => {
    highlightedItemId.value = null
    highlightTimer = null
  }, 4500)
}

// ==================== Interactions ====================
function selectList(list: CampaignList): void {
  if (selectedListId.value === list.public_id && viewSection.value === list.status) return
  viewSection.value = list.status
  selectedListId.value = list.public_id
  searchKeyword.value = ''
  columnFilters.value = {}
  page.value = 1
  void router.replace({ path: '/campaigns', query: { list: list.public_id } })
  void loadItems({ resetPage: true })
}

function switchSection(section: 'ACTIVE' | 'ARCHIVED'): void {
  viewSection.value = section
  searchKeyword.value = ''
  columnFilters.value = {}
  page.value = 1
  const nextList = section === 'ACTIVE' ? activeLists.value[0] : archivedLists.value[0]
  selectedListId.value = nextList?.public_id ?? null
  if (selectedListId.value !== null && selectedListId.value !== '') {
    void router.replace({ path: '/campaigns', query: { list: selectedListId.value } })
    void loadItems({ resetPage: true })
  } else {
    currentList.value = null
    rows.value = []
    summary.value = null
    total.value = 0
  }
}

function openCreateDialog(): void {
  formDialogMode.value = 'create'
  formDialogOpen.value = true
}

function openColumnSettingsDialog(): void {
  if (!currentList.value || !currentList.value.can_manage || isArchivedList.value) return
  formDialogMode.value = 'edit'
  formDialogOpen.value = true
}

async function handleFormSaved(saved: CampaignList): Promise<void> {
  await loadLists(saved.public_id)
  await loadItems({ resetPage: formDialogMode.value === 'create' })
}

async function handleItemsAdded(): Promise<void> {
  await loadLists(selectedListId.value)
  await loadItems()
}

async function handleCellSave(
  row: CampaignListItemRow,
  column: CampaignColumn,
  nextValue: string | null,
): Promise<void> {
  if (!currentList.value) return
  const targetListId = currentList.value.public_id
  const cleanFilters: Record<string, string> = {}
  for (const [k, v] of Object.entries(columnFilters.value)) {
    if (v && v.trim() !== '') cleanFilters[k] = v.trim()
  }
  const hasFilters = activeFilterCount.value > 0
  const res = await campaignListApi.patchItemCell(
    targetListId,
    row.public_id,
    column.column_key,
    nextValue,
    hasFilters
      ? {
          search: searchKeyword.value.trim() || null,
          column_filters: Object.keys(cleanFilters).length > 0 ? cleanFilters : null,
        }
      : undefined,
  )
  if (currentList.value?.public_id !== targetListId) return
  if (hasFilters) {
    await loadItems()
    return
  }
  const idx = rows.value.findIndex((item) => item.public_id === row.public_id)
  if (idx >= 0) {
    rows.value[idx] = res.item
  }
  summary.value = res.summary
}

async function handleRemoveRow(row: CampaignListItemRow): Promise<void> {
  if (!currentList.value) return
  const targetListId = currentList.value.public_id
  const confirmed = await confirmDialog(
    `确定将「${row.entity.name}」移出「${currentList.value.name}」吗？移出仅解除清单关联，绝不会删除原${activeEntityLabel.value}主档案。`,
    '移出本专题清单',
    {
      confirmText: '确认移出',
      cancelText: '取消',
      variant: 'destructive',
    },
  )
  if (!confirmed) return
  try {
    await campaignListApi.removeItem(targetListId, row.public_id)
    toast.success(`已将「${row.entity.name}」移出本清单`)
    if (rows.value.length <= 1 && page.value > 1) {
      page.value -= 1
    }
    await loadLists(targetListId)
    await loadItems()
  } catch (error) {
    handleApiError(error, '移出清单记录')
  }
}
async function handleArchiveCurrent(): Promise<void> {
  if (!currentList.value) return
  const target = currentList.value
  const confirmed = await confirmDialog(
    `归档后「${target.name}」将移入「已归档」区变为只读留存（可查阅、可导出、可随时恢复），并自动撤下${activeEntityLabel.value}详情顶部的进行中专题提示条。`,
    '归档专题清单',
    {
      confirmText: '确认归档',
      cancelText: '取消',
    },
  )
  if (!confirmed) return
  try {
    const archived = await campaignListApi.archive(target.public_id)
    toast.success(`已归档专题清单「${archived.name}」`)
    await loadLists(archived.public_id)
    await loadItems({ resetPage: true })
  } catch (error) {
    handleApiError(error, '归档专题清单')
  }
}

async function handleRestoreCurrent(): Promise<void> {
  if (!currentList.value) return
  try {
    const restored = await campaignListApi.restore(currentList.value.public_id)
    toast.success(`已恢复专题清单「${restored.name}」为进行中`)
    await loadLists(restored.public_id)
    await loadItems({ resetPage: true })
  } catch (error) {
    handleApiError(error, '恢复专题清单')
  }
}

async function handleExportCurrent(): Promise<void> {
  if (!currentList.value || exporting.value) return
  exporting.value = true
  try {
    const cleanFilters: Record<string, string> = {}
    for (const [k, v] of Object.entries(columnFilters.value)) {
      if (v && v.trim() !== '') cleanFilters[k] = v.trim()
    }
    const blob = await campaignListApi.exportItems(currentList.value.public_id, {
      search: searchKeyword.value.trim() || null,
      column_filters: Object.keys(cleanFilters).length > 0 ? cleanFilters : null,
    })
    const fileName = buildDataTableExportFileName(
      `专题清单-${currentList.value.name}`,
      currentList.value.status === 'ARCHIVED' ? '已归档' : '进行中',
      new Date(),
    )
    downloadBlob(blob, fileName)
    toast.success('专题清单已导出')
  } catch (error) {
    handleApiError(error, '导出专题清单')
  } finally {
    exporting.value = false
  }
}

function toggleStatusChipFilter(value: string): void {
  const col = primarySelectColumn.value
  if (!col) return
  if (columnFilters.value[col.column_key] === value) {
    columnFilters.value = Object.fromEntries(
      Object.entries(columnFilters.value).filter(([k]) => k !== col.column_key),
    )
  } else {
    columnFilters.value = { ...columnFilters.value, [col.column_key]: value }
  }
  void loadItems({ resetPage: true })
}

function applyFilters(): void {
  filterOpen.value = false
  void loadItems({ resetPage: true })
}

function resetFilters(): void {
  searchKeyword.value = ''
  columnFilters.value = {}
  filterOpen.value = false
  void loadItems({ resetPage: true })
}

function goToPage(nextPage: number): void {
  if (nextPage < 1 || nextPage > totalPages.value || nextPage === page.value) return
  page.value = nextPage
  void loadItems()
}

function openEntityDetail(row: CampaignListItemRow): void {
  if (row.entity_type === 'LEAD') {
    activeLeadId.value = row.entity_public_id
    leadSheetOpen.value = true
  } else if (row.entity_type === 'CUSTOMER') {
    activeCustomerId.value = row.entity_public_id
    customerSheetOpen.value = true
  } else if (row.entity_type === 'OPPORTUNITY') {
    activeOpportunityId.value = row.entity_public_id
    opportunitySheetOpen.value = true
  }
}

function openCreateCollaborationTodo(row: CampaignListItemRow): void {
  todoLockedEntity.value = {
    entityType: row.entity_type,
    entityId: row.entity_public_id,
    label: row.entity.name,
    typeLabel: CAMPAIGN_ENTITY_LABELS[row.entity_type],
    ...(row.entity.subtitle !== null && row.entity.subtitle !== undefined && row.entity.subtitle !== '' ? { sublabel: row.entity.subtitle } : {}),
  }
  todoDialogOpen.value = true
}

function mapLeadStatusBadge(status: number | null | undefined): string {
  const map: Record<number, string> = { 0: 'new', 1: 'following', 2: 'converted', 3: 'invalid' }
  return map[status ?? 0] ?? 'new'
}

function filterOptionsForColumn(col: CampaignColumn): { value: string; label: string }[] {
  if (col.field_type === 'SINGLE_SELECT') {
    return [
      { value: '', label: '全部' },
      ...col.options.map((opt) => ({ value: opt.value, label: opt.label })),
      { value: '__EMPTY__', label: '未填写' },
    ]
  }
  if (col.field_type === 'TEAM_MEMBER') {
    return [
      { value: '', label: '全部' },
      ...teamMembers.value.map((m) => ({ value: m.id, label: m.name })),
      { value: '__EMPTY__', label: '未指派' },
    ]
  }
  return [
    { value: '', label: '全部' },
    { value: '__EMPTY__', label: '仅看未填' },
  ]
}

function handleColumnFilterChange(columnKey: string, val: unknown): void {
  const strVal = String(val ?? '')
  if (strVal === '') {
    columnFilters.value = Object.fromEntries(
      Object.entries(columnFilters.value).filter(([k]) => k !== columnKey),
    )
  } else {
    columnFilters.value = { ...columnFilters.value, [columnKey]: strVal }
  }
}

function summaryForColumn(columnKey: string): CampaignColumnSummary | null {
  return summary.value?.columns.find((col) => col.column_key === columnKey) ?? null
}

// ==================== Lifecycle & Route Focus Sync ====================
async function syncFromRoute(): Promise<void> {
  const qList = typeof route.query['list'] === 'string' ? route.query['list'] : null
  const qFocus = typeof route.query['focus'] === 'string' ? route.query['focus'] : null
  await loadLists(qList)
  if (selectedListId.value !== null && selectedListId.value !== '') {
    await loadItems({ focusEntityId: qFocus, resetPage: qFocus === null || qFocus === '' })
  }
}

onMounted(() => {
  headerStore.clear()
  void syncFromRoute()
})

onBeforeUnmount(() => {
  if (highlightTimer !== null) {
    clearTimeout(highlightTimer)
    highlightTimer = null
  }
})

watch(
  () => [route.query['list'], route.query['focus']] as const,
  ([nextList, nextFocus], [prevList, prevFocus]) => {
    if (nextList === prevList && nextFocus === prevFocus) return
    const focusStr = typeof nextFocus === 'string' ? nextFocus.trim() : ''
    if (typeof nextList === 'string' && nextList.trim() !== '') {
      if (nextList === selectedListId.value && focusStr === '') return
      void syncFromRoute()
    }
  },
)
</script>

<template>
  <div class="campaigns-page flex h-full min-h-0 flex-col gap-space-4 px-space-6 py-space-4 max-sm:px-space-4">
    <!-- ==================== 顶栏：左侧进行中/已归档分段胶囊 + 右侧工具栏 ==================== -->
    <header class="flex flex-wrap items-center justify-between gap-space-3" data-testid="campaign-workbench-header">
      <div class="flex min-w-0 flex-1 flex-wrap items-center gap-space-2">
        <div
          class="inline-flex max-w-full flex-wrap items-center gap-space-1 rounded-pill bg-muted/80 p-space-1 max-sm:w-full max-sm:flex-nowrap max-sm:overflow-x-auto"
          role="tablist"
          aria-label="专题作战清单切换"
        >
          <!-- 进行中专题页签 -->
          <button
            v-for="item in activeLists"
            :key="item.public_id"
            type="button"
            role="tab"
            :aria-selected="viewSection === 'ACTIVE' && selectedListId === item.public_id"
            class="inline-flex h-control-sm shrink-0 max-w-full items-center gap-space-2 rounded-pill px-space-3 text-caption transition-colors"
            :class="
              viewSection === 'ACTIVE' && selectedListId === item.public_id
                ? 'bg-card font-semibold text-foreground shadow-1'
                : 'text-muted-foreground hover:text-foreground'
            "
            :data-testid="`campaign-tab-${item.public_id}`"
            @click="selectList(item)"
          >
            <span class="rounded bg-muted px-space-1 text-caption font-medium text-muted-foreground">
              {{ item.entity_type_label }}
            </span>
            <span class="max-w-44 truncate">{{ item.name }}</span>
            <span class="tabular-nums text-muted-foreground">{{ item.visible_item_count }}</span>
          </button>

          <span
            v-if="activeLists.length > 0"
            class="mx-space-1 h-4 w-px shrink-0 bg-border"
            aria-hidden="true"
          />

          <!-- 已归档切换 -->
          <button
            type="button"
            role="tab"
            :aria-selected="viewSection === 'ARCHIVED'"
            class="inline-flex h-control-sm shrink-0 items-center gap-space-1 rounded-pill px-space-3 text-caption transition-colors"
            :class="
              viewSection === 'ARCHIVED'
                ? 'bg-card font-semibold text-foreground shadow-1'
                : 'text-muted-foreground hover:text-foreground'
            "
            data-testid="campaign-archived-tab"
            @click="switchSection('ARCHIVED')"
          >
            <span>已归档</span>
            <span class="tabular-nums text-muted-foreground">{{ archivedLists.length }}</span>
          </button>

          <!-- 桌面端新建清单 + 按钮 -->
          <button
            v-if="!isMobile && allowedEntityTypes.length > 0"
            type="button"
            class="inline-flex size-control-sm items-center justify-center rounded-pill text-muted-foreground transition-colors hover:bg-card hover:text-foreground"
            aria-label="新建专题清单"
            data-testid="campaign-create-btn"
            @click="openCreateDialog"
          >
            <Plus class="size-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      <!-- 右侧工具栏（桌面端） -->
      <div v-if="!isMobile && currentList" class="flex shrink-0 flex-wrap items-center gap-space-2">
        <!-- 筛选 -->
        <Popover v-model:open="filterOpen">
          <PopoverTrigger as-child>
            <Button variant="outline" size="sm" class="rounded-pill" data-testid="campaign-filter-btn">
              <Filter class="size-3.5" aria-hidden="true" />
              筛选
              <span
                v-if="activeFilterCount > 0"
                class="ml-space-1 inline-flex size-4 items-center justify-center rounded-full bg-brand text-caption font-semibold text-brand-foreground"
              >
                {{ activeFilterCount }}
              </span>
            </Button>
          </PopoverTrigger>
          <PopoverContent align="end" class="w-popover-md space-y-3 p-space-4">
            <div class="text-control-sm font-semibold text-foreground">筛选当前专题清单</div>
            <InputField
              id="campaign-filter-search"
              v-model="searchKeyword"
              label="关键词"
              placeholder="搜索名称、负责人、卡点…"
            />
            <div v-for="col in currentList.columns" :key="col.column_key">
              <SelectField
                :id="`campaign-filter-col-${col.column_key}`"
                :model-value="columnFilters[col.column_key] ?? ''"
                :label="col.name"
                :options="filterOptionsForColumn(col)"
                @update:model-value="(val) => handleColumnFilterChange(col.column_key, val)"
              />
            </div>
            <div class="flex items-center justify-end gap-space-2 pt-space-2">
              <Button type="button" variant="ghost" size="sm" @click="resetFilters">重置</Button>
              <Button type="button" size="sm" @click="applyFilters">应用筛选</Button>
            </div>
          </PopoverContent>
        </Popover>

        <!-- 专属列设置 -->
        <Button
          v-if="currentList.can_manage && !isArchivedList"
          type="button"
          variant="outline"
          size="sm"
          class="rounded-pill"
          data-testid="campaign-column-settings-btn"
          @click="openColumnSettingsDialog"
        >
          <SlidersHorizontal class="size-3.5" aria-hidden="true" />
          专属列设置
        </Button>

        <!-- 导出（进行中与已归档均支持） -->
        <Button
          v-if="currentList.can_export"
          type="button"
          variant="outline"
          size="sm"
          class="rounded-pill"
          :loading="exporting"
          data-testid="campaign-export-btn"
          @click="handleExportCurrent"
        >
          <Download class="size-3.5" aria-hidden="true" />
          导出
        </Button>

        <!-- 归档 / 恢复 -->
        <Button
          v-if="currentList.can_manage && !isArchivedList"
          type="button"
          variant="outline"
          size="sm"
          class="rounded-pill"
          data-testid="campaign-archive-btn"
          @click="handleArchiveCurrent"
        >
          <Archive class="size-3.5" aria-hidden="true" />
          归档清单
        </Button>
        <Button
          v-else-if="currentList.can_manage && isArchivedList"
          type="button"
          variant="outline"
          size="sm"
          class="rounded-pill"
          data-testid="campaign-restore-btn"
          @click="handleRestoreCurrent"
        >
          <ArchiveRestore class="size-3.5" aria-hidden="true" />
          恢复为进行中
        </Button>

        <!-- 添加记录 -->
        <Button
          v-if="currentList.can_add_items"
          type="button"
          size="sm"
          class="rounded-pill"
          data-testid="campaign-add-items-btn"
          @click="addItemsDialogOpen = true"
        >
          <Plus class="size-3.5" aria-hidden="true" />
          添加{{ activeEntityLabel }}
        </Button>
      </div>
    </header>

    <!-- 已归档子选择条 -->
    <div
      v-if="viewSection === 'ARCHIVED' && archivedLists.length > 0"
      class="flex flex-wrap items-center gap-space-2 rounded-xl border border-hairline bg-card px-space-4 py-space-2"
      data-testid="campaign-archived-selector"
    >
      <span class="text-caption font-medium text-muted-foreground">已归档清单（只读留存）：</span>
      <button
        v-for="item in archivedLists"
        :key="item.public_id"
        type="button"
        class="inline-flex h-control-sm items-center gap-space-2 rounded-pill border px-space-3 text-caption transition-colors"
        :class="
          selectedListId === item.public_id
            ? 'border-brand bg-brand/10 font-semibold text-brand'
            : 'border-hairline bg-muted/40 text-muted-foreground hover:text-foreground'
        "
        :data-testid="`campaign-archived-item-${item.public_id}`"
        @click="selectList(item)"
      >
        <span>{{ item.entity_type_label }}</span>
        <span>{{ item.name }}</span>
        <span class="tabular-nums">{{ item.visible_item_count }}</span>
      </button>
    </div>

    <!-- ==================== 主体状态处理 ==================== -->
    <div v-if="listsError" class="flex flex-1 items-center justify-center rounded-xl border border-hairline bg-card p-space-8 shadow-1">
      <ErrorState variant="error" title="专题清单加载失败" :description="listsError">
        <template #action>
          <Button type="button" variant="outline" @click="void syncFromRoute()">
            <RotateCcw class="size-3.5" aria-hidden="true" />
            重新加载
          </Button>
        </template>
      </ErrorState>
    </div>

    <div
      v-else-if="!listsLoading && displayedSectionLists.length === 0"
      class="flex flex-1 items-center justify-center rounded-xl border border-hairline bg-card p-space-8 shadow-1"
      data-testid="campaign-empty-lists"
    >
      <Empty class="border-0">
        <EmptyHeader>
          <EmptyMedia variant="icon">
            <ListChecks class="size-5" aria-hidden="true" />
          </EmptyMedia>
          <EmptyTitle>{{ viewSection === 'ARCHIVED' ? '暂无已归档专题清单' : '还没有进行中的专题作战清单' }}</EmptyTitle>
          <EmptyDescription>
            {{
              viewSection === 'ARCHIVED'
                ? '活动结束后将清单归档，历史记录会在此只读留存并支持随时恢复或导出。'
                : '可按线索、客户或商机创建专项清单，或直接从列表页批量勾选拉人入队。'
            }}
          </EmptyDescription>
        </EmptyHeader>
        <EmptyContent v-if="viewSection === 'ACTIVE' && !isMobile && allowedEntityTypes.length > 0">
          <Button type="button" data-testid="campaign-empty-create-btn" @click="openCreateDialog">
            <Plus class="size-4" aria-hidden="true" />
            新建专题清单
          </Button>
        </EmptyContent>
      </Empty>
    </div>

    <!-- ==================== 选中清单工作台 ==================== -->
    <template v-else-if="currentList && summary">
      <!-- 次级状态分布栏 -->
      <div class="flex flex-wrap items-center justify-between gap-space-2 text-caption" data-testid="campaign-status-summary-bar">
        <div class="flex flex-wrap items-center gap-space-2">
          <span class="text-muted-foreground">清单类型</span>
          <span class="font-semibold text-foreground">
            {{ currentList.entity_type_label }}清单（{{ summary.total_visible_count }} {{ activeUnitLabel }} · {{ currentList.scope_label }}）
          </span>
          <span
            v-if="isArchivedList"
            class="tone-surface rounded-pill px-space-2 py-space-1 font-medium"
            data-tone="warning"
            data-testid="campaign-archived-readonly-badge"
          >
            已归档 · 只读
          </span>
          <template v-if="primarySelectColumn && summary.status_chips.length > 0">
            <button
              v-for="chip in summary.status_chips"
              :key="chip.value"
              type="button"
              class="inline-flex rounded-pill focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand"
              @click="toggleStatusChipFilter(chip.value)"
            >
              <span
                class="tone-surface inline-flex items-center gap-space-1 rounded-pill border px-space-2 py-space-1 text-caption font-medium transition-colors"
                :class="
                  columnFilters[primarySelectColumn.column_key] === chip.value
                    ? 'border-brand ring-1 ring-brand/40'
                    : 'border-transparent hover:border-border'
                "
                :data-tone="normalizeCampaignTone(chip.tone)"
              >
                <span class="size-1.5 rounded-full" :class="campaignIndicatorBgClass(chip.tone)" aria-hidden="true" />
                <span>{{ chip.label }} {{ chip.count }}</span>
              </span>
            </button>
          </template>
          <button
            v-if="activeFilterCount > 0"
            type="button"
            class="text-caption font-medium text-brand hover:underline"
            @click="resetFilters"
          >
            清空筛选
          </button>
        </div>

        <span class="hidden text-caption text-muted-foreground lg:inline">
          专属列变动同步在{{ activeEntityLabel }}详情顶部反显；活动结束一键归档，主档案零污染
        </span>
      </div>

      <!-- 移动端只读卡片列表 -->
      <div v-if="isMobile" class="flex-1 space-y-3 overflow-y-auto pb-space-6" data-testid="campaign-mobile-readonly-list">
        <div class="rounded-lg border border-hairline bg-muted/50 px-space-3 py-space-2 text-caption text-muted-foreground">
          手机端支持只读浏览专题清单与汇总；创建清单、编辑专属列请在电脑端操作。
        </div>

        <!-- 移动端全量汇总卡（翻页不变） -->
        <section
          class="space-y-2 rounded-xl border border-hairline bg-card px-space-4 py-space-3 shadow-1"
          aria-label="全量汇总"
          data-testid="campaign-mobile-summary-bar"
        >
          <div class="flex flex-wrap items-center justify-between gap-space-2">
            <div class="inline-flex items-center gap-space-2 text-control-sm font-semibold text-foreground">
              <span class="size-2 rounded-full bg-brand" aria-hidden="true" />
              <span>全部 {{ summary.total_visible_count }} {{ activeUnitLabel }}汇总</span>
            </div>
            <div class="flex flex-wrap items-center gap-space-3 text-caption font-semibold tabular-nums">
              <template v-if="currentList.entity_type === 'CUSTOMER'">
                <span class="text-tone-warning">30天内 {{ summary.expiring_30d_count ?? 0 }} 家</span>
                <span v-if="summary.open_opportunity_amount_masked" class="font-normal text-muted-foreground">
                  无商机权限
                </span>
                <span v-else class="text-foreground">
                  合计 {{ formatCampaignCurrency(summary.open_opportunity_amount_total) }}
                </span>
              </template>
              <template v-else-if="currentList.entity_type === 'LEAD'">
                <span class="text-tone-success">已转化 {{ summary.converted_count ?? 0 }} 条</span>
                <span class="font-medium text-muted-foreground">待推进 {{ summary.active_lead_count ?? 0 }} 条</span>
              </template>
              <template v-else>
                <span class="text-brand">跟进中 {{ summary.open_opportunity_count ?? 0 }} 个</span>
                <span class="text-foreground">合计 {{ formatCampaignCurrency(summary.total_opportunity_amount) }}</span>
              </template>
            </div>
          </div>
          <div v-if="currentList.columns.length > 0" class="flex flex-wrap items-center gap-space-3 border-t border-hairline pt-space-2">
            <span
              v-for="col in currentList.columns"
              :key="col.column_key"
              class="text-caption font-semibold tabular-nums"
              :class="campaignTextToneClass(summaryForColumn(col.column_key)?.highlight_tone)"
            >
              {{ summaryForColumn(col.column_key)?.highlight_label }}
            </span>
          </div>
        </section>

        <div v-if="itemsError" class="rounded-xl border border-hairline bg-card p-space-6 shadow-1">
          <ErrorState variant="error" title="清单数据加载失败" :description="itemsError">
            <template #action>
              <Button type="button" variant="outline" size="sm" @click="void loadItems()">重试</Button>
            </template>
          </ErrorState>
        </div>

        <Empty v-else-if="!itemsLoading && rows.length === 0" class="rounded-xl border border-hairline bg-card shadow-1">
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <ListChecks class="size-5" aria-hidden="true" />
            </EmptyMedia>
            <EmptyTitle>{{ emptyStateMessage.title }}</EmptyTitle>
            <EmptyDescription>{{ emptyStateMessage.description }}</EmptyDescription>
          </EmptyHeader>
        </Empty>

        <template v-else>
          <article
            v-for="row in rows"
            :key="row.public_id"
            class="rounded-xl border border-hairline bg-card p-space-4 shadow-1"
            :class="highlightedItemId === row.public_id ? 'ring-2 ring-brand bg-brand/5' : ''"
            :data-campaign-row-id="row.public_id"
            @click="openEntityDetail(row)"
          >
            <div class="flex items-start justify-between gap-space-2">
              <div class="min-w-0 flex-1">
                <div class="truncate text-body font-semibold text-foreground">{{ row.entity.name }}</div>
                <div v-if="row.entity.subtitle" class="mt-space-1 truncate text-caption text-muted-foreground">
                  {{ row.entity.subtitle }}
                </div>
              </div>
              <span v-if="row.entity.owner_name" class="shrink-0 text-caption text-muted-foreground">
                {{ row.entity.owner_name }}
              </span>
            </div>

            <div class="mt-space-3 flex flex-wrap items-center gap-space-2">
              <span
                v-for="col in currentList.columns"
                :key="col.column_key"
                class="tone-surface rounded-pill px-space-2 py-space-1 text-caption"
                :data-tone="normalizeCampaignTone(row.custom_displays[col.column_key]?.tone)"
              >
                {{ col.name }}：{{ row.custom_displays[col.column_key]?.label || '未填' }}
              </span>
            </div>
          </article>

          <footer
            v-if="totalPages > 1"
            class="flex items-center justify-between gap-space-2 rounded-xl border border-hairline bg-card px-space-3 py-space-2 text-caption text-muted-foreground"
            data-testid="campaign-mobile-pagination"
          >
            <span>第 {{ page }} / {{ totalPages }} 页（共 {{ total }} {{ activeUnitLabel }}）</span>
            <div class="flex items-center gap-space-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                :disabled="page <= 1"
                @click="goToPage(page - 1)"
              >
                上一页
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                :disabled="page >= totalPages"
                @click="goToPage(page + 1)"
              >
                下一页
              </Button>
            </div>
          </footer>
        </template>
      </div>
      <!-- 桌面端左右分区卡片表工作台（对齐图 5） -->
      <div v-else class="flex min-h-0 flex-1 flex-col overflow-hidden" data-testid="campaign-desktop-table-area">
        <!-- 左右分区引导条 -->
        <div class="mb-space-2 grid grid-cols-12 items-center gap-space-3">
          <div class="col-span-6 rounded-lg bg-muted/60 px-space-3 py-space-1 text-caption text-muted-foreground">
            系统实时数据 · 与{{ activeEntityLabel }}管理自动同步，点名称滑出原有详情抽屉
          </div>
          <div class="col-span-6 rounded-lg border border-brand/20 bg-brand/5 px-space-3 py-space-1 text-caption font-medium text-brand">
            {{
              isArchivedList
                ? '本清单专属列（已归档只读 · 恢复为进行中后可继续行内编辑）'
                : '本清单专属列（点格子行内即改 · 最多 5 列，仅保存在当前清单）'
            }}
          </div>
        </div>

        <!-- 滚动表格区 -->
        <div class="min-h-0 flex-1 overflow-auto pr-space-1">
          <div v-if="itemsError" class="flex h-60 items-center justify-center rounded-xl border border-hairline bg-card shadow-1">
            <ErrorState variant="error" title="清单数据加载失败" :description="itemsError">
              <template #action>
                <Button type="button" variant="outline" @click="void loadItems()">重试</Button>
              </template>
            </ErrorState>
          </div>

          <div
            v-else-if="!itemsLoading && rows.length === 0"
            class="flex h-64 items-center justify-center rounded-xl border border-hairline bg-card shadow-1"
            data-testid="campaign-empty-items"
          >
            <Empty class="border-0">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <ListChecks class="size-5" aria-hidden="true" />
                </EmptyMedia>
                <EmptyTitle>{{ emptyStateMessage.title }}</EmptyTitle>
                <EmptyDescription>{{ emptyStateMessage.description }}</EmptyDescription>
              </EmptyHeader>
              <EmptyContent v-if="activeFilterCount > 0">
                <Button type="button" variant="outline" @click="resetFilters">清空筛选</Button>
              </EmptyContent>
              <EmptyContent v-else-if="currentList.can_add_items">
                <Button type="button" @click="addItemsDialogOpen = true">
                  <Plus class="size-4" aria-hidden="true" />
                  添加{{ activeEntityLabel }}
                </Button>
              </EmptyContent>
            </Empty>
          </div>

          <table v-else class="campaign-bento-table w-full min-w-[860px] border-separate border-spacing-y-2 text-left">
            <thead>
              <tr class="text-caption font-medium text-muted-foreground">
                <!-- 左半：4 个系统实时列（按对象类型定制，Q4=A） -->
                <template v-if="currentList.entity_type === 'CUSTOMER'">
                  <th class="px-space-4 py-space-1">客户名称</th>
                  <th class="px-space-3 py-space-1">负责人</th>
                  <th class="px-space-3 py-space-1">授权到期</th>
                  <th class="px-space-3 py-space-1 text-right">在跟商机额</th>
                </template>
                <template v-else-if="currentList.entity_type === 'LEAD'">
                  <th class="px-space-4 py-space-1">线索名称</th>
                  <th class="px-space-3 py-space-1">联系人 / 手机</th>
                  <th class="px-space-3 py-space-1">来源与状态</th>
                  <th class="px-space-3 py-space-1">负责人</th>
                </template>
                <template v-else>
                  <th class="px-space-4 py-space-1">商机与客户</th>
                  <th class="px-space-3 py-space-1">负责人</th>
                  <th class="px-space-3 py-space-1">阶段与赢率</th>
                  <th class="px-space-3 py-space-1 text-right">预计金额 / 成交日</th>
                </template>

                <!-- 右半：1–5 个专属列 -->
                <th
                  v-for="col in currentList.columns"
                  :key="col.column_key"
                  class="px-space-3 py-space-1 text-foreground"
                >
                  {{ col.name }}
                </th>

                <th class="px-space-3 py-space-1 text-right">操作</th>
              </tr>
            </thead>

            <tbody>
              <tr
                v-for="row in rows"
                :key="row.public_id"
                class="group transition-colors"
                :data-campaign-row-id="row.public_id"
                :data-entity-public-id="row.entity_public_id"
                :data-testid="`campaign-row-${row.entity_public_id}`"
              >
                <!-- CUSTOMER 系统列 -->
                <template v-if="currentList.entity_type === 'CUSTOMER'">
                  <td class="rounded-l-md border-y border-l px-space-4 py-space-3 align-middle transition-colors" :class="highlightedItemId === row.public_id ? 'border-brand/50 bg-brand/5' : 'border-hairline bg-card group-hover:bg-surface-inset'">
                    <button
                      type="button"
                      class="block max-w-48 text-left hover:text-brand focus-visible:outline-none"
                      :data-testid="`campaign-open-entity-${row.entity_public_id}`"
                      @click="openEntityDetail(row)"
                    >
                      <div class="truncate text-control-sm font-semibold text-foreground transition-colors hover:text-brand">
                        {{ row.entity.name }}
                      </div>
                      <div v-if="row.entity.subtitle" class="mt-space-1 truncate text-caption text-muted-foreground">
                        {{ row.entity.subtitle }}
                      </div>
                    </button>
                  </td>
                  <td class="border-y px-space-3 py-space-3 align-middle transition-colors" :class="highlightedItemId === row.public_id ? 'border-brand/50 bg-brand/5' : 'border-hairline bg-card group-hover:bg-surface-inset'">
                    <PersonAvatar
                      v-if="row.entity.owner_name"
                      :name="row.entity.owner_name"
                      :avatar="row.entity.owner_avatar_url ?? undefined"
                      size="sm"
                    />
                    <span v-else class="text-caption text-muted-foreground">公海未分配</span>
                  </td>
                  <td class="border-y px-space-3 py-space-3 align-middle transition-colors" :class="highlightedItemId === row.public_id ? 'border-brand/50 bg-brand/5' : 'border-hairline bg-card group-hover:bg-surface-inset'">
                    <span
                      class="inline-flex items-center gap-space-2 whitespace-nowrap text-caption font-semibold tabular-nums"
                      :class="campaignTextToneClass(row.entity.license_expiry_tone)"
                    >
                      <span
                        class="h-3.5 w-1 rounded-pill"
                        :class="campaignIndicatorBgClass(row.entity.license_expiry_tone)"
                      />
                      {{ row.entity.license_expiry_label || '未授权' }}
                    </span>
                  </td>
                  <td class="border-y px-space-3 py-space-3 text-right align-middle transition-colors" :class="highlightedItemId === row.public_id ? 'border-brand/50 bg-brand/5' : 'border-hairline bg-card group-hover:bg-surface-inset'">
                    <span
                      v-if="row.entity.open_opportunity_amount_masked"
                      class="text-caption text-muted-foreground"
                      data-testid="campaign-masked-opp-amount"
                    >
                      无商机权限
                    </span>
                    <span
                      v-else
                      class="whitespace-nowrap text-control-sm font-semibold tabular-nums text-foreground"
                    >
                      {{ formatCampaignCurrency(row.entity.open_opportunity_amount ?? 0) }}
                    </span>
                  </td>
                </template>

                <!-- LEAD 系统列 -->
                <template v-else-if="currentList.entity_type === 'LEAD'">
                  <td class="rounded-l-md border-y border-l px-space-4 py-space-3 align-middle transition-colors" :class="highlightedItemId === row.public_id ? 'border-brand/50 bg-brand/5' : 'border-hairline bg-card group-hover:bg-surface-inset'">
                    <button
                      type="button"
                      class="block max-w-60 text-left hover:text-brand focus-visible:outline-none"
                      :data-testid="`campaign-open-entity-${row.entity_public_id}`"
                      @click="openEntityDetail(row)"
                    >
                      <div class="flex items-center gap-space-2">
                        <span class="truncate text-control-sm font-semibold text-foreground transition-colors hover:text-brand">
                          {{ row.entity.name }}
                        </span>
                        <span
                          v-if="row.entity.is_converted"
                          class="tone-surface shrink-0 rounded-pill px-space-2 py-0.5 text-caption font-medium"
                          data-tone="success"
                        >
                          已转化
                        </span>
                      </div>
                      <div v-if="row.entity.subtitle" class="mt-space-1 truncate text-caption text-muted-foreground">
                        {{ row.entity.subtitle }}
                      </div>
                    </button>
                  </td>
                  <td class="border-y px-space-3 py-space-3 align-middle transition-colors" :class="highlightedItemId === row.public_id ? 'border-brand/50 bg-brand/5' : 'border-hairline bg-card group-hover:bg-surface-inset'">
                    <div class="text-caption font-medium text-foreground">{{ row.entity.contact_name || '-' }}</div>
                    <div class="mt-space-1 text-caption tabular-nums text-muted-foreground">{{ row.entity.contact_phone || '-' }}</div>
                  </td>
                  <td class="border-y px-space-3 py-space-3 align-middle transition-colors" :class="highlightedItemId === row.public_id ? 'border-brand/50 bg-brand/5' : 'border-hairline bg-card group-hover:bg-surface-inset'">
                    <div class="flex items-center gap-space-2">
                      <StatusBadge type="lead" :status="mapLeadStatusBadge(row.entity.status)" />
                      <span v-if="row.entity.source" class="truncate text-caption text-muted-foreground">{{ row.entity.source }}</span>
                    </div>
                  </td>
                  <td class="border-y px-space-3 py-space-3 align-middle transition-colors" :class="highlightedItemId === row.public_id ? 'border-brand/50 bg-brand/5' : 'border-hairline bg-card group-hover:bg-surface-inset'">
                    <PersonAvatar
                      v-if="row.entity.owner_name"
                      :name="row.entity.owner_name"
                      :avatar="row.entity.owner_avatar_url ?? undefined"
                      size="sm"
                    />
                    <span v-else class="text-caption text-muted-foreground">公海池</span>
                  </td>
                </template>

                <!-- OPPORTUNITY 系统列 -->
                <template v-else>
                  <td class="rounded-l-md border-y border-l px-space-4 py-space-3 align-middle transition-colors" :class="highlightedItemId === row.public_id ? 'border-brand/50 bg-brand/5' : 'border-hairline bg-card group-hover:bg-surface-inset'">
                    <button
                      type="button"
                      class="block max-w-60 text-left hover:text-brand focus-visible:outline-none"
                      :data-testid="`campaign-open-entity-${row.entity_public_id}`"
                      @click="openEntityDetail(row)"
                    >
                      <div class="truncate text-control-sm font-semibold text-foreground transition-colors hover:text-brand">
                        {{ row.entity.name }}
                      </div>
                      <div v-if="row.entity.customer_name" class="mt-space-1 truncate text-caption text-muted-foreground">
                        {{ row.entity.customer_name }}
                      </div>
                    </button>
                  </td>
                  <td class="border-y px-space-3 py-space-3 align-middle transition-colors" :class="highlightedItemId === row.public_id ? 'border-brand/50 bg-brand/5' : 'border-hairline bg-card group-hover:bg-surface-inset'">
                    <PersonAvatar
                      v-if="row.entity.owner_name"
                      :name="row.entity.owner_name"
                      :avatar="row.entity.owner_avatar_url ?? undefined"
                      size="sm"
                    />
                    <span v-else class="text-caption text-muted-foreground">-</span>
                  </td>
                  <td class="border-y px-space-3 py-space-3 align-middle transition-colors" :class="highlightedItemId === row.public_id ? 'border-brand/50 bg-brand/5' : 'border-hairline bg-card group-hover:bg-surface-inset'">
                    <div class="text-caption font-medium text-foreground">{{ row.entity.stage_name || row.entity.status_label || '-' }}</div>
                    <div v-if="row.entity.win_probability !== null && row.entity.win_probability !== undefined" class="mt-space-1 text-caption tabular-nums text-muted-foreground">
                      赢率 {{ row.entity.win_probability }}%
                    </div>
                  </td>
                  <td class="border-y px-space-3 py-space-3 text-right align-middle transition-colors" :class="highlightedItemId === row.public_id ? 'border-brand/50 bg-brand/5' : 'border-hairline bg-card group-hover:bg-surface-inset'">
                    <span class="whitespace-nowrap text-control-sm font-semibold tabular-nums text-foreground">
                      {{ formatCampaignCurrency(row.entity.total_amount ?? 0) }}
                    </span>
                    <div v-if="row.entity.expected_closing_date" class="mt-space-1 text-caption tabular-nums text-muted-foreground">
                      {{ row.entity.expected_closing_date }}
                    </div>
                  </td>
                </template>

                <!-- 右半：1–5 个专属列（行内即改） -->
                <td
                  v-for="(col, colIdx) in currentList.columns"
                  :key="col.column_key"
                  class="border-y px-space-2 py-space-3 align-middle transition-colors"
                  :class="[
                    highlightedItemId === row.public_id ? 'border-brand/50 bg-brand/5' : 'border-hairline bg-card group-hover:bg-surface-inset',
                    colIdx === 0 ? 'border-l border-dashed border-l-brand/25' : '',
                    col.field_type === 'SHORT_TEXT' ? 'max-w-52' : 'whitespace-nowrap',
                  ]"
                >
                  <CampaignInlineCell
                    :column="col"
                    :value="row.custom_values[col.column_key]"
                    :display="row.custom_displays[col.column_key] ?? null"
                    :editable="canInlineEdit"
                    :team-members="teamMembers"
                    :disabled-reason="isArchivedList ? '已归档清单为只读状态，恢复后可继续编辑' : '当前不可编辑'"
                    :test-id="`campaign-cell-${row.entity_public_id}-${col.column_key}`"
                    :on-save="(val) => handleCellSave(row, col, val)"
                  />
                </td>

                <!-- 行末操作：详情 + ··· -->
                <td class="rounded-r-md border-y border-r px-space-3 py-space-3 text-right align-middle transition-colors" :class="highlightedItemId === row.public_id ? 'border-brand/50 bg-brand/5' : 'border-hairline bg-card group-hover:bg-surface-inset'">
                  <div class="inline-flex items-center justify-end gap-space-1">
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      class="rounded-pill bg-muted/60 px-space-3 text-caption font-medium text-foreground hover:bg-muted"
                      @click="openEntityDetail(row)"
                    >
                      详情
                    </Button>
                    <DropdownMenu>
                      <DropdownMenuTrigger as-child>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon"
                          class="size-control-sm rounded-pill text-muted-foreground hover:text-foreground"
                          :aria-label="`更多操作：${row.entity.name}`"
                          :data-testid="`campaign-row-menu-${row.entity_public_id}`"
                        >
                          <MoreHorizontal class="size-4" aria-hidden="true" />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end" class="min-w-menu">
                        <DropdownMenuItem
                          :data-testid="`campaign-row-create-todo-${row.entity_public_id}`"
                          @select="openCreateCollaborationTodo(row)"
                        >
                          <ListChecks class="size-4 text-brand" aria-hidden="true" />
                          <span class="text-brand font-medium">新建协作待办</span>
                        </DropdownMenuItem>
                        <DropdownMenuItem @select="openEntityDetail(row)">
                          <ExternalLink class="size-4 text-muted-foreground" aria-hidden="true" />
                          打开{{ activeEntityLabel }}详情
                        </DropdownMenuItem>
                        <template v-if="currentList.can_manage && !isArchivedList">
                          <DropdownMenuSeparator />
                          <DropdownMenuItem
                            class="text-tone-danger"
                            :data-testid="`campaign-row-remove-${row.entity_public_id}`"
                            @select="void handleRemoveRow(row)"
                          >
                            <Trash2 class="size-4" aria-hidden="true" />
                            移出本清单
                          </DropdownMenuItem>
                        </template>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- ==================== 底部全量汇总条（翻页不变，对齐图 5） ==================== -->
        <section
          class="mt-space-3 flex flex-wrap items-center justify-between gap-space-4 rounded-xl border border-hairline bg-card px-space-4 py-space-3 shadow-1"
          aria-label="全量汇总"
          data-testid="campaign-summary-bar"
        >
          <div class="flex flex-wrap items-center gap-space-6">
            <div class="inline-flex items-center gap-space-2 text-control-sm font-semibold text-foreground">
              <span class="size-2 rounded-full bg-brand" aria-hidden="true" />
              <span data-testid="campaign-summary-total">
                全部 {{ summary.total_visible_count }} {{ activeUnitLabel }}汇总
              </span>
            </div>

            <!-- 客户汇总指标 -->
            <template v-if="currentList.entity_type === 'CUSTOMER'">
              <span class="text-caption font-semibold tabular-nums text-tone-warning" data-testid="campaign-summary-expiring">
                30天内 {{ summary.expiring_30d_count ?? 0 }} 家
              </span>
              <span
                v-if="summary.open_opportunity_amount_masked"
                class="text-caption text-muted-foreground"
                data-testid="campaign-summary-opp-masked"
              >
                在跟商机额无查看权限
              </span>
              <span
                v-else
                class="text-control-sm font-semibold tabular-nums text-foreground"
                data-testid="campaign-summary-opp-amount"
              >
                合计 {{ formatCampaignCurrency(summary.open_opportunity_amount_total) }}
              </span>
            </template>

            <!-- 线索汇总指标 -->
            <template v-else-if="currentList.entity_type === 'LEAD'">
              <span class="text-caption font-semibold tabular-nums text-tone-success" data-testid="campaign-summary-converted">
                已转化 {{ summary.converted_count ?? 0 }} 条
              </span>
              <span class="text-caption font-medium tabular-nums text-muted-foreground">
                待推进 {{ summary.active_lead_count ?? 0 }} 条
              </span>
            </template>

            <!-- 商机汇总指标 -->
            <template v-else>
              <span class="text-caption font-semibold tabular-nums text-brand">
                跟进中 {{ summary.open_opportunity_count ?? 0 }} 个
              </span>
              <span class="text-control-sm font-semibold tabular-nums text-foreground" data-testid="campaign-summary-opp-total">
                合计 {{ formatCampaignCurrency(summary.total_opportunity_amount) }}
              </span>
            </template>
          </div>

          <!-- 专属列全量汇总 -->
          <div class="flex flex-wrap items-center gap-space-4">
            <span
              v-for="col in currentList.columns"
              :key="col.column_key"
              class="text-caption font-semibold tabular-nums"
              :class="campaignTextToneClass(summaryForColumn(col.column_key)?.highlight_tone)"
              :data-testid="`campaign-summary-col-${col.column_key}`"
            >
              {{ summaryForColumn(col.column_key)?.highlight_label }}
            </span>
          </div>
        </section>

        <!-- ==================== 底部分页栏 ==================== -->
        <footer class="mt-space-2 flex flex-wrap items-center justify-between gap-space-2 text-caption text-muted-foreground">
          <span>
            显示第 {{ pageRangeStart }}–{{ pageRangeEnd }} 条，共 {{ total }} {{ activeUnitLabel }}{{ activeEntityLabel }} · 清单专属列实时保存并同步详情反显
          </span>
          <div v-if="totalPages > 1" class="flex items-center gap-space-1" data-testid="campaign-pagination">
            <button
              v-for="num in pageNumbers"
              :key="num"
              type="button"
              class="inline-flex size-control-sm items-center justify-center rounded-pill text-caption font-medium tabular-nums transition-colors"
              :class="
                num === page
                  ? 'bg-primary text-primary-foreground'
                  : 'text-muted-foreground hover:bg-muted hover:text-foreground'
              "
              :data-testid="`campaign-page-${num}`"
              @click="goToPage(num)"
            >
              {{ num }}
            </button>
          </div>
        </footer>
      </div>
    </template>

    <div
      v-else-if="itemsError"
      class="flex flex-1 items-center justify-center rounded-xl border border-hairline bg-card p-space-8 shadow-1"
      data-testid="campaign-items-error-fallback"
    >
      <ErrorState variant="error" title="清单数据加载失败" :description="itemsError">
        <template #action>
          <Button type="button" variant="outline" @click="void loadItems()">
            <RotateCcw class="size-3.5" aria-hidden="true" />
            重试
          </Button>
        </template>
      </ErrorState>
    </div>

    <!-- ==================== 弹窗与原地详情抽屉 ==================== -->
    <CampaignListFormDialog
      v-model:open="formDialogOpen"
      :mode="formDialogMode"
      :campaign-list="formDialogMode === 'edit' ? currentList : null"
      :allowed-entity-types="allowedEntityTypes"
      :can-manage-team-lists="canManageTeamLists"
      :templates="templates"
      @saved="void handleFormSaved($event)"
    />

    <CampaignAddItemsDialog
      v-if="currentList"
      v-model:open="addItemsDialogOpen"
      :campaign-list-id="currentList.public_id"
      :campaign-list-name="currentList.name"
      :entity-type="currentList.entity_type"
      @added="void handleItemsAdded()"
    />


    <CollaborationTodoCreateDialog
      v-model:open="todoDialogOpen"
      :locked-entity="todoLockedEntity"
      @saved="toast.success('已创建协作待办，可在「待办中心」查看')"
    />

    <LeadDetailSheet
      v-model:visible="leadSheetOpen"
      :lead-id="activeLeadId"
      @refresh="void loadItems()"
    />

    <CustomerDetailSheet
      v-model:visible="customerSheetOpen"
      :customer-id="activeCustomerId"
      @refresh="void loadItems()"
    />

    <OpportunityDetailSheet
      v-model:visible="opportunitySheetOpen"
      :opportunity-id="activeOpportunityId"
      @refresh="void loadItems()"
    />
  </div>
</template>

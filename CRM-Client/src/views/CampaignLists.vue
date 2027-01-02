<script setup lang="ts">
/**
 * CampaignLists.vue - 专题清单工作台
 * 复用全站 TopBarTabs + DataTable + CampaignInlineCell(InlineEditCell) + DesktopTableRowActions 体系。
 * - 左侧系统列：线索 / 客户 / 业务旅程实时主数据（点击行或名称打开原有详情抽屉）
 * - 右侧专属列：本清单 1–5 个专属列（虚线分隔，桌面端行内即改，已归档与移动端只读）
 * - 底部吸底汇总条：权限内全量汇总（翻页不变）+ 标准分页栏
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Archive,
  ArchiveRestore,
  Download,
  Filter,
  ListChecks,
  MoreHorizontal,
  Plus,
  RotateCcw,
  Settings2,
  Trash2,
} from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Progress } from '@/components/ui/progress'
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
  DataTable,
  ErrorState,
  PersonAvatar,
  SelectField,
  StatusBadge,
  TableRowActions,
  TableToolbarButton,
  TopBarTabs,
  type ActionConfig,
  type TableRowActionSet,
} from '@/components/crmwolf'
import type { ListFieldColumnConfig, ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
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
import DealJourneyDetailSheet from '@/components/panels/DealJourneyDetailSheet.vue'
import LeadDetailSheet from '@/components/panels/LeadDetailSheet.vue'
import { businessJourneyProgressTone } from '@/components/business-journey/businessJourneyStagePresentation'
import type { DealJourneyBoardStage } from '@/schemas/dealJourney'
import { useHeaderStore, type TabItem } from '@/stores/header'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { usePageTitle } from '@/composables/usePageTitle'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { EmptyStateReason, FeedbackError } from '@/types/feedback'
import { confirmDialog } from '@/utils/confirmDialog'
import { buildDataTableExportFileName, downloadBlob } from '@/utils/downloadBlob'
import { handleApiError } from '@/utils/errorHandler'

usePageTitle()

const ARCHIVED_TAB_KEY = '__ARCHIVED__'
/** 下拉选项不接受空值，用它表示「全部」（这一列不筛选） */
const ALL_FILTER_OPTION = '__ALL__'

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
const journeySheetOpen = ref(false)
const activeJourneyId = ref<string | null>(null)
const activeJourneyCustomerId = ref<string | null>(null)
const activeJourneyName = ref('')
const activeJourneyCustomerName = ref('')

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

const primarySelectColumn = computed<CampaignColumn | null>(
  () => currentList.value?.columns.find((col) => col.field_type === 'SINGLE_SELECT') ?? null,
)

const funnelFilterColumns = computed<CampaignColumn[]>(() => {
  const primaryKey = primarySelectColumn.value?.column_key
  return (currentList.value?.columns ?? []).filter((col) => col.column_key !== primaryKey)
})

const activeColumnFilterCount = computed(() => {
  let count = 0
  for (const val of Object.values(columnFilters.value)) {
    if (val && val.trim() !== '') count += 1
  }
  return count
})

const activeFunnelFilterCount = computed(() => {
  let count = 0
  for (const col of funnelFilterColumns.value) {
    const val = columnFilters.value[col.column_key]
    if (val !== undefined && val.trim() !== '') count += 1
  }
  return count
})

const activeFilterCount = computed(
  () => activeColumnFilterCount.value + (searchKeyword.value.trim() !== '' ? 1 : 0),
)

const showReplacementState = computed(
  () => listsError.value !== null || (!listsLoading.value && displayedSectionLists.value.length === 0),
)

const showStatusSummaryBar = computed(
  () =>
    currentList.value !== null
    && summary.value !== null
    && !showReplacementState.value
    && (
      isArchivedList.value
      || (primarySelectColumn.value !== null && summary.value.status_chips.length > 0)
      || activeFilterCount.value > 0
    ),
)

const showSummaryDock = computed(
  () => currentList.value !== null && summary.value !== null && !showReplacementState.value,
)

const tableLoadError = computed<FeedbackError | null>(() => {
  if (itemsError.value === null) return null
  return {
    title: '清单数据加载失败',
    description: itemsError.value,
    variant: 'error',
    retryable: true,
  }
})

const tableEmptyReason = computed<EmptyStateReason>(() => {
  if (activeFilterCount.value > 0) return 'filtered'
  if (summary.value && summary.value.total_raw_count > 0 && summary.value.total_visible_count === 0) {
    return 'forbidden'
  }
  return 'no-data'
})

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
      description: '团队共享清单按你的业务查看权限展示记录，暂不含可见对象。',
    }
  }
  return {
    title: `本专题清单暂无${activeEntityLabel.value}`,
    description: currentList.value?.can_add_items === true
      ? `点击右上角「+ 添加${activeEntityLabel.value}」，或从${currentList.value?.entity_type === 'DEAL_JOURNEY' ? '业务旅程' : `${activeEntityLabel.value}管理`}列表批量加入。`
      : '暂无可展示的清单记录。',
  }
})

// ==================== TopBarTabs Registration ====================
const topBarTabs = computed<TabItem[]>(() => {
  const items: TabItem[] = activeLists.value.map((item) => ({
    key: item.public_id,
    label: item.name,
    testId: `campaign-tab-${item.public_id}`,
  }))
  items.push({
    key: ARCHIVED_TAB_KEY,
    label: '已归档',
    dividerBefore: activeLists.value.length > 0,
    testId: 'campaign-archived-tab',
  })
  return items
})

const topBarActiveTab = computed<string>(() => {
  if (viewSection.value === 'ARCHIVED') return ARCHIVED_TAB_KEY
  return selectedListId.value ?? activeLists.value[0]?.public_id ?? ARCHIVED_TAB_KEY
})

useTopBarRegistration({
  tabs: topBarTabs,
  activeTab: topBarActiveTab,
  actions: () => [],
})

watch(
  () => headerStore.activeTab,
  (nextKey) => {
    if (!nextKey || nextKey === topBarActiveTab.value) return
    handleTopBarTabChange(nextKey)
  },
)

// ==================== DataTable Field Catalog ====================
const CAMPAIGN_FILTER_DISABLED_REASON = '专题清单通过工具栏专属列筛选弹层筛选'
const CAMPAIGN_SORT_DISABLED_REASON = '专题清单按清单内顺序展示'

function createCampaignField(key: string, label: string, column: ListFieldColumnConfig): ListFieldDefinition {
  return {
    key,
    label,
    column,
    filter: false,
    sort: false,
    export: false,
    summary: false,
    filterDisabledReason: CAMPAIGN_FILTER_DISABLED_REASON,
    sortDisabledReason: CAMPAIGN_SORT_DISABLED_REASON,
  }
}

const tableFields = computed<ListFieldDefinition[]>(() => {
  const list = currentList.value
  if (!list) {
    return [createCampaignField('entity_name', '名称', { width: '196px', fixed: 'left' })]
  }

  const systemFields: ListFieldDefinition[] =
    list.entity_type === 'CUSTOMER'
      ? [
          createCampaignField('entity_name', '客户名称', { width: '196px', fixed: 'left' }),
          createCampaignField('owner', '负责人', { width: '116px' }),
          createCampaignField('license_expiry', '授权到期', { width: '98px' }),
          createCampaignField('open_opportunity_amount', '在跟商机额', { width: '116px', align: 'right' }),
        ]
      : list.entity_type === 'LEAD'
        ? [
            createCampaignField('entity_name', '线索名称', { width: '196px', fixed: 'left' }),
            createCampaignField('contact', '联系人 / 手机', { width: '128px' }),
            createCampaignField('source_status', '来源与状态', { width: '150px' }),
            createCampaignField('owner', '负责人', { width: '116px' }),
          ]
        : [
            createCampaignField('entity_name', '旅程与客户', { width: '172px', fixed: 'left' }),
            createCampaignField('owner', '负责人', { width: '96px' }),
            createCampaignField('stage_progress', '阶段与进度', { width: '124px' }),
            createCampaignField('opportunity_amount', '商机金额', { width: '122px', align: 'right' }),
            createCampaignField('contract_payment', '合同 / 待回款', { width: '134px', align: 'right' }),
          ]

  const customFields: ListFieldDefinition[] = list.columns.map((col, idx) =>
    createCampaignField(`col_${col.column_key}`, col.name, {
      width: col.field_type === 'SHORT_TEXT'
        ? (list.entity_type === 'DEAL_JOURNEY' ? '142px' : '196px')
        : (list.entity_type === 'DEAL_JOURNEY' ? '100px' : '118px'),
      inlineEditable: canInlineEdit.value,
      headerClass: idx === 0 ? '!text-brand !border-l ![border-left-style:dashed] !border-l-brand/25' : '!text-brand',
      cellClass: idx === 0 ? '!border-l ![border-left-style:dashed] !border-l-brand/25' : undefined,
    }),
  )

  return [...systemFields, ...customFields]
})

function getRowActions(row: CampaignListItemRow): TableRowActionSet {
  const secondaryActions: ActionConfig[] = []
  if (currentList.value?.can_manage === true && !isArchivedList.value) {
    secondaryActions.push({
      id: 'delete',
      label: '移出本清单',
      icon: Trash2 as Component,
      destructive: true,
      risk: 'destructive',
      resultType: 'entity-deleted',
      handler: (): void => {
        void handleRemoveRow(row)
      },
    })
  }
  return {
    primaryActions: [
      {
        id: 'add-follow-up',
        label: '协作待办',
        desktopPrimary: true,
        icon: ListChecks as Component,
        resultType: 'entity-created',
        handler: (): void => {
          openCreateCollaborationTodo(row)
        },
      },
    ],
    secondaryActions,
  }
}

function getRowLabel(row: CampaignListItemRow): string {
  return `${activeEntityLabel.value} ${row.entity.name}`
}

function getRowTestId(row: CampaignListItemRow): string {
  return `campaign-row-${row.entity_public_id}`
}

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
    const el = window.document.querySelector<HTMLElement>(`[data-row-key="${itemPublicId}"]`)
    el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  })
  highlightTimer = setTimeout(() => {
    highlightedItemId.value = null
    highlightTimer = null
  }, 4500)
}

// ==================== Interactions ====================
function handleTopBarTabChange(key: string): void {
  headerStore.setActiveTab(key)
  if (key === ARCHIVED_TAB_KEY) {
    switchSection('ARCHIVED')
    return
  }
  const target = activeLists.value.find((item) => item.public_id === key)
  if (target) {
    selectList(target)
  }
}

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
    `确定将「${row.entity.name}」移出「${currentList.value.name}」吗？移出仅解除清单关联，不会删除原${activeEntityLabel.value}记录。`,
    '移出专题清单',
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
    `归档后「${target.name}」将移入「已归档」区变为只读留存，支持查阅、导出与随时恢复。`,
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

function handleSearchApply(value: string): void {
  searchKeyword.value = value
  void loadItems({ resetPage: true })
}

function handleSearchClear(): void {
  searchKeyword.value = ''
  void loadItems({ resetPage: true })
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

function applyColumnFilters(): void {
  filterOpen.value = false
  void loadItems({ resetPage: true })
}

function resetColumnFilters(): void {
  const primaryKey = primarySelectColumn.value?.column_key
  const primaryVal = primaryKey !== undefined ? columnFilters.value[primaryKey] : undefined
  if (primaryKey !== undefined && primaryVal !== undefined && primaryVal !== '') {
    columnFilters.value = { [primaryKey]: primaryVal }
  } else {
    columnFilters.value = {}
  }
  filterOpen.value = false
  void loadItems({ resetPage: true })
}

function resetFilters(): void {
  searchKeyword.value = ''
  columnFilters.value = {}
  filterOpen.value = false
  void loadItems({ resetPage: true })
}

function handlePageChange(nextPage: number): void {
  if (nextPage === page.value) return
  page.value = nextPage
  void loadItems()
}

function handlePageSizeChange(nextSize: number): void {
  if (nextSize === pageSize.value) return
  pageSize.value = nextSize
  page.value = 1
  void loadItems()
}

function openEntityDetail(row: CampaignListItemRow): void {
  if (row.entity_type === 'LEAD') {
    activeLeadId.value = row.entity_public_id
    leadSheetOpen.value = true
  } else if (row.entity_type === 'CUSTOMER') {
    activeCustomerId.value = row.entity_public_id
    customerSheetOpen.value = true
  } else if (row.entity_type === 'DEAL_JOURNEY') {
    activeJourneyId.value = row.entity_public_id
    activeJourneyCustomerId.value = row.entity.customer_public_id ?? null
    activeJourneyName.value = row.entity.name
    activeJourneyCustomerName.value = row.entity.customer_name ?? ''
    journeySheetOpen.value = true
  }
}

function handleJourneyViewCustomer(customerId: string): void {
  journeySheetOpen.value = false
  activeCustomerId.value = customerId
  customerSheetOpen.value = true
}

function toBoardStage(stage: string | null | undefined): DealJourneyBoardStage {
  const valid: readonly DealJourneyBoardStage[] = [
    'early_communication',
    'active_progress',
    'closing_soon',
    'contract_processing',
    'payment_processing',
    'invoice_processing',
    'approval_rejected',
    'completed',
    'lost',
  ]
  return valid.includes(stage as DealJourneyBoardStage)
    ? (stage as DealJourneyBoardStage)
    : 'early_communication'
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
      { value: ALL_FILTER_OPTION, label: '全部' },
      ...col.options.map((opt) => ({ value: opt.value, label: opt.label })),
      { value: '__EMPTY__', label: '未填写' },
    ]
  }
  if (col.field_type === 'TEAM_MEMBER') {
    return [
      { value: ALL_FILTER_OPTION, label: '全部' },
      ...teamMembers.value.map((m) => ({ value: m.id, label: m.name })),
      { value: '__EMPTY__', label: '未指派' },
    ]
  }
  return [
    { value: ALL_FILTER_OPTION, label: '全部' },
    { value: '__EMPTY__', label: '仅看未填' },
  ]
}

function handleColumnFilterChange(columnKey: string, val: unknown): void {
  const strVal = String(val ?? '')
  if (strVal === '' || strVal === ALL_FILTER_OPTION) {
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
  <div class="flex min-h-0 flex-1 flex-col gap-space-6 p-[var(--page-padding)] max-sm:gap-space-3 max-sm:pt-space-2">
    <DataTable
      :fields="tableFields"
      :data="rows"
      row-key="public_id"
      :loading="listsLoading || itemsLoading"
      :load-error="tableLoadError"
      :page="page"
      :page-size="pageSize"
      :total="total"
      height="calc(100vh - 65px)"
      height-strategy="fill"
      scroll-mode="contained"
      compact-pagination
      row-interactive
      detail-column-key="entity_name"
      :get-row-label="getRowLabel"
      :get-row-actions="getRowActions"
      :get-row-test-id="getRowTestId"
      :highlighted-row-key="highlightedItemId"
      :empty-reason="tableEmptyReason"
      :empty-title="emptyStateMessage.title"
      :empty-description="emptyStateMessage.description"
      :filtered-empty-title="emptyStateMessage.title"
      :filtered-empty-description="emptyStateMessage.description"
      v-model:search="searchKeyword"
      :search-enabled="Boolean(currentList) && !showReplacementState"
      search-placeholder="搜索名称、负责人、卡点…"
      :search-loading="itemsLoading"
      :summary-enabled="showSummaryDock"
      :summary-unit="activeUnitLabel"
      @update:page="handlePageChange"
      @update:page-size="handlePageSizeChange"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
      @filter-reset="resetFilters"
      @row-click="openEntityDetail"
      @retry="void loadItems()"
    >
      <!-- 顶栏清单切换（复用全站 TopBarTabs） -->
      <template #toolbarLeft>
        <TopBarTabs
          :tabs="topBarTabs"
          :active-tab="topBarActiveTab"
          :show-tab-popover="false"
          :can-add-view="!isMobile && allowedEntityTypes.length > 0"
          add-view-icon="plus"
          add-view-label="新建专题清单"
          add-view-test-id="campaign-create-btn"
          @change="handleTopBarTabChange"
          @add-view="openCreateDialog"
        />
      </template>

      <!-- 右侧图标工具栏（对齐全站图标按钮体系） -->
      <template v-if="currentList && !showReplacementState" #tableToolsIcons>
        <!-- 专属列筛选（剔除已在次级胶囊条承载的主单选状态列） -->
        <Popover v-if="funnelFilterColumns.length > 0" v-model:open="filterOpen">
          <PopoverTrigger as-child>
            <TableToolbarButton
              icon-only
              :active="activeFunnelFilterCount > 0"
              :count="activeFunnelFilterCount"
              tooltip="筛选专属列"
              aria-label="筛选专属列"
              data-testid="campaign-filter-btn"
            >
              <Filter class="size-icon-sm" aria-hidden="true" />
            </TableToolbarButton>
          </PopoverTrigger>
          <PopoverContent align="end" class="w-popover-md space-y-3 p-space-4">
            <div class="text-control-sm font-semibold text-foreground">筛选当前专题清单</div>
            <div v-for="col in funnelFilterColumns" :key="col.column_key">
              <SelectField
                :id="`campaign-filter-col-${col.column_key}`"
                :model-value="columnFilters[col.column_key] ?? ALL_FILTER_OPTION"
                :label="col.name"
                :options="filterOptionsForColumn(col)"
                @update:model-value="(val) => handleColumnFilterChange(col.column_key, val)"
              />
            </div>
            <div class="flex items-center justify-end gap-space-2 pt-space-2">
              <Button type="button" variant="ghost" size="sm" @click="resetColumnFilters">重置</Button>
              <Button type="button" size="sm" @click="applyColumnFilters">应用筛选</Button>
            </div>
          </PopoverContent>
        </Popover>

        <!-- 专属列设置 -->
        <TableToolbarButton
          v-if="currentList.can_manage && !isArchivedList"
          icon-only
          tooltip="专属列设置"
          aria-label="专属列设置"
          data-testid="campaign-column-settings-btn"
          @click="openColumnSettingsDialog"
        >
          <Settings2 class="size-icon-sm" aria-hidden="true" />
        </TableToolbarButton>

        <!-- 导出（进行中与已归档均支持） -->
        <TableToolbarButton
          v-if="currentList.can_export"
          icon-only
          :disabled="exporting"
          tooltip="导出专题清单"
          aria-label="导出专题清单"
          data-testid="campaign-export-btn"
          @click="handleExportCurrent"
        >
          <Download class="size-icon-sm" aria-hidden="true" />
        </TableToolbarButton>

        <!-- 更多操作（归档 / 恢复） -->
        <DropdownMenu v-if="currentList.can_manage">
          <DropdownMenuTrigger as-child>
            <TableToolbarButton
              icon-only
              tooltip="更多操作"
              aria-label="更多操作"
              data-testid="campaign-more-actions-btn"
            >
              <MoreHorizontal class="size-icon-sm" aria-hidden="true" />
            </TableToolbarButton>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" class="min-w-menu">
            <DropdownMenuItem
              v-if="!isArchivedList"
              data-testid="campaign-archive-btn"
              @select="void handleArchiveCurrent()"
            >
              <Archive class="size-4 text-muted-foreground" aria-hidden="true" />
              <span>归档清单</span>
            </DropdownMenuItem>
            <DropdownMenuItem
              v-else
              data-testid="campaign-restore-btn"
              @select="void handleRestoreCurrent()"
            >
              <ArchiveRestore class="size-4 text-muted-foreground" aria-hidden="true" />
              <span>恢复为进行中</span>
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </template>

      <!-- 单一主操作按钮 -->
      <template v-if="!isMobile && currentList?.can_add_items && !showReplacementState" #tableTools>
        <Button
          type="button"
          class="h-control gap-space-1 px-space-4 text-control-sm font-medium shadow-1"
          data-testid="campaign-add-items-btn"
          @click="addItemsDialogOpen = true"
        >
          <Plus class="size-3.5" aria-hidden="true" />
          添加{{ activeEntityLabel }}
        </Button>
      </template>

      <!-- 轻量状态快筛条 + 已归档清单切换（仅含主单选状态列、已归档或筛选态时显示） -->
      <template v-if="(viewSection === 'ARCHIVED' && archivedLists.length > 0) || showStatusSummaryBar" #subToolbar>
        <div class="flex flex-col gap-space-2">
          <!-- 已归档子切换 -->
          <div
            v-if="viewSection === 'ARCHIVED' && archivedLists.length > 0"
            class="flex flex-wrap items-center gap-space-2"
            data-testid="campaign-archived-selector"
          >
            <span class="text-caption text-muted-foreground">已归档清单</span>
            <button
              v-for="item in archivedLists"
              :key="item.public_id"
              type="button"
              class="inline-flex h-control-sm items-center gap-space-2 rounded-pill border px-space-3 text-caption transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              :class="
                selectedListId === item.public_id
                  ? 'border-brand bg-brand/10 font-semibold text-brand'
                  : 'border-hairline bg-card text-muted-foreground hover:border-border hover:text-foreground'
              "
              :data-testid="`campaign-archived-item-${item.public_id}`"
              @click="selectList(item)"
            >
              <span class="max-w-44 truncate">{{ item.name }}</span>
            </button>
          </div>

          <!-- 状态快筛胶囊（无主单选列时自动隐藏，不占行） -->
          <div
            v-if="showStatusSummaryBar && currentList && summary"
            class="flex flex-wrap items-center gap-space-2 text-caption"
            data-testid="campaign-status-summary-bar"
          >
            <span
              v-if="isArchivedList"
              class="tone-surface rounded-pill px-space-2 py-0.5 font-medium"
              data-tone="warning"
              data-testid="campaign-archived-readonly-badge"
            >
              已归档 · 只读
            </span>
            <template v-if="primarySelectColumn && summary.status_chips.length > 0">
              <span class="text-muted-foreground">{{ primarySelectColumn.name }}</span>
              <button
                v-for="chip in summary.status_chips"
                :key="chip.value"
                type="button"
                class="inline-flex h-control-sm items-center gap-space-1 rounded-pill border px-space-3 text-caption font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                :class="
                  columnFilters[primarySelectColumn.column_key] === chip.value
                    ? 'border-brand bg-brand/10 text-brand'
                    : chip.count > 0
                      ? 'border-hairline bg-card text-foreground hover:border-border'
                      : 'border-hairline bg-card text-muted-foreground hover:border-border hover:text-foreground'
                "
                :data-testid="`campaign-status-chip-${chip.value}`"
                @click="toggleStatusChipFilter(chip.value)"
              >
                <span
                  v-if="chip.count > 0"
                  class="size-1.5 shrink-0 rounded-full"
                  :class="campaignIndicatorBgClass(chip.tone)"
                  aria-hidden="true"
                />
                <span>{{ chip.label }}</span>
                <span v-if="chip.count > 0" class="tabular-nums text-muted-foreground">{{ chip.count }}</span>
              </button>
            </template>
            <button
              v-if="activeFilterCount > 0"
              type="button"
              class="rounded-sm px-space-1 text-caption font-medium text-brand hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              data-testid="campaign-clear-filters-btn"
              @click="resetFilters"
            >
              清空筛选
            </button>
          </div>
        </div>
      </template>

      <!-- 清单级错误或无清单空态（保持 TopBarTabs 常驻可切换/新建） -->
      <template v-if="showReplacementState" #replacement>
        <div
          v-if="listsError"
          class="flex h-full min-h-60 items-center justify-center rounded-xl border border-hairline bg-card p-space-8 shadow-1"
        >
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
          v-else
          class="flex h-full min-h-60 items-center justify-center rounded-xl border border-hairline bg-card p-space-8 shadow-1"
          data-testid="campaign-empty-lists"
        >
          <Empty class="border-0">
            <EmptyHeader>
              <EmptyMedia variant="icon">
                <ListChecks class="size-5" aria-hidden="true" />
              </EmptyMedia>
              <EmptyTitle>{{ viewSection === 'ARCHIVED' ? '暂无已归档专题清单' : '暂无进行中的专题清单' }}</EmptyTitle>
              <EmptyDescription>
                {{
                  viewSection === 'ARCHIVED'
                    ? '已归档的专题清单会在此只读留存，并支持随时恢复或导出。'
                    : '按线索、客户或业务旅程创建专题清单，或从对应列表批量加入。'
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
      </template>

      <!-- 空清单 CTA -->
      <template v-if="currentList?.can_add_items && tableEmptyReason === 'no-data'" #empty-actions>
        <Button type="button" data-testid="campaign-empty-add-items-btn" @click="addItemsDialogOpen = true">
          <Plus class="size-4" aria-hidden="true" />
          添加{{ activeEntityLabel }}
        </Button>
      </template>

      <!-- ==================== 系统列单元格 ==================== -->
      <template #cell-entity_name="{ row }">
        <div
          class="data-table-stacked-cell cursor-pointer"
          :data-testid="`campaign-open-entity-${row.entity_public_id}`"
          @click.stop="openEntityDetail(row)"
        >
          <div class="flex min-w-0 items-center gap-space-2">
            <span class="min-w-0 truncate font-semibold text-foreground transition-colors hover:text-brand">
              {{ row.entity.name }}
            </span>
            <span
              v-if="row.entity_type === 'LEAD' && row.entity.is_converted"
              class="tone-surface shrink-0 rounded-pill px-space-2 py-0.5 text-caption font-medium"
              data-tone="success"
            >
              已转化
            </span>
          </div>
          <span
            v-if="row.entity_type === 'DEAL_JOURNEY' ? row.entity.customer_name : row.entity.subtitle"
            class="min-w-0 truncate text-caption text-muted-foreground"
          >
            {{ row.entity_type === 'DEAL_JOURNEY' ? row.entity.customer_name : row.entity.subtitle }}
          </span>
        </div>
      </template>

      <template #cell-owner="{ row }">
        <PersonAvatar
          v-if="row.entity.owner_name"
          :name="row.entity.owner_name"
          :avatar-url="row.entity.owner_avatar_url"
          :seed="row.entity.owner_id ?? row.entity.owner_name"
          size="xs"
          tone="auto"
        />
        <span v-else class="text-caption text-muted-foreground">
          {{ currentList?.entity_type === 'CUSTOMER' ? '公海未分配' : currentList?.entity_type === 'LEAD' ? '公海池' : '—' }}
        </span>
      </template>

      <template #cell-license_expiry="{ row }">
        <span
          class="inline-flex min-w-0 max-w-full items-center gap-space-2 whitespace-nowrap text-caption font-semibold tabular-nums"
          :class="campaignTextToneClass(row.entity.license_expiry_tone)"
        >
          <span
            class="h-3.5 w-1 shrink-0 rounded-pill"
            :class="campaignIndicatorBgClass(row.entity.license_expiry_tone)"
            aria-hidden="true"
          />
          <span class="min-w-0 truncate">{{ row.entity.license_expiry_label || '未授权' }}</span>
        </span>
      </template>

      <template #cell-open_opportunity_amount="{ row }">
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
      </template>

      <template #cell-contact="{ row }">
        <div class="data-table-stacked-cell">
          <span class="truncate text-caption font-medium text-foreground">{{ row.entity.contact_name || '—' }}</span>
          <span class="truncate text-caption tabular-nums text-muted-foreground">{{ row.entity.contact_phone || '—' }}</span>
        </div>
      </template>

      <template #cell-source_status="{ row }">
        <div class="flex min-w-0 items-center gap-space-2">
          <StatusBadge type="lead" :status="mapLeadStatusBadge(row.entity.status)" />
          <span v-if="row.entity.source" class="min-w-0 truncate text-caption text-muted-foreground">
            {{ row.entity.source }}
          </span>
        </div>
      </template>

      <template #cell-stage_progress="{ row }">
        <div class="data-table-stacked-cell gap-space-1">
          <div class="flex min-w-0 items-center">
            <StatusBadge type="businessJourney" :status="toBoardStage(row.entity.board_stage)" />
          </div>
          <div class="flex items-center gap-space-2">
            <Progress
              :model-value="row.entity.cumulative_progress_percent ?? 0"
              :tone="businessJourneyProgressTone(toBoardStage(row.entity.board_stage))"
              class="h-1.5 min-w-[48px] flex-1"
              :aria-label="`${row.entity.name} 累计进度 ${row.entity.cumulative_progress_percent ?? 0}%`"
            />
            <span class="w-8 shrink-0 text-right text-caption font-medium tabular-nums text-muted-foreground">
              {{ row.entity.cumulative_progress_percent ?? 0 }}%
            </span>
          </div>
        </div>
      </template>

      <template #cell-opportunity_amount="{ row }">
        <span class="min-w-0 max-w-full truncate whitespace-nowrap text-control-sm font-semibold tabular-nums text-foreground">
          {{ formatCampaignCurrency(row.entity.opportunity_amount ?? 0) }}
        </span>
      </template>

      <template #cell-contract_payment="{ row }">
        <div
          v-if="row.entity.contract_amount_masked && row.entity.payment_remaining_masked"
          class="flex justify-end"
          data-testid="campaign-masked-journey-finance"
        >
          <span class="text-caption text-muted-foreground">—</span>
        </div>
        <div v-else class="data-table-stacked-cell items-end">
          <span
            v-if="row.entity.contract_amount_masked"
            class="whitespace-nowrap text-caption text-muted-foreground"
            data-testid="campaign-masked-contract-amount"
          >
            —
          </span>
          <span
            v-else-if="row.entity.contract_amount !== null && row.entity.contract_amount !== undefined"
            class="min-w-0 max-w-full truncate whitespace-nowrap text-control-sm font-semibold tabular-nums text-foreground"
          >
            {{ formatCampaignCurrency(row.entity.contract_amount) }}
          </span>
          <span v-else class="whitespace-nowrap text-caption text-muted-foreground">—</span>

          <span
            v-if="row.entity.payment_remaining_masked"
            class="whitespace-nowrap text-caption text-muted-foreground"
            data-testid="campaign-masked-payment-amount"
          >
            {{ !row.entity.contract_amount_masked && (row.entity.contract_count ?? 0) === 0 ? '尚未签约' : '—' }}
          </span>
          <span
            v-else-if="row.entity.payment_remaining_amount !== null && row.entity.payment_remaining_amount !== undefined"
            class="whitespace-nowrap text-caption tabular-nums"
            :class="row.entity.payment_remaining_amount > 0 ? 'font-medium text-tone-warning' : 'text-tone-success'"
          >
            {{ row.entity.payment_remaining_amount > 0 ? `待回 ${formatCampaignCurrency(row.entity.payment_remaining_amount)}` : '已回清' }}
          </span>
          <span
            v-else-if="!row.entity.contract_amount_masked && (row.entity.contract_count ?? 0) === 0"
            class="whitespace-nowrap text-caption text-muted-foreground"
          >
            尚未签约
          </span>
          <span v-else class="whitespace-nowrap text-caption text-muted-foreground">—</span>
        </div>
      </template>

      <!-- ==================== 动态专属列单元格 ==================== -->
      <template
        v-for="col in currentList?.columns ?? []"
        :key="col.column_key"
        #[`cell-col_${col.column_key}`]="{ row }"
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
      </template>

      <!-- ==================== 桌面端吸底全量汇总条 ==================== -->
      <template #summary-dock>
        <section
          v-if="currentList && summary"
          class="flex min-h-touch-target flex-wrap items-center justify-between gap-space-4 rounded-lg border border-hairline bg-card px-space-4 py-space-2 shadow-1"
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

            <template v-if="currentList.entity_type === 'CUSTOMER'">
              <span
                class="text-caption font-semibold tabular-nums"
                :class="(summary.expiring_30d_count ?? 0) > 0 ? 'text-tone-warning' : 'text-foreground'"
                data-testid="campaign-summary-expiring"
              >
                30天内到期 {{ summary.expiring_30d_count ?? 0 }} 家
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
                在跟商机额合计 {{ formatCampaignCurrency(summary.open_opportunity_amount_total) }}
              </span>
            </template>

            <template v-else-if="currentList.entity_type === 'LEAD'">
              <span
                class="text-caption font-semibold tabular-nums"
                :class="(summary.converted_count ?? 0) > 0 ? 'text-tone-success' : 'text-foreground'"
                data-testid="campaign-summary-converted"
              >
                已转化 {{ summary.converted_count ?? 0 }} 条
              </span>
              <span class="text-caption font-medium tabular-nums text-muted-foreground">
                待推进 {{ summary.active_lead_count ?? 0 }} 条
              </span>
            </template>

            <template v-else>
              <span
                class="text-caption font-semibold tabular-nums"
                :class="(summary.active_journey_count ?? 0) > 0 ? 'text-brand' : 'text-foreground'"
                data-testid="campaign-summary-active-journeys"
              >
                进行中 {{ summary.active_journey_count ?? 0 }} 个
              </span>
              <span class="text-caption font-medium tabular-nums text-muted-foreground" data-testid="campaign-summary-owner-count">
                覆盖负责人 {{ summary.owner_count ?? 0 }} 人
              </span>
              <span class="text-caption font-semibold tabular-nums text-foreground" data-testid="campaign-summary-avg-progress">
                平均进度 {{ summary.average_progress_percent !== null && summary.average_progress_percent !== undefined ? `${summary.average_progress_percent}%` : '—' }}
              </span>
              <span class="text-control-sm font-semibold tabular-nums text-foreground" data-testid="campaign-summary-opp-total">
                商机总额 {{ formatCampaignCurrency(summary.total_opportunity_amount) }}
              </span>
              <span
                v-if="!summary.contract_amount_masked && summary.total_contract_amount !== null && summary.total_contract_amount !== undefined"
                class="text-control-sm font-semibold tabular-nums text-foreground"
                data-testid="campaign-summary-contract-total"
              >
                合同总额 {{ formatCampaignCurrency(summary.total_contract_amount) }}
              </span>
              <span
                v-if="!summary.payment_remaining_masked && summary.total_payment_remaining_amount !== null && summary.total_payment_remaining_amount !== undefined"
                class="text-control-sm font-semibold tabular-nums"
                :class="summary.total_payment_remaining_amount > 0 ? 'text-tone-warning' : 'text-foreground'"
                data-testid="campaign-summary-payment-remaining-total"
              >
                待回款总额 {{ formatCampaignCurrency(summary.total_payment_remaining_amount) }}
              </span>
            </template>
          </div>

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
      </template>

      <!-- ==================== 移动端全量汇总与卡片 ==================== -->
      <template #mobile-summary>
        <section
          v-if="currentList && summary"
          class="space-y-2 rounded-lg border border-hairline bg-card px-space-4 py-space-3 shadow-1"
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
                <span :class="(summary.expiring_30d_count ?? 0) > 0 ? 'text-tone-warning' : 'text-foreground'">30天内 {{ summary.expiring_30d_count ?? 0 }} 家</span>
                <span v-if="summary.open_opportunity_amount_masked" class="font-normal text-muted-foreground">
                  无商机权限
                </span>
                <span v-else class="text-foreground">
                  合计 {{ formatCampaignCurrency(summary.open_opportunity_amount_total) }}
                </span>
              </template>
              <template v-else-if="currentList.entity_type === 'LEAD'">
                <span :class="(summary.converted_count ?? 0) > 0 ? 'text-tone-success' : 'text-foreground'">已转化 {{ summary.converted_count ?? 0 }} 条</span>
                <span class="font-medium text-muted-foreground">待推进 {{ summary.active_lead_count ?? 0 }} 条</span>
              </template>
              <template v-else>
                <span :class="(summary.active_journey_count ?? 0) > 0 ? 'text-brand' : 'text-foreground'">进行中 {{ summary.active_journey_count ?? 0 }} 个</span>
                <span class="text-muted-foreground">平均 {{ summary.average_progress_percent !== null && summary.average_progress_percent !== undefined ? `${summary.average_progress_percent}%` : '—' }}</span>
                <span class="text-foreground">商机 {{ formatCampaignCurrency(summary.total_opportunity_amount) }}</span>
                <span
                  v-if="!summary.contract_amount_masked && summary.total_contract_amount !== null && summary.total_contract_amount !== undefined"
                  class="text-foreground"
                >
                  合同 {{ formatCampaignCurrency(summary.total_contract_amount) }}
                </span>
                <span
                  v-if="!summary.payment_remaining_masked && summary.total_payment_remaining_amount !== null && summary.total_payment_remaining_amount !== undefined"
                  :class="summary.total_payment_remaining_amount > 0 ? 'text-tone-warning' : 'text-foreground'"
                >
                  待回 {{ formatCampaignCurrency(summary.total_payment_remaining_amount) }}
                </span>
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
      </template>

      <template #mobile-card="{ row }">
        <div class="flex flex-col gap-space-2">
          <div class="flex items-start justify-between gap-space-2">
            <div class="min-w-0 flex-1">
              <div class="truncate text-body font-semibold text-foreground">{{ row.entity.name }}</div>
              <div
                v-if="row.entity_type === 'DEAL_JOURNEY' ? row.entity.customer_name : row.entity.subtitle"
                class="mt-space-1 truncate text-caption text-muted-foreground"
              >
                {{ row.entity_type === 'DEAL_JOURNEY' ? row.entity.customer_name : row.entity.subtitle }}
              </div>
            </div>
            <PersonAvatar
              v-if="row.entity.owner_name"
              :name="row.entity.owner_name"
              :avatar-url="row.entity.owner_avatar_url"
              :seed="row.entity.owner_id ?? row.entity.owner_name"
              size="xs"
              tone="auto"
            />
          </div>

          <div
            v-if="row.entity_type === 'DEAL_JOURNEY'"
            class="flex flex-wrap items-center gap-space-2 text-caption tabular-nums"
          >
            <StatusBadge type="businessJourney" :status="toBoardStage(row.entity.board_stage)" />
            <span class="font-medium text-muted-foreground">
              进度 {{ row.entity.cumulative_progress_percent ?? 0 }}%
            </span>
            <span class="font-semibold text-foreground">
              商机 {{ formatCampaignCurrency(row.entity.opportunity_amount ?? 0) }}
            </span>
            <span
              v-if="!row.entity.contract_amount_masked && row.entity.contract_amount !== null && row.entity.contract_amount !== undefined"
              class="text-foreground"
            >
              合同 {{ formatCampaignCurrency(row.entity.contract_amount) }}
            </span>
            <span
              v-if="!row.entity.payment_remaining_masked && row.entity.payment_remaining_amount !== null && row.entity.payment_remaining_amount !== undefined && row.entity.payment_remaining_amount > 0"
              class="font-medium text-tone-warning"
            >
              待回 {{ formatCampaignCurrency(row.entity.payment_remaining_amount) }}
            </span>
          </div>

          <div v-if="currentList && currentList.columns.length > 0" class="flex flex-wrap items-center gap-space-2">
            <span
              v-for="col in currentList.columns"
              :key="col.column_key"
              class="tone-surface rounded-pill px-space-2 py-0.5 text-caption"
              :data-tone="normalizeCampaignTone(row.custom_displays[col.column_key]?.tone)"
            >
              {{ col.name }}：{{ row.custom_displays[col.column_key]?.label || '未填' }}
            </span>
          </div>
        </div>
      </template>

      <template #mobile-actions="{ row }">
        <TableRowActions
          :row="row"
          v-bind="getRowActions(row)"
          size="lg"
        />
      </template>
    </DataTable>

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

    <DealJourneyDetailSheet
      v-model:visible="journeySheetOpen"
      :customer-id="activeJourneyCustomerId"
      :customer-name="activeJourneyCustomerName"
      :journey-id="activeJourneyId"
      :journey-name="activeJourneyName"
      @refresh="void loadItems()"
      @view-customer="handleJourneyViewCustomer"
    />
  </div>
</template>

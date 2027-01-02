<script setup lang="ts" generic="T extends Record<string, any>">
/**
 * DataTable - 统一表格组件
 * 符合 list-page.md 规范：
 * - 固定高度卡片，内部滚动
 * - 表头固定（sticky）
 * - 底部分页固定
 * - 固定左侧识别列，右侧默认不固定，中间横向滚动
 * - 桌面行操作采用“主操作 + 更多菜单”，右键作为快捷入口
 * - 统一样式（行高 44px、语义表头背景等）
 */
import { computed, nextTick, onBeforeUnmount, provide, ref, useSlots, watch } from 'vue'
import { toast } from 'vue-sonner'
import {
  Pagination,
  PaginationContent,
  PaginationEllipsis,
  PaginationItem,
  PaginationPrevious,
  PaginationNext
} from '@/components/ui/pagination'
import { Inbox, Lock, Pencil, SearchX } from 'lucide-vue-next'
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle
} from '@/components/ui/empty'
import LoadingSkeleton from './LoadingSkeleton.vue'
import RefreshProgressBar from './RefreshProgressBar.vue'
import MobileInfiniteSentinel from './MobileInfiniteSentinel.vue'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import ListFilterPopover from './ListFilterPopover.vue'
import ListAdvancedTools from './ListAdvancedTools.vue'
import type { DataTableExportDialogField } from './DataTableExportDialog.vue'
import ListViewStateSummary from './ListViewStateSummary.vue'
import {
  viewPreferenceApi,
  type SummaryMetric,
  type ViewDisplayMode,
  type ViewPreferenceConfig,
  type ViewPreferenceScope,
} from '@/api/viewPreference'
import type { ListSummaryResponse } from '@/api/listSummary'
import DataTableSummaryRow from './DataTableSummaryRow.vue'
import MobileListSummaryBar, { type MobileSummaryMetricConfig } from './MobileListSummaryBar.vue'
import DataTableSearch from './DataTableSearch.vue'
import SelectField from './SelectField.vue'
import type { ColumnConfigOption } from './columnConfigTypes'
import type { ListFilterCondition } from './listFilterTypes'
import {
  buildFilterSummaryItems,
  buildSortSummaryItems,
  countColumnConfigDiffs,
  countHiddenColumns,
  DATA_TABLE_FILTER_FIELDS_KEY,
} from './listViewState'
import type { ListSortCondition } from './listSortTypes'
import {
  projectListFieldCatalog,
  type DataTableColumn,
  type ListFieldDefinition,
  type ListFieldGroupMeta,
} from './listFieldCatalog'
import { buildPaginationEntries, type PaginationEntry } from './paginationWindow'
import {
  parseWidthPx,
  resolveAdaptiveColumnWidths,
  type MeasuredColumnMetrics,
} from './dataTableAutoWidth'
import { findOverflowTooltipCandidate } from './dataTableOverflow'
import {
  ContextMenu,
  ContextMenuContent,
  ContextMenuTrigger
} from '@/components/ui/context-menu'
import TableRowContextMenuContent from './TableRowContextMenuContent.vue'
import DesktopTableRowActions from './DesktopTableRowActions.vue'
import {
  getDesktopTableRowActionsWidth,
  hasVisibleTableRowActions,
  type TableRowActionSet
} from './tableRowActionGroups'
import {
  getEmptyStateCopy,
  resolveDataViewState,
  type DataViewState,
  type EmptyStateReason,
  type FeedbackError
} from '@/types/feedback'

// ==================== Props ====================
interface Props {
  /** 列表字段注册表：列、筛选、排序、字段配置的唯一来源，按能力投影，不再接收 columns / filterFields / sortFields */
  fields: ListFieldDefinition[]
  /** 可选字段分组元数据（传入后列配置/筛选/排序浮层启用分组视图与草稿交互） */
  fieldGroups?: readonly ListFieldGroupMeta[] | undefined
  /** 数据源 */
  data: T[]
  /** 行标识字段 */
  rowKey?: keyof T
  /** 是否启用行选择 */
  selectable?: boolean
  /** 当前已选行标识 */
  selectedRowKeys?: (string | number)[]
  /** 是否允许选择某一行 */
  getRowSelectable?: (row: T, index: number) => boolean
  /** 不可勾选行原因提示（桌面端通过 ui/tooltip 展示） */
  getRowSelectDisabledReason?: (row: T, index: number) => string | undefined
  /** 单次勾选上限（未传不限制；线索/客户传 50） */
  maxSelectedCount?: number | undefined
  /** 移动端卡片是否渲染复选框（默认 false，CRM-318 窄屏不提供多选） */
  mobileSelectable?: boolean | undefined
  /** 兼容旧页面的加载状态；有既有数据时会显示刷新态而不是替换整个表格 */
  loading?: boolean
  /** 可选的统一读取状态，逐步替代 loading 布尔值 */
  viewState?: DataViewState | null
  /** 首次加载或刷新失败时的结构化错误 */
  loadError?: FeedbackError | null
  /** 空状态原因；未传入时根据当前筛选条件推断 */
  emptyReason?: EmptyStateReason | null
  /** 总条数（用于分页） */
  total: number
  /** 当前页码 */
  page: number
  /** 每页条数 */
  pageSize: number
  /** 每页条数选项 */
  pageSizes?: number[]
  /** 兼容旧页面的固定高度；新页面优先使用 heightStrategy */
  height?: string
  /** 表格卡片高度策略 */
  heightStrategy?: 'legacy' | 'fill' | 'page' | 'auto'
  /** 纵向滚动责任 */
  scrollMode?: 'contained' | 'page' | 'none' | undefined
  /** 窄屏分页使用紧凑布局 */
  compactPagination?: boolean
  /** 空状态标题（无数据 / 未创建场景） */
  emptyTitle?: string
  /** 空状态说明（无数据 / 未创建场景） */
  emptyDescription?: string
  /** 筛选无匹配时的自定义标题；未传时使用「未找到匹配结果」 */
  filteredEmptyTitle?: string
  /** 筛选无匹配时的自定义说明 */
  filteredEmptyDescription?: string
  /** 默认固定左侧列数（默认 1，优先级低于 column.fixed） */
  fixedLeftCount?: number
  /** 默认固定右侧列数（默认 0，优先级低于 column.fixed） */
  fixedRightCount?: number
  /** 行是否可作为整体交互目标（指针增强；标准 table 行不进入 Tab 顺序） */
  rowInteractive?: boolean
  /** 详情入口承载列；未提供时使用首个可见数据列 */
  detailColumnKey?: string
  /** 用于生成详情入口的对象识别文案，不传时读取详情列值 */
  getRowLabel?: (row: T, index: number) => string
  /** 桌面行操作与右键 / 键盘菜单的动作来源；不传则不显示行操作 */
  getRowActions?: (row: T, index: number) => TableRowActionSet | null | undefined
  /** 视图应用中 */
  viewApplying?: boolean
  /** 视图应用失败 */
  viewApplyError?: FeedbackError | null
  /** 当前筛选条件（用户设置） */
  filters?: ListFilterCondition[]
  /** 当前请求实际生效的筛选条件；用于状态摘要和空状态判断 */
  effectiveFilters?: ListFilterCondition[] | undefined
  /** 当前排序条件 */
  sorts?: ListSortCondition[]
  /** 窄视口展示模式 */
  mobileMode?: 'card' | 'table'
  /** 移动端兜底卡片标题字段 */
  mobileTitleKey?: string
  /** 移动端兜底卡片副标题字段 */
  mobileSubtitleKey?: string
  /** 移动端兜底卡片状态字段 */
  mobileStatusKey?: string
  /** 移动端兜底卡片元信息字段 */
  mobileMetaKeys?: string[]
  /** 移动端启用无限滚动（<768px 隐藏页码分页，自动触发 load-more） */
  mobileInfiniteScroll?: boolean | undefined
  /** 移动端是否还有更多数据；未传时默认按 data.length < total 推断 */
  mobileHasMore?: boolean | undefined
  /** 移动端无限加载下一页中 */
  mobileLoadingMore?: boolean | undefined
  /** 视图偏好 key，设置后可读取/保存列偏好 */
  viewKey?: string
  /** 是否启用字段配置 */
  columnConfigEnabled?: boolean
  /** 外部字段配置，用于自定义视图覆盖默认字段偏好 */
  columnPreferenceConfig?: ViewPreferenceConfig | null
  /** 字段配置保存模式：默认偏好或外部视图 */
  columnPreferenceMode?: 'default' | 'custom'
  /** 预设视图会话内强制可见的列 key（不写入个人/团队列偏好） */
  forcedVisibleColumns?: readonly string[] | undefined
  /** 是否允许把当前筛选另存为视图 */
  filterViewSaveEnabled?: boolean
  /** 是否启用统一搜索；搜索与筛选、视图状态分离 */
  searchEnabled?: boolean
  /** 已提交的统一搜索词 */
  search?: string
  /** 统一搜索占位文案，由页面声明可搜索字段范围 */
  searchPlaceholder?: string
  /** 搜索按钮加载状态 */
  searchLoading?: boolean
  /** 筛选视图保存中 */
  filterViewSaveLoading?: boolean
  viewDisplayMode?: ViewDisplayMode | null
  /** 当前是列表、看板还是图表。看板和图表时隐藏表格与分页，工具栏页签由页面自己画 */
  /** 配置入口标签 */
  viewConfigTriggerLabel?: string
  /** 配置面板标题 */
  viewConfigPanelTitle?: string
  /** 是否允许从状态条另存当前视图。配置浮层不再提供另存 */
  canSaveCurrentView?: boolean
  /** 状态条另存进行中 */
  viewSaveLoading?: boolean
  /** 是否启用导出；由页面结合独立导出权限决定 */
  exportEnabled?: boolean
  /** 导出弹窗标题与文件名前缀 */
  exportTitle?: string
  /** 异步导出处理器；组件等待 Promise，成功后关闭弹窗，失败时保留弹窗与已选字段 */
  // exactOptionalPropertyTypes rejects an undefined default for a function prop.
  // eslint-disable-next-line vue/require-default-prop
  exportHandler?: (fieldKeys: string[]) => Promise<void>
  /** 用页面内容替换表格、状态和分页，仅保留工具栏和筛选行 */
  contentHidden?: boolean
  /** 工具栏是否显示排序。关掉后筛选行仍可读到当前排序 */
  sortControlsEnabled?: boolean
  /** 筛选行是否写出排序 */
  summaryShowsSorts?: boolean
  /** 筛选行是否写出隐藏列 */
  summaryShowsHiddenColumns?: boolean
  /** 筛选行清除范围。all 同时清筛选、排序和隐藏列 */
  summaryClearScope?: 'all' | 'filters' | 'filters-and-sorts'
  /** 只读嵌入：只渲染表格，不出工具栏、状态摘要、分页与行菜单；窄视口保持表格并在容器内横向滚动。 */
  embedded?: boolean
  /** 桌面端条目卡密度：default（业务列表 56px）| compact（设置类配置列表 44px） */
  density?: 'default' | 'compact'
  /** 当前激活视图作用域（用于团队共享视图脏态提示） */
  activeViewScope?: 'built-in' | 'team' | 'personal' | undefined
  /** 当前激活视图名称 */
  activeViewName?: string | undefined
  /** 当前用户是否可管理团队共享视图 */
  canManageTeamView?: boolean | undefined
  /** 当前团队共享视图是否有未保存修改 */
  teamViewDirty?: boolean | undefined
  /** 团队视图修改摘要文案 */
  teamViewDirtySummary?: string | undefined
  /** 更新团队共享视图加载态 */
  updateTeamViewLoading?: boolean | undefined
  /** 是否启用全量列底汇总行与移动端汇总条 */
  summaryEnabled?: boolean | undefined
  /** 全量汇总响应数据 */
  summaryData?: ListSummaryResponse | null | undefined
  /** 汇总加载中 */
  summaryLoading?: boolean | undefined
  /** 汇总错误文案 */
  summaryError?: string | null | undefined
  /** 外部受控列汇总指标偏好 */
  summaryPreferences?: Record<string, SummaryMetric> | undefined
  /** 汇总总条数单位（默认「条」） */
  summaryUnit?: string | undefined
  /** 移动端顶部汇总条指标配置 */
  mobileSummaryMetrics?: readonly MobileSummaryMetricConfig[] | undefined
  /** 高亮行标识（如专题清单定位聚焦行） */
  highlightedRowKey?: string | number | null | undefined
  /** 可选自定义行 data-testid 生成器 */
  getRowTestId?: ((row: T, index: number) => string | undefined) | undefined
}

const props = withDefaults(defineProps<Props>(), {
  fieldGroups: undefined,
  rowKey: 'id',
  selectable: false,
  selectedRowKeys: () => [],
  getRowSelectable: () => true,
  getRowSelectDisabledReason: () => undefined,
  maxSelectedCount: undefined,
  mobileSelectable: false,
  loading: false,
  viewState: null,
  loadError: null,
  pageSizes: () => [10, 20, 50, 100],
  height: 'calc(100vh - 200px)',
  heightStrategy: 'legacy',
  scrollMode: undefined,
  compactPagination: false,
  emptyTitle: '暂无数据',
  emptyReason: null,
  emptyDescription: '',
  filteredEmptyTitle: '',
  filteredEmptyDescription: '',
  fixedLeftCount: 1,
  fixedRightCount: 0,
  rowInteractive: false,
  detailColumnKey: '',
  getRowLabel: () => '',
  getRowActions: () => undefined,
  filters: () => [],
  sorts: () => [],
  mobileMode: 'card',
  embedded: false,
  density: 'default',
  mobileTitleKey: '',
  mobileSubtitleKey: '',
  mobileStatusKey: '',
  mobileMetaKeys: () => [],
  mobileInfiniteScroll: false,
  // 显式 undefined：否则 Vue 布尔转换会把未传变成 false，推断分支失效
  mobileHasMore: undefined,
  mobileLoadingMore: false,
  viewKey: '',
  columnConfigEnabled: false,
  columnPreferenceConfig: null,
  columnPreferenceMode: 'default',
  forcedVisibleColumns: undefined,
  filterViewSaveEnabled: false,
  filterViewSaveLoading: false,
  viewDisplayMode: null,
  viewConfigTriggerLabel: '字段配置',
  viewConfigPanelTitle: '字段配置',
  canSaveCurrentView: false,
  viewSaveLoading: false,
  exportEnabled: false,
  exportTitle: '列表',
  contentHidden: false,
  sortControlsEnabled: true,
  summaryShowsSorts: true,
  summaryShowsHiddenColumns: true,
  summaryClearScope: 'all',
  searchEnabled: false,
  search: '',
  searchPlaceholder: '',
  searchLoading: false,
  viewApplying: false,
  viewApplyError: null,
  effectiveFilters: undefined,
  activeViewScope: 'built-in',
  activeViewName: '',
  canManageTeamView: false,
  teamViewDirty: false,
  teamViewDirtySummary: '',
  updateTeamViewLoading: false,
  summaryEnabled: false,
  summaryData: null,
  summaryLoading: false,
  summaryError: null,
  summaryPreferences: undefined,
  summaryUnit: '条',
  mobileSummaryMetrics: () => [],
  highlightedRowKey: null,
  getRowTestId: undefined,
})

  // ==================== Emits ====================
  const emit = defineEmits<{
    'update:page': [value: number]
    'update:page-size': [value: number]
    'update:selectedRowKeys': [value: (string | number)[]]
    'selection-limit-exceeded': [limit: number]
    retry: []
    'row-click': [row: T, index: number]
    'update:filters': [value: ListFilterCondition[]]
    'filter-apply': [value: ListFilterCondition[]]
    'filter-reset': []
    'update:sorts': [value: ListSortCondition[]]
    'sort-apply': [value: ListSortCondition[]]
    'sort-reset': []
    'column-config-current-change': [value: ViewPreferenceConfig]
    'column-config-save': [value: ViewPreferenceConfig]
    'column-config-reset': []
    'save-current-view': []
    'save-filter-view': [filters: ListFilterCondition[]]
    'remove-filter': [id: string]
    'clear-filters': []
    'retry-view-apply': []
    'update:search': [value: string]
    'search-apply': [value: string]
    'search-clear': []
    'load-more': []
    'update-team-view': []
    'restore-team-view': []
    'save-personal-view': []
    'summary-retry': []
    'summary-change': [summaries: Record<string, SummaryMetric>]
    'update:summaryPreferences': [summaries: Record<string, SummaryMetric>]
  }>()

// ==================== Computed ====================
const selectedRowKeySet = computed<Set<string | number>>(() => new Set(props.selectedRowKeys))
const selectableRows = computed(() => props.data
  .map((row, index) => ({ row, index, key: getRowKey(row, index) }))
  .filter(({ row, index }) => props.selectable && props.getRowSelectable(row, index)))
const selectedRowsOnPage = computed<T[]>(() =>
  props.data.filter((row, index) => selectedRowKeySet.value.has(getRowKey(row, index)))
)
const selectedSelectableOnPageCount = computed<number>(() =>
  selectableRows.value.filter(({ key }) => selectedRowKeySet.value.has(key)).length
)
const effectivePageSelectionCap = computed<number>(() => {
  if (props.maxSelectedCount === undefined) return selectableRows.value.length
  return Math.min(selectableRows.value.length, props.maxSelectedCount)
})
const allSelectableRowsSelected = computed<boolean>(() =>
  selectableRows.value.length > 0 && selectedSelectableOnPageCount.value >= effectivePageSelectionCap.value
)
const someSelectableRowsSelected = computed<boolean>(() =>
  selectedSelectableOnPageCount.value > 0 && !allSelectableRowsSelected.value
)
const totalPages = computed<number>(() => Math.ceil(props.total / props.pageSize))
const resolvedMobileHasMore = computed<boolean>(() => {
  if (props.mobileHasMore !== undefined) return props.mobileHasMore
  return props.data.length < props.total
})
const effectiveViewState = computed<DataViewState>(() =>
  resolveDataViewState({
    loading: props.loading,
    dataCount: props.data.length,
    hasError: props.loadError !== null,
    explicitState: props.viewState
  })
)
const effectiveScrollMode = computed<'contained' | 'page' | 'none'>(() => {
  if (props.scrollMode !== undefined) return props.scrollMode
  if (props.heightStrategy === 'page' || props.heightStrategy === 'auto') return 'page'
  return 'contained'
})
const rowActionSets = computed(() => props.data.map((row, index) => resolveRowActions(row, index)))
const hasDesktopRowActions = computed(() =>
  rowActionSets.value.some((actions) => hasVisibleTableRowActions(actions))
)
const desktopActionsColumnWidth = computed(() =>
  getDesktopTableRowActionsWidth(rowActionSets.value)
)
const measuredActionsWidth = ref<number | null>(null)
const effectiveActionsColumnWidth = computed(() =>
  hasDesktopRowActions.value
    ? (measuredActionsWidth.value ?? desktopActionsColumnWidth.value)
    : 0
)
const listBodyHidden = computed(() =>
  props.contentHidden || props.viewDisplayMode === 'board'
)
const tableCardStyle = computed<Record<string, string>>(() => {
  const style: Record<string, string> = {}
  if (props.embedded || props.heightStrategy === 'page' || props.heightStrategy === 'auto') {
    // 嵌入态及 page/auto 高度策略按内容增高。
  } else {
    // 固定高度优先于 fill：列表页显式传入的 height 是防止页面随行数增长的
    // 关键约束。fill 只负责让表格内容区在这个固定卡片内占满剩余空间。
    style['height'] = props.height
  }
  if (hasDesktopRowActions.value) {
    style['--data-table-actions-width'] = `${effectiveActionsColumnWidth.value}px`
  }
  return style
})
const resolvedMobileMode = computed<'card' | 'table'>(() => (props.embedded ? 'table' : props.mobileMode))
const isInitialLoading = computed(() => !listBodyHidden.value && effectiveViewState.value === 'loading')
const isRefreshing = computed(() => effectiveViewState.value === 'refreshing')
const skeletonColumnCount = computed(() => Math.min(Math.max(tableColumns.value.length || 5, 3), 6))
const hasBlockingError = computed(() =>
  effectiveViewState.value === 'error' && props.data.length === 0
)
const hasRefreshError = computed(() =>
  effectiveViewState.value === 'error' && props.data.length > 0
)
const hasActiveSearch = computed(() => (props.search ?? '').trim().length > 0)
const emptyReason = computed<EmptyStateReason>(() =>
  props.emptyReason ?? (effectiveFilters.value.length > 0 || hasActiveSearch.value ? 'filtered' : 'no-data')
)
const emptyCopy = computed(() => {
  if (emptyReason.value === 'filtered') {
    return getEmptyStateCopy('filtered', {
      ...(props.filteredEmptyTitle !== '' ? { title: props.filteredEmptyTitle } : {}),
      ...(props.filteredEmptyDescription !== '' ? { description: props.filteredEmptyDescription } : {})
    })
  }
  return getEmptyStateCopy(emptyReason.value, {
    ...(props.emptyTitle !== '暂无数据' ? { title: props.emptyTitle } : {}),
    ...(props.emptyDescription !== '' ? { description: props.emptyDescription } : {})
  })
})
const emptyIcon = computed(() => {
  if (emptyReason.value === 'filtered') return SearchX
  if (emptyReason.value === 'forbidden') return Lock
  return Inbox
})
const paginationEntries = computed<PaginationEntry[]>(() =>
  buildPaginationEntries(props.page, totalPages.value)
)
const projectedFields = computed(() => projectListFieldCatalog(props.fields, props.fieldGroups))
const tableColumns = computed<DataTableColumn[]>(() => projectedFields.value.columns)
const normalizedFilterFields = computed(() => projectedFields.value.filterFields)
provide(DATA_TABLE_FILTER_FIELDS_KEY, normalizedFilterFields)
const normalizedFilters = computed<ListFilterCondition[]>(() => props.filters ?? [])
const effectiveFilters = computed<ListFilterCondition[]>(() => props.effectiveFilters ?? normalizedFilters.value)
const filterViewSaveAvailable = computed(() => props.filterViewSaveEnabled === true)
const filterViewSaving = computed(() => props.filterViewSaveLoading === true)
const normalizedSortFields = computed(() => projectedFields.value.sortFields)
const normalizedSorts = computed<ListSortCondition[]>(() => props.sorts ?? [])
const filterSummaryItems = computed(() =>
  buildFilterSummaryItems(effectiveFilters.value, normalizedFilterFields.value)
)
const sortSummaryItems = computed(() =>
  buildSortSummaryItems(normalizedSorts.value, normalizedSortFields.value)
)
const hiddenColumnCount = computed(() => countHiddenColumns(columnConfigOptions.value))
const toolbarSortFields = computed(() => (
  props.sortControlsEnabled ? normalizedSortFields.value : []
))
const hasAdvancedTools = computed(() =>
  toolbarSortFields.value.length > 0
  || isColumnConfigAvailable.value
  || exportAvailable.value
)
const hasTableTools = computed(() =>
  props.searchEnabled || normalizedFilterFields.value.length > 0 || hasAdvancedTools.value
)
const filterPopoverRef = ref<{ openPopover: (fieldKey?: string) => void } | null>(null)

function handleOpenFilterPopover(fieldKey?: string): void {
  filterPopoverRef.value?.openPopover(fieldKey)
}
const pageSizeOptions = computed(() => {
  const sizes = props.pageSize > 0 && !props.pageSizes.includes(props.pageSize)
    ? [...props.pageSizes, props.pageSize].sort((a, b) => a - b)
    : props.pageSizes
  return sizes.map((size) => ({
    value: String(size),
    label: `${size} 条/页`
  }))
})

type ProcessedColumn = DataTableColumn & {
  fixed?: 'left' | 'right' | undefined
  index: number
  sourceIndex: number
}

const defaultColumnPreferenceConfig = ref<ViewPreferenceConfig | null>(null)
const localDefaultSummaries = ref<Record<string, SummaryMetric> | null>(null)
const summaryPreferenceSaveSeq = ref(0)
const draftColumnPreferenceConfig = ref<ViewPreferenceConfig | null>(null)
const activeColumnConfigScope = ref<ViewPreferenceScope>('personal')
const columnConfigLoading = ref(false)
const columnConfigSaving = ref(false)
const columnPreferenceLoadSeq = ref(0)

const isColumnConfigAvailable = computed(() =>
  props.columnConfigEnabled && props.viewKey.trim() !== ''
)

function resolveColumns(columns: DataTableColumn[]): ProcessedColumn[] {
  const cols = columns.map((col, index) => {
    let fixed: 'left' | 'right' | undefined = col.fixed

    // 自动固定左侧列（除非已有 explicit fixed 配置）
    if (!fixed && index < props.fixedLeftCount) {
      fixed = 'left'
    }

    // 自动固定右侧列（除非已有 explicit fixed 配置）
    if (!fixed && index >= columns.length - props.fixedRightCount) {
      fixed = 'right'
    }

    return { ...col, fixed, index, sourceIndex: index }
  })

  return cols
}

function isColumnConfigurable(column: ProcessedColumn): boolean {
  if (column.configurable !== undefined) return column.configurable
  return column.key !== 'actions' && column.fixed === undefined
}

function isColumnHideable(column: ProcessedColumn): boolean {
  if (column.hideable !== undefined) return column.hideable
  return column.key !== 'actions' && column.fixed === undefined
}

function applyColumnPreference(
  columns: ProcessedColumn[],
  config: ViewPreferenceConfig | null,
  forcedVisibleColumns?: readonly string[],
): ProcessedColumn[] {
  const preferenceByKey = new Map((config?.columns ?? []).map((column) => [column.key, column]))
  const forcedVisibleSet = forcedVisibleColumns && forcedVisibleColumns.length > 0
    ? new Set(forcedVisibleColumns)
    : null
  const decoratedColumns = columns.map((column) => {
    const preference = preferenceByKey.get(column.key)
    const defaultVisible = column.visible ?? true
    const isForcedVisible = forcedVisibleSet?.has(column.key) === true
    return {
      ...column,
      visible: isForcedVisible ? true : (isColumnHideable(column) ? preference?.visible ?? defaultVisible : defaultVisible),
      preferredOrder: isColumnConfigurable(column) ? preference?.order ?? column.sourceIndex * 10 : column.sourceIndex * 10,
    }
  })
  const left = decoratedColumns.filter((column) => column.fixed === 'left')
  const middle = decoratedColumns
    .filter((column) => column.fixed === undefined)
    .sort((a, b) => {
      const orderDiff = a.preferredOrder - b.preferredOrder
      return orderDiff === 0 ? a.sourceIndex - b.sourceIndex : orderDiff
    })
  const right = decoratedColumns.filter((column) => column.fixed === 'right')

  return [...left, ...middle, ...right].map((column, index) => ({ ...column, index }))
}

function buildColumnPreferenceConfig(columns: ColumnConfigOption[]): ViewPreferenceConfig {
  const existingConfig = effectiveColumnPreferenceConfig.value
  const activeMode = props.viewDisplayMode === 'table' || props.viewDisplayMode === 'board'
    ? props.viewDisplayMode
    : existingConfig?.display_mode
  const summaries = effectiveSummaryPreferences.value
  const shouldIncludeSummaries =
    Object.keys(summaries).length > 0 || existingConfig?.summaries !== undefined
  return {
    ...(existingConfig ?? { version: 1, columns: [] }),
    version: 1,
    columns: columns
      .filter((column) => column.configurable || column.hideable)
      .map((column, index) => ({
        key: column.key,
        order: index * 10,
        visible: column.visible,
      })),
    ...(activeMode === undefined ? {} : { display_mode: activeMode }),
    ...(shouldIncludeSummaries ? { summaries: { ...summaries } } : {}),
  }
}

const effectiveColumnPreferenceConfig = computed(() =>
  draftColumnPreferenceConfig.value ??
  (props.columnPreferenceMode === 'custom' ? props.columnPreferenceConfig : defaultColumnPreferenceConfig.value)
)

const effectiveSummaryPreferences = computed<Record<string, SummaryMetric>>(() => {
  if (props.columnPreferenceMode === 'custom') {
    return {
      ...(props.columnPreferenceConfig?.summaries ?? {}),
      ...(props.summaryPreferences ?? {}),
    }
  }
  return {
    ...(defaultColumnPreferenceConfig.value?.summaries ?? {}),
    ...(localDefaultSummaries.value ?? {}),
    ...(props.summaryPreferences ?? {}),
  }
})


const defaultResolvedColumns = computed<ProcessedColumn[]>(() => resolveColumns(tableColumns.value))
const defaultVisibleByKey = computed(() => {
  const result: Record<string, boolean> = {}
  for (const column of defaultResolvedColumns.value) {
    result[column.key] = column.visible !== false
  }
  return result
})
const defaultColumnConfigOptions = computed<ColumnConfigOption[]>(() =>
  defaultResolvedColumns.value.map((column) => ({
    key: column.key,
    title: column.title,
    visible: column.visible !== false,
    defaultVisible: column.visible !== false,
    fixed: column.fixed,
    group: column.group,
    configurable: isColumnConfigurable(column),
    hideable: isColumnHideable(column)
  }))
)

const preferredColumns = computed<ProcessedColumn[]>(() =>
  applyColumnPreference(
    defaultResolvedColumns.value,
    effectiveColumnPreferenceConfig.value,
    draftColumnPreferenceConfig.value === null ? props.forcedVisibleColumns : undefined,
  )
)

const processedColumns = computed<ProcessedColumn[]>(() =>
  preferredColumns.value
    .filter((column) => column.visible !== false)
    .map((column, index) => ({ ...column, index }))
)

const NUMERIC_SUMMARY_KINDS = new Set(['currency', 'number', 'percent'])

const hasVisibleNumericSummaryColumn = computed(() => {
  const hiddenSet = new Set(props.summaryData?.hidden_columns ?? [])
  return processedColumns.value.some((column) => {
    const summary = column.summary
    if (!summary || !NUMERIC_SUMMARY_KINDS.has(summary.kind)) return false
    const apiKey = summary.apiKey ?? column.key
    return !hiddenSet.has(apiKey)
  })
})

const slots = useSlots()
const hasCustomSummaryDock = computed(() => Boolean(slots['summary-dock']))
const isSummaryRowVisible = computed(() =>
  props.summaryEnabled === true
  && !props.embedded
  && !listBodyHidden.value
  && !isInitialLoading.value
  && !hasBlockingError.value
  && (
    hasCustomSummaryDock.value
    || (
      hasVisibleNumericSummaryColumn.value
      && (
        props.summaryLoading === true
        || Boolean(props.summaryError)
        || (props.summaryData !== null ? props.summaryData.total > 0 : props.total > 0)
      )
    )
  )
)
const isMobileSummaryVisible = computed(() =>
  props.summaryEnabled === true
  && !props.embedded
  && (
    Boolean(slots['mobile-summary'])
    || props.summaryLoading === true
    || Boolean(props.summaryError)
    || (props.summaryData !== null ? props.summaryData.total > 0 : props.total > 0)
  )
)
// 汇总区已经报了总数时，分页栏 / 列表底端不再重复；汇总计算失败时那里没有总数，改由分页栏报
const hasSummaryError = computed(() => Boolean(props.summaryError))
const isTotalInSummaryRow = computed(() =>
  isSummaryRowVisible.value && (hasCustomSummaryDock.value || !hasSummaryError.value)
)
const isTotalInMobileSummary = computed(() =>
  isMobileSummaryVisible.value && (Boolean(slots['mobile-summary']) || !hasSummaryError.value)
)
const isBatchBarVisible = computed(() =>
  Boolean(slots['batch-bar'])
  && selectedRowsOnPage.value.length > 0
  && !listBodyHidden.value
  && !props.embedded
  && !isInitialLoading.value
  && !hasBlockingError.value
)
const tableCardClass = computed(() => ({
  'data-table-card--fill': props.heightStrategy === 'fill',
  'data-table-card--page': effectiveScrollMode.value === 'page',
  'data-table-card--auto': props.heightStrategy === 'auto',
  'data-table-card--no-scroll': effectiveScrollMode.value === 'none',
  'data-table-card--compact-pagination': props.compactPagination,
  'data-table-card--embedded': props.embedded,
  'data-table-card--compact': props.density === 'compact',
  'data-table-card--has-summary': isSummaryRowVisible.value,
  'data-table-card--has-batch-bar': isBatchBarVisible.value,
  'has-desktop-row-actions': hasDesktopRowActions.value
}))
const primaryColumnKey = computed(() =>
  processedColumns.value.find((column) => column.role === undefined)?.key
)

const columnConfigOptions = computed<ColumnConfigOption[]>(() =>
  preferredColumns.value.map((column) => ({
    key: column.key,
    title: column.title,
    visible: column.visible !== false,
    defaultVisible: defaultVisibleByKey.value[column.key] !== false,
    fixed: column.fixed,
    group: column.group,
    configurable: isColumnConfigurable(column),
    hideable: isColumnHideable(column)
  }))
)

const columnConfigActiveCount = computed(() => {
  if (!isColumnConfigAvailable.value) return 0
  return countColumnConfigDiffs(columnConfigOptions.value, defaultColumnConfigOptions.value)
})
const columnConfigActive = computed(() =>
  isColumnConfigAvailable.value && columnConfigActiveCount.value > 0
)

const exportDialogFields = computed<DataTableExportDialogField[]>(() => {
  const exportByFieldKey = new Map(
    projectedFields.value.exportFields.map((field) => [field.fieldKey, field]),
  )
  const columnSourced = preferredColumns.value.flatMap((column) => {
    const field = exportByFieldKey.get(column.key)
    if (field === undefined || field.source !== 'column') return []
    return [{ ...field, visible: column.visible !== false }]
  })
  const exportOnly = projectedFields.value.exportFields
    .filter((field) => field.source === 'export-only')
    .map((field) => ({ ...field, visible: false }))
  return [...columnSourced, ...exportOnly]
})
const exportAvailable = computed(() => props.exportEnabled && props.exportHandler !== undefined)

const dataColumns = computed(() => processedColumns.value.filter((col) => col.key !== 'actions'))
const fallbackTitleColumn = computed(() =>
  dataColumns.value.find((col) => col.key === props.mobileTitleKey) ?? dataColumns.value[0]
)
const fallbackSubtitleColumn = computed(() =>
  dataColumns.value.find((col) => col.key === props.mobileSubtitleKey) ?? dataColumns.value[1]
)
const fallbackStatusColumn = computed(() =>
  dataColumns.value.find((col) => col.key === props.mobileStatusKey)
)
const detailColumn = computed(() =>
  dataColumns.value.find((column) => column.key === props.detailColumnKey) ?? dataColumns.value[0]
)

function getDetailLabel(row: T, index: number): string {
  const configuredLabel = props.getRowLabel(row, index).trim()
  if (configuredLabel.length > 0) return `查看${configuredLabel}详情`

  const value: unknown = detailColumn.value === undefined ? undefined : row[detailColumn.value.key]
  const fallbackLabel = value === null || value === undefined || String(value).trim() === ''
    ? `第 ${index + 1} 行`
    : String(value).trim()
  return `查看${fallbackLabel}详情`
}

function isDetailColumn(column: ProcessedColumn): boolean {
  return props.rowInteractive && detailColumn.value?.key === column.key
}

const hasMultilineColumn = computed(() =>
  processedColumns.value.some((col) => col.multiline === true)
)
const fallbackMetaColumns = computed(() => {
  const explicit = props.mobileMetaKeys
    .map((key) => dataColumns.value.find((col) => col.key === key))
    .filter((col): col is NonNullable<typeof col> => Boolean(col))
  if (explicit.length > 0) return explicit
  return dataColumns.value.filter((col) =>
    col.key !== fallbackTitleColumn.value?.key &&
    col.key !== fallbackSubtitleColumn.value?.key &&
    col.key !== fallbackStatusColumn.value?.key
  ).slice(0, 3)
})

/**
 * 计算固定列的 left/right 偏移
 * - 固定左侧列累加前面的固定列宽度
 * - 固定右侧列累加后面的固定列宽度
 */
const adaptiveColumnWidths = ref<Record<string, number>>({})
const adaptiveTableWidth = ref<number | null>(null)

const getFixedOffset = (col: { index: number; key?: string; width?: string; fixed?: 'left' | 'right' | undefined }): string | undefined => {
  if (col.fixed === 'left') {
    let offset = props.selectable ? 40 : 0
    for (let i = 0; i < col.index; i++) {
      const prevCol = processedColumns.value[i]
      if (!prevCol) continue
      if (prevCol.fixed === 'left') {
        const widthValue = adaptiveColumnWidths.value[prevCol.key] ?? parseWidthPx(prevCol.width) ?? 120
        offset += widthValue
      }
    }
    return `${offset}px`
  }

  if (col.fixed === 'right') {
    let offset = 'var(--data-table-actions-width, 0px)'
    for (let i = processedColumns.value.length - 1; i > col.index; i--) {
      const nextCol = processedColumns.value[i]
      if (!nextCol) continue
      if (nextCol.fixed === 'right') {
        const widthValue = adaptiveColumnWidths.value[nextCol.key] ?? parseWidthPx(nextCol.width) ?? 120
        offset += ` + ${widthValue}px`
      }
    }
    return `calc(${offset})`
  }

  return undefined
}

function getSummaryFixedOffset(col: DataTableColumn): string {
  const matched = processedColumns.value.find((item) => item.key === col.key)
  if (matched === undefined) return ''
  return getFixedOffset(matched) ?? ''
}

// 滚动位置与常显细横向滚动条几何状态
const scrollLeft = ref(0)
const maxScrollLeft = ref(0)
const scrollTop = ref(0)
const contentClientWidth = ref(0)
const contentScrollWidth = ref(0)
const hScrollTrackRef = ref<HTMLElement | null>(null)
const isDraggingHScroll = ref(false)

const showLeftShadow = computed(() => scrollLeft.value > 0)
const showRightShadow = computed(() => scrollLeft.value < maxScrollLeft.value - 1)
const isHorizontallyOverflowing = computed(() => maxScrollLeft.value > 1)
const isScrolledVertically = computed(() => scrollTop.value > 2)
const showDockedHScroll = computed(() =>
  !props.embedded
  && !listBodyHidden.value
  && !isInitialLoading.value
  && !hasBlockingError.value
  && isHorizontallyOverflowing.value
)

const hScrollThumbPct = computed(() => {
  if (contentScrollWidth.value <= 0 || contentClientWidth.value <= 0) return 100
  const ratio = Math.min(1, contentClientWidth.value / contentScrollWidth.value)
  return Math.max(8, Math.min(100, ratio * 100))
})

const hScrollThumbStyle = computed<Record<string, string>>(() => {
  const thumbPct = hScrollThumbPct.value
  const progress = maxScrollLeft.value > 0
    ? Math.min(1, Math.max(0, scrollLeft.value / maxScrollLeft.value))
    : 0
  const leftPct = progress * (100 - thumbPct)
  return {
    width: `${thumbPct.toFixed(2)}%`,
    left: `${leftPct.toFixed(2)}%`,
  }
})

// 单例代理溢出全文 Tooltip 状态（仅真实截断时弹出）
const tableBodyRef = ref<HTMLTableSectionElement | null>(null)
const overflowTooltipOpen = ref(false)
const overflowTooltipText = ref('')
const overflowTooltipRect = ref<{ left: number; top: number; width: number; height: number } | null>(null)
let overflowTooltipTarget: HTMLElement | null = null
let overflowTooltipTimer: ReturnType<typeof setTimeout> | null = null

const overflowTooltipAnchorStyle = computed<Record<string, string>>(() => {
  const rect = overflowTooltipRect.value
  if (rect === null) {
    return { left: '0px', top: '0px', width: '0px', height: '0px' }
  }
  return {
    left: `${rect.left}px`,
    top: `${rect.top}px`,
    width: `${rect.width}px`,
    height: `${rect.height}px`,
  }
})

// 独立吸底汇总条 DOM 引用与列宽 / 滚动条占位同步状态
const tableContentRef = ref<HTMLElement | null>(null)
const tableRef = ref<HTMLTableElement | null>(null)
const summaryScrollerRef = ref<HTMLElement | null>(null)
const summaryColumnWidths = ref<number[]>([])
const summaryTableWidth = ref<number | null>(null)
const summaryScrollbarWidth = ref(0)

let summaryLayoutRaf: number | null = null
let adaptiveMeasureRaf: number | null = null
let lastMeasuredContainerWidth = 0
let scrollSyncLock: 'content' | 'summary' | null = null
let scrollSyncUnlockRaf: number | null = null
let lastSyncedSummaryScrollLeft = 0
let lastSyncedContentScrollLeft = 0
let activeHScrollCleanup: (() => void) | null = null

const mainColStyles = computed<{ width?: string }[]>(() => {
  const styles: { width?: string }[] = []
  if (props.selectable) {
    styles.push({ width: '40px' })
  }
  for (const col of processedColumns.value) {
    const solved = adaptiveColumnWidths.value[col.key]
    if (solved !== undefined) {
      styles.push({ width: `${solved}px` })
    } else if (col.width !== undefined) {
      styles.push({ width: col.width })
    } else {
      styles.push({})
    }
  }
  if (hasDesktopRowActions.value) {
    styles.push({ width: 'var(--data-table-actions-width)' })
  }
  return styles
})

const mainTableStyle = computed<Record<string, string>>(() => {
  if (props.embedded || adaptiveTableWidth.value === null) return {}
  if (Object.keys(adaptiveColumnWidths.value).length === 0) return {}
  const widthPx = `${adaptiveTableWidth.value}px`
  return { width: widthPx, minWidth: widthPx }
})

const summaryColStyles = computed<{ width?: string }[]>(() => {
  const expectedCount =
    processedColumns.value.length
    + (props.selectable ? 1 : 0)
    + (hasDesktopRowActions.value ? 1 : 0)

  if (summaryColumnWidths.value.length === expectedCount) {
    return summaryColumnWidths.value.map((width) => ({ width: `${width}px` }))
  }

  return mainColStyles.value
})

const summaryDockStyle = computed<Record<string, string>>(() => ({
  '--data-table-scrollbar-width': `${summaryScrollbarWidth.value}px`,
}))

const summaryTableStyle = computed<Record<string, string>>(() => {
  if (summaryTableWidth.value === null) return {}
  const widthPx = `${summaryTableWidth.value}px`
  return {
    width: widthPx,
    minWidth: widthPx,
    maxWidth: widthPx,
  }
})

const summaryLayoutSignature = computed(() =>
  processedColumns.value
    .map((col) => `${col.key}:${col.width ?? ''}:${col.fixed ?? ''}:${col.multiline === true ? 'm' : ''}:${col.inlineEditable === true ? 'e' : ''}`)
    .join('|')
)
function handlePageChange(p: number): void {
  emit('update:page', p)
}

function handlePageSizeChange(value: string): void {
  emit('update:page-size', parseInt(value, 10))
  emit('update:page', 1)  // 重置到第一页
}

const rowMenuOpen = ref(false)
const rowMenuRow = ref<T | null>(null)
const rowMenuActions = ref<TableRowActionSet | null>(null)
const tableCardRef = ref<HTMLElement | null>(null)
const ignoreRowClick = ref(false)
let ignoreRowClickTimer: ReturnType<typeof setTimeout> | null = null

function lockRowClick(): void {
  ignoreRowClick.value = true
  if (ignoreRowClickTimer !== null) {
    clearTimeout(ignoreRowClickTimer)
    ignoreRowClickTimer = null
  }
}

function unlockRowClickSoon(): void {
  if (ignoreRowClickTimer !== null) {
    clearTimeout(ignoreRowClickTimer)
  }
  ignoreRowClickTimer = setTimeout(() => {
    ignoreRowClick.value = false
    ignoreRowClickTimer = null
  }, 300)
}

function toActionRow(row: T | null): Record<string, unknown> {
  return (row ?? {}) as Record<string, unknown>
}

const rowMenuActionRow = computed<Record<string, unknown>>(() => toActionRow(rowMenuRow.value))
const rowMenuFocusTarget = ref<HTMLElement | null>(null)

function isNativeContextMenuTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false
  return target.closest('a, button, input, textarea, select, [contenteditable="true"]') !== null
}

function resolveRowActions(row: T, index: number): TableRowActionSet | null {
  return props.getRowActions?.(row, index) ?? null
}

function handleRowMenuOpenChange(open: boolean): void {
  rowMenuOpen.value = open
  if (open) {
    lockRowClick()
    return
  }
  unlockRowClickSoon()
  const focusTarget = rowMenuFocusTarget.value
  rowMenuFocusTarget.value = null
  if (focusTarget !== null && focusTarget.isConnected) {
    void nextTick(() => focusTarget.focus({ preventScroll: true }))
  }
}

function getRowMenuTrigger(): HTMLElement | null {
  const trigger = tableCardRef.value?.querySelector('.data-table-row-menu-trigger')
  return trigger instanceof HTMLElement ? trigger : null
}

async function openRowMenu(
  event: MouseEvent,
  row: T,
  index: number,
  focusTarget: HTMLElement | null = null,
): Promise<void> {
  const actions = resolveRowActions(row, index)
  if (!hasVisibleTableRowActions(actions)) return
  event.preventDefault()
  event.stopPropagation()
  rowMenuRow.value = row
  rowMenuActions.value = actions
  rowMenuFocusTarget.value = focusTarget
  lockRowClick()
  await nextTick()
  const trigger = getRowMenuTrigger()
  if (trigger === null) {
    unlockRowClickSoon()
    return
  }
  trigger.style.left = `${event.clientX}px`
  trigger.style.top = `${event.clientY}px`
  trigger.dispatchEvent(new MouseEvent('contextmenu', {
    bubbles: true,
    cancelable: true,
    button: 2,
    clientX: event.clientX,
    clientY: event.clientY
  }))
  await nextTick()
  if (!rowMenuOpen.value) {
    unlockRowClickSoon()
  }
}

function handleRowContextMenu(event: MouseEvent, row: T, index: number): void {
  if (props.embedded) return
  if (isNativeContextMenuTarget(event.target)) return
  void openRowMenu(event, row, index)
}

function handleRowClick(row: T, index: number, event?: MouseEvent): void {
  if (event?.target instanceof HTMLElement && event.target.closest('[data-inline-edit-cell]') !== null) {
    return
  }
  if (!props.rowInteractive) return
  if (ignoreRowClick.value || rowMenuOpen.value) return
  emit('row-click', row, index)
}

function isNestedInteractiveElement(target: EventTarget | null, currentTarget: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement) || !(currentTarget instanceof HTMLElement)) return false
  if (target === currentTarget) return false
  return target.closest('button, a, input, select, textarea, [role="button"], [role="link"]') !== null
}

function handleCardClick(event: MouseEvent, row: T, index: number): void {
  if (isNestedInteractiveElement(event.target, event.currentTarget)) return
  handleRowClick(row, index)
}

function handleRowKeydown(event: KeyboardEvent, row: T, index: number): void {
  const isContextMenuKey = event.key === 'ContextMenu' || (event.key === 'F10' && event.shiftKey)
  if (!isContextMenuKey) return

  const target = event.target instanceof HTMLElement
    ? event.target.closest('.data-table-row-detail-trigger, .data-table-mobile-detail-trigger')
    : null
  if (!(target instanceof HTMLElement)) return

  const actions = resolveRowActions(row, index)
  if (!hasVisibleTableRowActions(actions)) return

  event.preventDefault()
  const rect = target.getBoundingClientRect()
  const synthetic = new MouseEvent('contextmenu', {
    bubbles: true,
    cancelable: true,
    clientX: rect.right - 8,
    clientY: rect.top + rect.height / 2,
  })
  void openRowMenu(synthetic, row, index, target)
}

function handleCardKeydown(event: KeyboardEvent, row: T, index: number): void {
  handleRowKeydown(event, row, index)
}

function handleFilterUpdate(filters: ListFilterCondition[]): void {
  emit('update:filters', filters)
}

function handleFilterApply(filters: ListFilterCondition[]): void {
  emit('filter-apply', filters)
}

function areFilterValuesEqual(
  left: ListFilterCondition['value'],
  right: ListFilterCondition['value'],
): boolean {
  return JSON.stringify(left) === JSON.stringify(right)
}

function handleRemoveFilter(id: string): void {
  const summary = filterSummaryItems.value.find((item) => item.id === id)
  if (!summary) return

  const isEmptyOperator = summary.operator === 'is_empty' || summary.operator === 'is_not_empty'
  const index = normalizedFilters.value.findIndex((filter) => (
    filter.field === summary.field
    && filter.op === summary.operator
    && (isEmptyOperator || areFilterValuesEqual(filter.value, summary.value))
  ))
  if (index < 0) return

  const nextFilters = normalizedFilters.value.filter((_, filterIndex) => filterIndex !== index)
  emit('update:filters', nextFilters)
  emit('filter-apply', nextFilters)
  emit('remove-filter', id)
}

function handleClearFilters(): void {
  const clearSorts = props.summaryClearScope !== 'filters'
  const clearColumns = props.summaryClearScope === 'all'
  emit('update:filters', [])
  if (clearSorts) emit('update:sorts', [])
  if (clearSorts) emit('sort-reset')
  emit('filter-reset')
  emit('clear-filters')
  if (!clearColumns || hiddenColumnCount.value === 0) return
  if (props.columnPreferenceMode === 'custom') {
    emit('column-config-reset')
    return
  }
  void handleColumnConfigReset('personal')
}

function handleSearchUpdate(value: string): void {
  emit('update:search', value)
}

function handleSearchApply(value: string): void {
  emit('search-apply', value)
}

function handleSearchClear(): void {
  emit('search-clear')
}

function handleSortUpdate(sorts: ListSortCondition[]): void {
  emit('update:sorts', sorts)
}

function handleSortApply(sorts: ListSortCondition[]): void {
  emit('sort-apply', sorts)
}

function handleSortReset(): void {
  emit('sort-reset')
}

function handleColumnConfigChange(columns: ColumnConfigOption[]): void {
  draftColumnPreferenceConfig.value = buildColumnPreferenceConfig(columns)
}

async function loadColumnPreference(): Promise<void> {
  const loadSeq = ++columnPreferenceLoadSeq.value
  localDefaultSummaries.value = null
  if (props.columnPreferenceMode === 'custom') {
    columnConfigLoading.value = false
    activeColumnConfigScope.value = 'personal'
    return
  }

  if (!isColumnConfigAvailable.value) {
    defaultColumnPreferenceConfig.value = null
    draftColumnPreferenceConfig.value = null
    activeColumnConfigScope.value = 'personal'
    return
  }

  columnConfigLoading.value = true
  try {
    const response = await viewPreferenceApi.get(props.viewKey, { skipErrorNotification: true })
    if (loadSeq !== columnPreferenceLoadSeq.value) return
    defaultColumnPreferenceConfig.value = response.effective_config
    draftColumnPreferenceConfig.value = null
    activeColumnConfigScope.value = response.effective_scope ?? 'personal'
  } catch {
    if (loadSeq !== columnPreferenceLoadSeq.value) return
    toast.error('字段配置加载失败')
  } finally {
    if (loadSeq === columnPreferenceLoadSeq.value) {
      columnConfigLoading.value = false
    }
  }
}

async function handleColumnConfigSave(scope: ViewPreferenceScope): Promise<void> {
  if (!isColumnConfigAvailable.value) return

  const baseConfig = draftColumnPreferenceConfig.value ?? buildColumnPreferenceConfig(columnConfigOptions.value)
  const summaries = effectiveSummaryPreferences.value
  const shouldIncludeSummaries =
    Object.keys(summaries).length > 0 || baseConfig.summaries !== undefined
  const config: ViewPreferenceConfig = {
    ...baseConfig,
    ...(shouldIncludeSummaries ? { summaries: { ...summaries } } : {}),
  }
  if (props.columnPreferenceMode === 'custom') {
    emit('column-config-save', config)
    draftColumnPreferenceConfig.value = null
    return
  }

  columnConfigSaving.value = true
  try {
    const response = await viewPreferenceApi.save(props.viewKey, {
      scope,
      config,
      name: scope === 'team' ? '团队默认字段配置' : '我的字段配置',
      is_default: true
    })
    defaultColumnPreferenceConfig.value = response.effective_config
    draftColumnPreferenceConfig.value = null
    activeColumnConfigScope.value = response.effective_scope ?? scope
    toast.success(scope === 'team' ? '团队字段配置已同步' : '字段配置已保存')
  } catch {
    toast.error(scope === 'team' ? '团队字段配置保存失败' : '字段配置保存失败')
  } finally {
    columnConfigSaving.value = false
  }
}

async function handleColumnConfigReset(scope: ViewPreferenceScope): Promise<void> {
  if (!isColumnConfigAvailable.value) return

  if (props.columnPreferenceMode === 'custom') {
    draftColumnPreferenceConfig.value = null
    emit('column-config-reset')
    return
  }

  columnConfigSaving.value = true
  try {
    const response = await viewPreferenceApi.reset(props.viewKey, scope)
    defaultColumnPreferenceConfig.value = response.effective_config
    localDefaultSummaries.value = null
    draftColumnPreferenceConfig.value = null
    activeColumnConfigScope.value = response.effective_scope ?? 'personal'
    toast.success(scope === 'team' ? '团队字段配置已恢复默认' : '字段配置已恢复默认')
  } catch {
    toast.error(scope === 'team' ? '团队字段配置恢复失败' : '字段配置恢复失败')
  } finally {
    columnConfigSaving.value = false
  }
}

async function handleSelectSummaryMetric(columnKey: string, metric: SummaryMetric): Promise<void> {
  const nextSummaries: Record<string, SummaryMetric> = {
    ...effectiveSummaryPreferences.value,
    [columnKey]: metric,
  }
  emit('update:summaryPreferences', nextSummaries)
  emit('summary-change', nextSummaries)

  if (props.columnPreferenceMode === 'default' && isColumnConfigAvailable.value) {
    const previousLocalSummaries = localDefaultSummaries.value
    localDefaultSummaries.value = nextSummaries
    const saveSeq = ++summaryPreferenceSaveSeq.value
    const baseConfig = effectiveColumnPreferenceConfig.value ?? buildColumnPreferenceConfig(columnConfigOptions.value)
    const config: ViewPreferenceConfig = {
      ...baseConfig,
      summaries: nextSummaries,
    }
    try {
      const response = await viewPreferenceApi.save(props.viewKey, {
        scope: 'personal',
        config,
        name: '我的字段配置',
        is_default: true,
      })
      if (saveSeq === summaryPreferenceSaveSeq.value) {
        defaultColumnPreferenceConfig.value = response.effective_config
      }
    } catch {
      if (saveSeq === summaryPreferenceSaveSeq.value) {
        localDefaultSummaries.value = previousLocalSummaries
        const revertedSummaries: Record<string, SummaryMetric> = {
          ...(defaultColumnPreferenceConfig.value?.summaries ?? {}),
          ...(previousLocalSummaries ?? {}),
        }
        emit('update:summaryPreferences', revertedSummaries)
        emit('summary-change', revertedSummaries)
      }
      toast.error('汇总设置保存失败')
    }
  }
}

function isRowSelectable(row: T, index: number): boolean {
  return props.selectable && props.getRowSelectable(row, index)
}

function isRowSelected(row: T, index: number): boolean {
  return selectedRowKeySet.value.has(getRowKey(row, index))
}

function toggleRowSelection(row: T, index: number, checked: boolean): void {
  if (!isRowSelectable(row, index)) return
  const key = getRowKey(row, index)
  const next = new Set(props.selectedRowKeys)
  if (checked) {
    if (!next.has(key) && props.maxSelectedCount !== undefined && next.size >= props.maxSelectedCount) {
      emit('selection-limit-exceeded', props.maxSelectedCount)
      return
    }
    next.add(key)
  } else {
    next.delete(key)
  }
  emit('update:selectedRowKeys', Array.from(next))
}

function toggleAllRows(checked: boolean): void {
  const next = new Set(props.selectedRowKeys)
  if (!checked) {
    for (const { key } of selectableRows.value) {
      next.delete(key)
    }
    emit('update:selectedRowKeys', Array.from(next))
    return
  }
  let hitLimit = false
  for (const { key } of selectableRows.value) {
    if (next.has(key)) continue
    if (props.maxSelectedCount !== undefined && next.size >= props.maxSelectedCount) {
      hitLimit = true
      break
    }
    next.add(key)
  }
  emit('update:selectedRowKeys', Array.from(next))
  if (hitLimit && props.maxSelectedCount !== undefined) {
    emit('selection-limit-exceeded', props.maxSelectedCount)
  }
}

function getRowDisabledReason(row: T, index: number): string {
  const reason = props.getRowSelectDisabledReason(row, index)
  return typeof reason === 'string' && reason.trim() !== '' ? reason.trim() : ''
}

function getRowKey(row: T, index: number): string | number {
  const key = props.rowKey as string
  const value: unknown = row[key]
  return typeof value === 'string' || typeof value === 'number' ? value : index
}

function getAlignClass(align?: string): string {
  switch (align) {
    case 'center':
      return 'text-center'
    case 'right':
      return 'text-right'
    default:
      return 'text-left'
  }
}

function getFallbackValue(row: T, key?: string): unknown {
  if (key === undefined || key === '') return '-'
  return row[key] ?? '-'
}

function lockScrollSync(source: 'content' | 'summary'): void {
  scrollSyncLock = source
  if (typeof requestAnimationFrame === 'undefined') {
    scrollSyncLock = null
    return
  }
  if (scrollSyncUnlockRaf !== null) {
    cancelAnimationFrame(scrollSyncUnlockRaf)
  }
  scrollSyncUnlockRaf = requestAnimationFrame(() => {
    scrollSyncUnlockRaf = requestAnimationFrame(() => {
      scrollSyncLock = null
      scrollSyncUnlockRaf = null
    })
  })
}

function closeOverflowTooltip(): void {
  if (overflowTooltipTimer !== null) {
    clearTimeout(overflowTooltipTimer)
    overflowTooltipTimer = null
  }
  overflowTooltipTarget = null
  overflowTooltipOpen.value = false
}

function openOverflowTooltipFor(targetEl: HTMLElement, text: string, immediate: boolean): void {
  if (overflowTooltipTarget === targetEl && overflowTooltipOpen.value && overflowTooltipText.value === text) {
    return
  }
  if (overflowTooltipTimer !== null) {
    clearTimeout(overflowTooltipTimer)
    overflowTooltipTimer = null
  }
  overflowTooltipTarget = targetEl
  const show = (): void => {
    if (overflowTooltipTarget !== targetEl || !targetEl.isConnected) return
    const rect = targetEl.getBoundingClientRect()
    if (rect.width <= 0 || rect.height <= 0) return
    overflowTooltipRect.value = { left: rect.left, top: rect.top, width: rect.width, height: rect.height }
    overflowTooltipText.value = text
    overflowTooltipOpen.value = true
  }
  if (immediate) {
    show()
  } else {
    overflowTooltipTimer = setTimeout(() => {
      overflowTooltipTimer = null
      show()
    }, 180)
  }
}

function handleBodyMouseOver(event: MouseEvent): void {
  if (props.embedded) return
  const candidate = findOverflowTooltipCandidate(event.target, tableBodyRef.value)
  if (candidate === null) {
    closeOverflowTooltip()
    return
  }
  openOverflowTooltipFor(candidate.element, candidate.text, false)
}

function handleBodyMouseOut(event: MouseEvent): void {
  if (overflowTooltipTarget === null) return
  const related = event.relatedTarget
  if (related instanceof Node && overflowTooltipTarget.contains(related)) return
  closeOverflowTooltip()
}

function handleBodyFocusIn(event: FocusEvent): void {
  if (props.embedded) return
  const candidate = findOverflowTooltipCandidate(event.target, tableBodyRef.value)
  if (candidate === null) {
    closeOverflowTooltip()
    return
  }
  openOverflowTooltipFor(candidate.element, candidate.text, true)
}

function handleBodyFocusOut(event: FocusEvent): void {
  if (overflowTooltipTarget === null) return
  const related = event.relatedTarget
  if (related instanceof Node && overflowTooltipTarget.contains(related)) return
  closeOverflowTooltip()
}
function handleOverflowTooltipOpenChange(nextOpen: boolean): void {
  if (!nextOpen) {
    closeOverflowTooltip()
  }
}


function applyHorizontalScrollLeft(nextScrollLeft: number): void {
  const contentEl = tableContentRef.value
  if (contentEl === null) return
  const max = Math.max(0, contentEl.scrollWidth - contentEl.clientWidth)
  const clamped = Math.min(max, Math.max(0, nextScrollLeft))
  contentEl.scrollLeft = clamped
  scrollLeft.value = clamped
  maxScrollLeft.value = max
  const summaryEl = summaryScrollerRef.value
  if (summaryEl !== null && Math.abs(summaryEl.scrollLeft - clamped) > 0.5) {
    lockScrollSync('content')
    summaryEl.scrollLeft = clamped
    lastSyncedSummaryScrollLeft = summaryEl.scrollLeft
  }
}

function handleHScrollThumbPointerDown(event: PointerEvent): void {
  const trackEl = hScrollTrackRef.value
  const contentEl = tableContentRef.value
  if (trackEl === null || contentEl === null || maxScrollLeft.value <= 0) return
  activeHScrollCleanup?.()
  const startX = event.clientX
  const startScrollLeft = contentEl.scrollLeft
  const trackWidth = trackEl.getBoundingClientRect().width
  const scrollableTrack = trackWidth * (1 - hScrollThumbPct.value / 100)
  if (scrollableTrack <= 0) return
  isDraggingHScroll.value = true
  closeOverflowTooltip()
  const onMove = (moveEvent: PointerEvent): void => {
    const deltaX = moveEvent.clientX - startX
    applyHorizontalScrollLeft(startScrollLeft + (deltaX / scrollableTrack) * maxScrollLeft.value)
  }
  const onUp = (): void => {
    isDraggingHScroll.value = false
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
    window.removeEventListener('pointercancel', onUp)
    activeHScrollCleanup = null
  }
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
  window.addEventListener('pointercancel', onUp)
  activeHScrollCleanup = onUp
}

function handleHScrollTrackPointerDown(event: PointerEvent): void {
  const trackEl = hScrollTrackRef.value
  if (trackEl === null || maxScrollLeft.value <= 0) return
  const rect = trackEl.getBoundingClientRect()
  if (rect.width <= 0) return
  const thumbWidth = rect.width * (hScrollThumbPct.value / 100)
  const scrollableTrack = rect.width - thumbWidth
  if (scrollableTrack <= 0) return
  const clickOffset = event.clientX - rect.left - thumbWidth / 2
  const ratio = Math.min(1, Math.max(0, clickOffset / scrollableTrack))
  applyHorizontalScrollLeft(ratio * maxScrollLeft.value)
}

function handleHScrollKeydown(event: KeyboardEvent): void {
  if (maxScrollLeft.value <= 0) return
  const step = Math.max(80, Math.round(contentClientWidth.value * 0.25))
  if (event.key === 'ArrowRight') {
    event.preventDefault()
    applyHorizontalScrollLeft(scrollLeft.value + step)
  } else if (event.key === 'ArrowLeft') {
    event.preventDefault()
    applyHorizontalScrollLeft(scrollLeft.value - step)
  } else if (event.key === 'Home') {
    event.preventDefault()
    applyHorizontalScrollLeft(0)
  } else if (event.key === 'End') {
    event.preventDefault()
    applyHorizontalScrollLeft(maxScrollLeft.value)
  }
}

function measureAndSolveColumnWidths(): void {
  if (props.embedded || isInitialLoading.value || hasBlockingError.value || listBodyHidden.value) return
  const contentEl = tableContentRef.value
  const tableEl = tableRef.value
  if (contentEl === null || tableEl === null || processedColumns.value.length === 0) return
  if (tableEl.querySelector('.inline-edit-cell.is-editing') !== null) return

  const contentStyle = window.getComputedStyle(contentEl)
  const hPad = (Number.parseFloat(contentStyle.paddingLeft) || 0) + (Number.parseFloat(contentStyle.paddingRight) || 0)
  const containerWidth = Math.max(0, Math.floor(contentEl.clientWidth - hPad))
  if (containerWidth <= 0) return

  const expectedCount =
    processedColumns.value.length
    + (props.selectable ? 1 : 0)
    + (hasDesktopRowActions.value ? 1 : 0)

  const measuredByKey: Record<string, MeasuredColumnMetrics> = {}
  let nextActionsWidth = desktopActionsColumnWidth.value
  let hasRealLayout = false

  tableEl.classList.add('is-measuring')
  try {
    const headerCells = tableEl.querySelectorAll<HTMLTableCellElement>('thead > tr > th')
    if (headerCells.length !== expectedCount) return

    const colOffset = props.selectable ? 1 : 0
    const bodyRows = Array.from(tableEl.querySelectorAll<HTMLTableRowElement>('tbody > tr.data-table-row'))
    const summaryCells = summaryScrollerRef.value?.querySelectorAll<HTMLTableCellElement>('tfoot > tr > td') ?? null

    for (let colIdx = 0; colIdx < processedColumns.value.length; colIdx++) {
      const col = processedColumns.value[colIdx]
      const th = headerCells[colOffset + colIdx]
      if (col === undefined || th === undefined) continue

      const labelEl = th.querySelector<HTMLElement>('.data-table-header-label')
      const labelWidth = labelEl?.getBoundingClientRect().width ?? 0
      const thRectWidth = th.getBoundingClientRect().width
      if (labelWidth > 0) hasRealLayout = true

      const thStyle = window.getComputedStyle(th)
      const thPad =
        (Number.parseFloat(thStyle.paddingLeft) || 0)
        + (Number.parseFloat(thStyle.paddingRight) || 0)
        + (Number.parseFloat(thStyle.borderLeftWidth) || 0)
        + (Number.parseFloat(thStyle.borderRightWidth) || 0)
      const headerWidth = labelWidth > 0 ? Math.ceil(labelWidth + thPad + 4) : Math.ceil(thRectWidth)

      let hasInlineEdit = col.inlineEditable === true
      if (!hasInlineEdit) {
        for (const rowEl of bodyRows) {
          const td = rowEl.children[colOffset + colIdx]
          if (td instanceof HTMLElement && td.querySelector('[data-inline-edit-cell="true"]') !== null) {
            hasInlineEdit = true
            break
          }
        }
      }

      let summaryWidth = 0
      if (summaryCells !== null && summaryCells.length === expectedCount) {
        const sumCell = summaryCells[colOffset + colIdx]
        const sumInner = sumCell?.querySelector<HTMLElement>('.summary-metric-trigger, .summary-first-cell')
        if (sumInner !== null && sumInner !== undefined && sumInner.scrollWidth > 0) {
          summaryWidth = Math.ceil(sumInner.scrollWidth + 24)
        }
      }

      const contentWidth = bodyRows.length > 0 ? Math.ceil(thRectWidth) : 0
      measuredByKey[col.key] = {
        key: col.key,
        headerWidth,
        contentWidth,
        summaryWidth,
        hasInlineEdit,
      }
    }

    if (hasDesktopRowActions.value) {
      const actionsTh = headerCells[headerCells.length - 1]
      const actionsHeaderWidth = actionsTh
        ? Math.ceil((actionsTh.querySelector<HTMLElement>('.data-table-header-label')?.getBoundingClientRect().width ?? 0) + 32)
        : 88
      let actionsBodyWidth = 0
      for (const rowEl of bodyRows) {
        const actionsTd = rowEl.querySelector<HTMLElement>('td.data-table-actions-cell')
        const inner = actionsTd?.querySelector<HTMLElement>('.desktop-table-row-actions') ?? null
        if (actionsTd !== null && inner !== null) {
          const tdStyle = window.getComputedStyle(actionsTd)
          const pad = (Number.parseFloat(tdStyle.paddingLeft) || 0) + (Number.parseFloat(tdStyle.paddingRight) || 0)
          actionsBodyWidth = Math.max(actionsBodyWidth, Math.ceil(inner.scrollWidth + pad + 2))
        }
      }
      if (actionsBodyWidth > 0) {
        nextActionsWidth = Math.min(280, Math.max(88, actionsHeaderWidth, actionsBodyWidth))
      }
    }
  } finally {
    tableEl.classList.remove('is-measuring')
  }

  if (!hasRealLayout) return

  const solved = resolveAdaptiveColumnWidths({
    columns: processedColumns.value,
    measuredByKey,
    containerWidth,
    selectionWidth: props.selectable ? 40 : 0,
    actionsWidth: hasDesktopRowActions.value ? nextActionsWidth : 0,
    density: props.density,
  })

  lastMeasuredContainerWidth = containerWidth
  if (measuredActionsWidth.value !== nextActionsWidth) {
    measuredActionsWidth.value = nextActionsWidth
  }

  const prev = adaptiveColumnWidths.value
  const keys = Object.keys(solved.widthsByKey)
  const changed =
    Object.keys(prev).length !== keys.length
    || keys.some((key) => Math.abs((prev[key] ?? 0) - (solved.widthsByKey[key] ?? 0)) > 0.5)
  if (changed) {
    adaptiveColumnWidths.value = solved.widthsByKey
  }
  if (adaptiveTableWidth.value !== solved.totalTableWidth) {
    adaptiveTableWidth.value = solved.totalTableWidth
  }

  void nextTick(() => {
    syncSummaryLayout()
  })
}

function scheduleAdaptiveColumnMeasurement(): void {
  if (props.embedded) return
  if (typeof requestAnimationFrame === 'undefined') {
    measureAndSolveColumnWidths()
    return
  }
  if (adaptiveMeasureRaf !== null) {
    cancelAnimationFrame(adaptiveMeasureRaf)
  }
  adaptiveMeasureRaf = requestAnimationFrame(() => {
    adaptiveMeasureRaf = null
    measureAndSolveColumnWidths()
  })
}

function syncSummaryLayout(): void {
  const contentEl = tableContentRef.value
  const tableEl = tableRef.value
  if (contentEl === null || tableEl === null) return

  const nextClientWidth = contentEl.clientWidth
  const nextScrollWidth = contentEl.scrollWidth
  const nextMaxScrollLeft = Math.max(0, nextScrollWidth - nextClientWidth)
  if (contentClientWidth.value !== nextClientWidth) {
    contentClientWidth.value = nextClientWidth
  }
  if (contentScrollWidth.value !== nextScrollWidth) {
    contentScrollWidth.value = nextScrollWidth
  }
  if (maxScrollLeft.value !== nextMaxScrollLeft) {
    maxScrollLeft.value = nextMaxScrollLeft
  }
  if (scrollLeft.value !== contentEl.scrollLeft) {
    scrollLeft.value = contentEl.scrollLeft
  }

  if (!isSummaryRowVisible.value || hasCustomSummaryDock.value) return

  const summaryEl = summaryScrollerRef.value
  const contentGutter = Math.max(0, contentEl.offsetWidth - contentEl.clientWidth)
  const summaryGutter = summaryEl === null ? 0 : Math.max(0, summaryEl.offsetWidth - summaryEl.clientWidth)
  const nextScrollbarWidth = Math.max(0, contentGutter - summaryGutter)
  if (summaryScrollbarWidth.value !== nextScrollbarWidth) {
    summaryScrollbarWidth.value = nextScrollbarWidth
  }

  const headerCells = tableEl.querySelectorAll<HTMLTableCellElement>('thead > tr > th')
  const expectedCount =
    processedColumns.value.length
    + (props.selectable ? 1 : 0)
    + (hasDesktopRowActions.value ? 1 : 0)

  const tableWidth = Math.round(tableEl.getBoundingClientRect().width * 100) / 100
  if (tableWidth > 0 && headerCells.length === expectedCount) {
    const nextWidths: number[] = []
    let allPositive = true
    for (const cell of headerCells) {
      const width = Math.round(cell.getBoundingClientRect().width * 100) / 100
      if (width <= 0) {
        allPositive = false
        break
      }
      nextWidths.push(width)
    }

    if (allPositive) {
      const prevWidths = summaryColumnWidths.value
      const widthsChanged =
        prevWidths.length !== nextWidths.length
        || nextWidths.some((width, idx) => Math.abs((prevWidths[idx] ?? 0) - width) > 0.05)
      if (widthsChanged) {
        summaryColumnWidths.value = nextWidths
      }
      if (summaryTableWidth.value === null || Math.abs(summaryTableWidth.value - tableWidth) > 0.05) {
        summaryTableWidth.value = tableWidth
      }
    }
  }

  if (summaryEl !== null && Math.abs(summaryEl.scrollLeft - contentEl.scrollLeft) > 0.5) {
    lockScrollSync('content')
    summaryEl.scrollLeft = contentEl.scrollLeft
    lastSyncedSummaryScrollLeft = summaryEl.scrollLeft
  }
}

function scheduleSummaryLayoutSync(): void {
  if (typeof requestAnimationFrame === 'undefined') {
    syncSummaryLayout()
    return
  }
  if (summaryLayoutRaf !== null) {
    cancelAnimationFrame(summaryLayoutRaf)
  }
  summaryLayoutRaf = requestAnimationFrame(() => {
    summaryLayoutRaf = null
    syncSummaryLayout()
  })
}

// 监听滚动位置并双向同步底部固定汇总条横向滚动
function handleScroll(event: Event): void {
  const target = event.target as HTMLElement
  closeOverflowTooltip()
  scrollTop.value = target.scrollTop
  contentClientWidth.value = target.clientWidth
  contentScrollWidth.value = target.scrollWidth
  maxScrollLeft.value = Math.max(0, target.scrollWidth - target.clientWidth)

  if (scrollSyncLock === 'summary' && Math.abs(target.scrollLeft - lastSyncedContentScrollLeft) <= 1) {
    scrollLeft.value = target.scrollLeft
    return
  }

  scrollLeft.value = target.scrollLeft
  const summaryEl = summaryScrollerRef.value
  if (summaryEl !== null && Math.abs(summaryEl.scrollLeft - target.scrollLeft) > 0.5) {
    lockScrollSync('content')
    summaryEl.scrollLeft = target.scrollLeft
    lastSyncedSummaryScrollLeft = summaryEl.scrollLeft
  }
}

function handleSummaryScroll(event: Event): void {
  const target = event.target as HTMLElement
  if (scrollSyncLock === 'content' && Math.abs(target.scrollLeft - lastSyncedSummaryScrollLeft) <= 1) {
    return
  }

  const contentEl = tableContentRef.value
  scrollLeft.value = target.scrollLeft
  if (contentEl !== null) {
    contentClientWidth.value = contentEl.clientWidth
    contentScrollWidth.value = contentEl.scrollWidth
    maxScrollLeft.value = Math.max(0, contentEl.scrollWidth - contentEl.clientWidth)
    if (Math.abs(contentEl.scrollLeft - target.scrollLeft) > 0.5) {
      lockScrollSync('summary')
      contentEl.scrollLeft = target.scrollLeft
      lastSyncedContentScrollLeft = contentEl.scrollLeft
    }
  }
}

watch(
  [tableContentRef, tableRef, summaryScrollerRef],
  ([contentEl, tableEl, summaryEl], _prev, onCleanup) => {
    if (contentEl === null || tableEl === null) return
    measureAndSolveColumnWidths()
    syncSummaryLayout()
    let fontsCancelled = false
    if (typeof document !== 'undefined' && document.fonts?.ready !== undefined) {
      void document.fonts.ready.then(() => {
        if (!fontsCancelled) scheduleAdaptiveColumnMeasurement()
      })
    }
    if (typeof ResizeObserver === 'undefined') {
      onCleanup(() => {
        fontsCancelled = true
      })
      return
    }
    const observer = new ResizeObserver((entries) => {
      const contentResized = entries.some((entry) => entry.target === contentEl)
      if (contentResized) {
        const cs = window.getComputedStyle(contentEl)
        const pad = (Number.parseFloat(cs.paddingLeft) || 0) + (Number.parseFloat(cs.paddingRight) || 0)
        const nextContainerWidth = Math.max(0, Math.floor(contentEl.clientWidth - pad))
        if (Math.abs(nextContainerWidth - lastMeasuredContainerWidth) >= 2) {
          scheduleAdaptiveColumnMeasurement()
        }
      }
      syncSummaryLayout()
    })
    observer.observe(contentEl)
    observer.observe(tableEl)
    if (summaryEl !== null) observer.observe(summaryEl)
    onCleanup(() => {
      fontsCancelled = true
      observer.disconnect()
    })
  },
  { immediate: true, flush: 'post' }
)

watch(
  () => [
    isSummaryRowVisible.value,
    summaryLayoutSignature.value,
    props.selectable,
    hasDesktopRowActions.value,
    props.density,
    props.data.length,
    props.summaryData,
    effectiveSummaryPreferences.value,
  ] as const,
  () => {
    scheduleAdaptiveColumnMeasurement()
    syncSummaryLayout()
    scheduleSummaryLayoutSync()
  },
  { flush: 'post' }
)

// 监听数据变化，关闭旧溢出提示、重算当页列宽并同步汇总列宽
watch(() => props.data, () => {
  closeOverflowTooltip()
  scrollLeft.value = tableContentRef.value?.scrollLeft ?? 0
  scrollTop.value = tableContentRef.value?.scrollTop ?? 0
  void nextTick(() => {
    measureAndSolveColumnWidths()
    syncSummaryLayout()
  })
})

watch(
  () => [props.viewKey, props.columnConfigEnabled, props.columnPreferenceMode] as const,
  () => {
    void loadColumnPreference()
  },
  { immediate: true }
)

watch(
  () => props.columnPreferenceConfig,
  () => {
    if (props.columnPreferenceMode === 'custom') {
      draftColumnPreferenceConfig.value = null
    }
  }
)

watch(
  effectiveColumnPreferenceConfig,
  (config) => {
    emit('column-config-current-change', config ?? { version: 1, columns: [] })
  },
  { immediate: true }
)

onBeforeUnmount(() => {
  closeOverflowTooltip()
  activeHScrollCleanup?.()
  if (ignoreRowClickTimer !== null) {
    clearTimeout(ignoreRowClickTimer)
  }
  if (summaryLayoutRaf !== null) {
    cancelAnimationFrame(summaryLayoutRaf)
    summaryLayoutRaf = null
  }
  if (adaptiveMeasureRaf !== null) {
    cancelAnimationFrame(adaptiveMeasureRaf)
    adaptiveMeasureRaf = null
  }
  if (scrollSyncUnlockRaf !== null) {
    cancelAnimationFrame(scrollSyncUnlockRaf)
    scrollSyncUnlockRaf = null
  }
})
</script>

<template>
  <div class="data-table-wrapper">
    <!-- 表格卡片 -->
    <div
      ref="tableCardRef"
      :aria-busy="isRefreshing || isInitialLoading ? 'true' : undefined"
      class="data-table-card"
      :class="[{ 'has-mobile-cards': resolvedMobileMode === 'card' }, tableCardClass]"
      :style="tableCardStyle"
    >
      <ContextMenu @update:open="handleRowMenuOpenChange">
        <ContextMenuTrigger as-child>
          <span
            class="data-table-row-menu-trigger"
            aria-hidden="true"
          />
        </ContextMenuTrigger>
        <ContextMenuContent
          v-if="rowMenuActions !== null && rowMenuRow !== null"
          class="data-table-row-menu"
        >
          <TableRowContextMenuContent
            :row="rowMenuActionRow"
            :actions="rowMenuActions"
          />
        </ContextMenuContent>
      </ContextMenu>
      <Tooltip v-if="!embedded" :open="overflowTooltipOpen" :disable-closing-trigger="true" @update:open="handleOverflowTooltipOpenChange">
        <TooltipTrigger as-child>
          <span
            class="pointer-events-none fixed z-[-1]"
            :style="overflowTooltipAnchorStyle"
            aria-hidden="true"
          />
        </TooltipTrigger>
        <TooltipContent
          v-if="overflowTooltipOpen && overflowTooltipText"
          side="top"
          align="start"
          :side-offset="6"
          class="pointer-events-none max-w-sm whitespace-normal break-words leading-relaxed"
          data-testid="data-table-overflow-tooltip"
        >
          {{ overflowTooltipText }}
        </TooltipContent>
      </Tooltip>
      <div
        v-if="hasTableTools || $slots['tableTools'] || $slots['tableToolsBefore'] || $slots['tableToolsIcons'] || $slots['toolbarLeft']"
        class="data-table-tools"
        :class="{ 'data-table-tools--desktop-only': !props.searchEnabled }"
      >
        <div v-if="$slots['toolbarLeft']" class="data-table-tools-left">
          <slot name="toolbarLeft" />
        </div>
        <div class="data-table-tools-actions">
          <slot name="tableToolsBefore" />
          <DataTableSearch
            v-if="props.searchEnabled"
            :model-value="props.search"
            :placeholder="props.searchPlaceholder || '搜索'"
            :disabled="viewApplying ?? false"
            :loading="props.searchLoading"
            @update:model-value="handleSearchUpdate"
            @search="handleSearchApply"
            @clear="handleSearchClear"
          />
          <div class="data-table-desktop-only-tools">
            <ListFilterPopover
              v-if="normalizedFilterFields.length > 0"
              ref="filterPopoverRef"
              :model-value="normalizedFilters"
              :fields="normalizedFilterFields"
              :field-groups="props.fieldGroups"
              :save-view-enabled="filterViewSaveAvailable || props.canSaveCurrentView"
              @update:model-value="handleFilterUpdate"
              @apply="handleFilterApply"
              @save-view="emit('save-filter-view', $event)"
            />
          <ListAdvancedTools
            v-if="hasAdvancedTools"
            :sorts="normalizedSorts"
            :sort-fields="toolbarSortFields"
            :columns="columnConfigOptions"
            :field-groups="props.fieldGroups"
            :column-config-enabled="isColumnConfigAvailable"
            :column-config-active="columnConfigActive"
            :column-config-active-count="columnConfigActiveCount"
            :column-config-scope="activeColumnConfigScope"
            :column-preference-mode="columnPreferenceMode ?? 'default'"
            :column-config-loading="columnConfigLoading"
            :column-config-saving="columnConfigSaving"
            :view-config-trigger-label="props.viewConfigTriggerLabel"
            :view-config-panel-title="props.viewConfigPanelTitle"
            :export-fields="exportDialogFields"
            :export-enabled="exportAvailable"
            :export-title="props.exportTitle"
            :export-total="total"
            :export-handler="props.exportHandler"
            @update:sorts="handleSortUpdate"
            @sort-apply="handleSortApply"
            @sort-reset="handleSortReset"
            @column-config-change="handleColumnConfigChange"
            @column-config-save="handleColumnConfigSave"
            @column-config-reset="handleColumnConfigReset(activeColumnConfigScope)"
          />
          <slot name="tableToolsIcons" />
          <span
            v-if="(hasTableTools || $slots['tableToolsIcons']) && $slots['tableTools']"
            class="data-table-tools-divider"
            aria-hidden="true"
          />
          <slot name="tableTools" />
          </div>
        </div>
      </div>

      <div v-if="!embedded && $slots['subToolbar']" class="mb-space-2 shrink-0">
        <slot name="subToolbar" />
      </div>

      <ListViewStateSummary
        v-if="!embedded"
        :filters="filterSummaryItems"
        :sorts="sortSummaryItems"
        :hidden-column-count="hiddenColumnCount"
        :show-sorts="summaryShowsSorts !== false"
        :show-hidden-columns="summaryShowsHiddenColumns !== false"
        :clear-scope="summaryClearScope ?? 'all'"
        :applying="viewApplying ?? false"
        :apply-error="viewApplyError ?? null"
        :save-view-enabled="filterViewSaveAvailable || props.canSaveCurrentView"
        :save-view-loading="filterViewSaving || props.viewSaveLoading"
        :active-view-scope="props.activeViewScope"
        :active-view-name="props.activeViewName"
        :can-manage-team-view="props.canManageTeamView"
        :team-view-dirty="props.teamViewDirty"
        :team-view-dirty-summary="props.teamViewDirtySummary"
        :update-team-view-loading="props.updateTeamViewLoading"
        @remove-filter="handleRemoveFilter"
        @edit-filter="handleOpenFilterPopover"
        @clear-filters="handleClearFilters"
        @save-view="emit('save-current-view')"
        @retry-view-apply="emit('retry-view-apply')"
        @update-team-view="emit('update-team-view')"
        @restore-team-view="emit('restore-team-view')"
        @save-personal-view="emit('save-personal-view')"
      />

      <div v-if="listBodyHidden" class="data-table-replacement">
        <slot name="replacement" />
      </div>

      <template v-else>
      <!-- 非列表展示优先于列表错误，避免列表失败盖住看板或图表 -->
      <div v-if="$slots['replacement']" class="data-table-content data-table-content--replacement">
        <slot name="replacement" />
      </div>
      <div
        v-else-if="isInitialLoading"
        class="data-table-loading"
      >
        <LoadingSkeleton
          type="table"
          :rows="10"
          :columns="skeletonColumnCount"
        />
      </div>
      <div
        v-else-if="hasBlockingError"
        class="data-table-state"
      >
        <ErrorState
          :variant="loadError?.variant ?? 'error'"
          :title="loadError?.title ?? '列表加载失败'"
          :description="loadError?.description ?? '请重新加载后重试'"
        >
          <template #action>
            <Button
              v-if="loadError?.retryable !== false"
              type="button"
              data-testid="data-table-retry"
              @click="emit('retry')"
            >
              重新加载
            </Button>
          </template>
        </ErrorState>
      </div>
      <div
        v-else
        class="data-table-scroll-stage relative flex min-h-0 flex-1 flex-col"
        :class="{
          'has-mobile-cards': resolvedMobileMode === 'card',
          'has-summary-row': isSummaryRowVisible,
          'has-batch-bar': isBatchBarVisible,
        }"
      >
        <div
          ref="tableContentRef"
          class="data-table-content"
          :class="[
            {
              'has-mobile-cards': resolvedMobileMode === 'card',
              'is-scrolled-y': isScrolledVertically,
              'has-summary-row': isSummaryRowVisible,
              'has-docked-hscroll': showDockedHScroll,
            },
            `data-table-content--${effectiveScrollMode}`
          ]"
          @scroll="handleScroll"
        >
        <RefreshProgressBar
          :active="isRefreshing"
          label="正在刷新列表…"
        />
        <div
          v-if="hasRefreshError"
          class="data-table-inline-error"
          role="alert"
        >
          <div class="data-table-inline-error-copy">
            <strong>{{ loadError?.title ?? '刷新失败' }}</strong>
            <span>{{ loadError?.description ?? '当前显示的是上一次成功加载的数据' }}</span>
          </div>
          <Button
            v-if="loadError?.retryable !== false"
            type="button"
            variant="outline"
            size="sm"
            data-testid="data-table-refresh-retry"
            @click="emit('retry')"
          >
            重试
          </Button>
        </div>
        <div v-if="resolvedMobileMode === 'card'" class="data-table-mobile-list">
          <slot v-if="props.summaryEnabled && !props.embedded && $slots['mobile-summary']" name="mobile-summary" />
          <MobileListSummaryBar
            v-else-if="props.summaryEnabled && !props.embedded"
            :summary-data="props.summaryData ?? null"
            :loading="props.summaryLoading ?? false"
            :error="props.summaryError ?? null"
            :metrics="props.mobileSummaryMetrics ?? []"
            :total="total"
            :unit="props.summaryUnit ?? '条'"
            @retry="emit('summary-retry')"
          />
          <div
            v-for="(row, index) in data"
            :key="getRowKey(row, index)"
            :data-row-key="String(getRowKey(row, index))"
            :data-testid="props.getRowTestId?.(row, index)"
            class="data-table-mobile-card"
            :class="{
              'is-interactive': rowInteractive,
              'border-brand bg-brand/5': highlightedRowKey !== null && highlightedRowKey !== undefined && getRowKey(row, index) === highlightedRowKey,
            }"
            @click="handleCardClick($event, row, index)"
            @keydown="handleCardKeydown($event, row, index)"
          >
            <button
              v-if="rowInteractive"
              type="button"
              class="data-table-mobile-detail-trigger"
              :aria-label="getDetailLabel(row, index)"
              @click.stop="handleRowClick(row, index)"
            >
              {{ getDetailLabel(row, index) }}
            </button>
            <div v-if="selectable && mobileSelectable" class="data-table-mobile-card-selection" @click.stop>
              <Checkbox
                :checked="isRowSelected(row, index)"
                :disabled="!isRowSelectable(row, index)"
                :aria-label="`选择第 ${index + 1} 行`"
                @update:checked="toggleRowSelection(row, index, $event)"
              />
            </div>
            <slot name="mobile-card" :row="row" :index="index">
              <div class="data-table-mobile-card-header">
                <div class="data-table-mobile-card-title">
                  {{ getFallbackValue(row, fallbackTitleColumn?.key) }}
                </div>
                <div v-if="fallbackStatusColumn" class="data-table-mobile-card-status">
                  {{ getFallbackValue(row, fallbackStatusColumn.key) }}
                </div>
              </div>
              <div v-if="fallbackSubtitleColumn" class="data-table-mobile-card-subtitle">
                {{ getFallbackValue(row, fallbackSubtitleColumn.key) }}
              </div>
              <div v-if="fallbackMetaColumns.length > 0" class="data-table-mobile-card-meta">
                <span
                  v-for="col in fallbackMetaColumns"
                  :key="col.key"
                  class="data-table-mobile-card-meta-item"
                >
                  {{ col.title }}：{{ getFallbackValue(row, col.key) }}
                </span>
              </div>
            </slot>
            <div v-if="$slots['mobile-actions']" class="data-table-mobile-card-actions">
              <slot name="mobile-actions" :row="row" :index="index" />
            </div>
          </div>

          <div v-if="data.length === 0" class="data-table-mobile-empty">
            <Empty role="status">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <component :is="emptyIcon" aria-hidden="true" />
                </EmptyMedia>
                <EmptyTitle>{{ emptyCopy.title }}</EmptyTitle>
                <EmptyDescription v-if="emptyCopy.description">
                  {{ emptyCopy.description }}
                </EmptyDescription>
              </EmptyHeader>
              <EmptyContent v-if="emptyReason === 'filtered'">
                <Button type="button" variant="outline" data-testid="data-table-clear-filters" @click="emit('filter-reset')">
                  清除筛选
                </Button>
              </EmptyContent>
              <EmptyContent v-else-if="$slots['empty-actions']">
                <slot name="empty-actions" />
              </EmptyContent>
            </Empty>
          </div>
          <MobileInfiniteSentinel
            v-if="props.mobileInfiniteScroll && data.length > 0"
            :has-more="resolvedMobileHasMore"
            :loading="props.mobileLoadingMore"
            :total="total"
            :page-size="pageSize"
            :hide-total="isTotalInMobileSummary"
            @load-more="emit('load-more')"
          />
        </div>

        <table ref="tableRef" class="data-table" :style="mainTableStyle">
          <colgroup v-if="!embedded">
            <col
              v-for="(colStyle, colIdx) in mainColStyles"
              :key="colIdx"
              :style="colStyle"
            />
          </colgroup>
          <thead class="data-table-header">
            <tr>
              <th v-if="selectable" class="data-table-header-cell data-table-selection-cell !w-[40px] !min-w-[40px] !max-w-[40px] !overflow-visible !pl-space-4 !pr-space-1 text-left !text-clip">
                <Checkbox
                  :checked="allSelectableRowsSelected"
                  :indeterminate="someSelectableRowsSelected"
                  :disabled="selectableRows.length === 0"
                  aria-label="选择当前页全部可操作记录"
                  @update:checked="toggleAllRows"
                />
              </th>
              <th
                v-for="(col, colIndex) in processedColumns"
                :key="col.key"
                class="data-table-header-cell"
                :class="[
                  selectable && colIndex === 0 ? '!pl-space-2' : '',
                  getAlignClass(col.align),
                  col.fixed ? `fixed-${col.fixed}` : '',
                  col.fixed === 'left' && showLeftShadow ? 'has-shadow' : '',
                  col.fixed === 'left' && isHorizontallyOverflowing && !showLeftShadow ? 'is-overflow-edge' : '',
                  col.fixed === 'right' && showRightShadow ? 'has-shadow' : '',
                  col.headerClass ?? '',
                ]"
                :style="{
                  width: adaptiveColumnWidths[col.key] !== undefined ? `${adaptiveColumnWidths[col.key]}px` : col.width,
                  ...(col.fixed ? {
                    position: 'sticky',
                    [col.fixed]: getFixedOffset(col),
                    zIndex: col.fixed === 'left' ? 45 : 40
                  } : {})
                }"
              >
                <span class="data-table-header-label inline-flex items-center gap-space-1">
                  <span>{{ col.title }}</span>
                  <Pencil v-if="col.inlineEditable" class="data-table-header-edit-icon h-3 w-3 shrink-0 opacity-70" aria-hidden="true" />
                </span>
              </th>
              <th
                v-if="hasDesktopRowActions"
                class="data-table-header-cell data-table-actions-header"
                :class="{ 'has-shadow': showRightShadow }"
                aria-label="行操作"
              >
                操作
              </th>
            </tr>
          </thead>
          <tbody
            ref="tableBodyRef"
            class="data-table-body"
            @mouseover="handleBodyMouseOver"
            @mouseout="handleBodyMouseOut"
            @focusin="handleBodyFocusIn"
            @focusout="handleBodyFocusOut"
            @pointerdown="closeOverflowTooltip"
          >
            <tr
              v-for="(row, index) in data"
              :key="getRowKey(row, index)"
              :data-row-key="String(getRowKey(row, index))"
              :data-testid="props.getRowTestId?.(row, index)"
              class="data-table-row"
              :tabindex="rowInteractive ? -1 : undefined"
              :class="{
                'is-interactive': rowInteractive,
                'is-context-open': rowMenuOpen && rowMenuRow === row,
                'is-selected': isRowSelected(row, index),
                'is-highlighted': highlightedRowKey !== null && highlightedRowKey !== undefined && getRowKey(row, index) === highlightedRowKey,
                'has-multiline': hasMultilineColumn
              }"
              @click="handleRowClick(row, index, $event)"
              @contextmenu="handleRowContextMenu($event, row, index)"
              @keydown="handleRowKeydown($event, row, index)"
            >
              <td v-if="selectable" class="data-table-cell data-table-selection-cell !w-[40px] !min-w-[40px] !max-w-[40px] !overflow-visible !pl-space-4 !pr-space-1 text-left !text-clip" @click.stop>
                <TooltipProvider
                  v-if="!isRowSelectable(row, index) && getRowDisabledReason(row, index)"
                  :delay-duration="150"
                >
                  <Tooltip>
                    <TooltipTrigger as-child>
                      <span
                        class="flex w-fit cursor-not-allowed items-center justify-center rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring/50"
                        tabindex="0"
                        :aria-label="getRowDisabledReason(row, index)"
                        :data-testid="`row-select-disabled-${getRowKey(row, index)}`"
                      >
                        <Checkbox
                          class="pointer-events-none"
                          :checked="false"
                          :disabled="true"
                          :aria-label="`第 ${index + 1} 行不可选择`"
                        />
                      </span>
                    </TooltipTrigger>
                    <TooltipContent side="right">
                      {{ getRowDisabledReason(row, index) }}
                    </TooltipContent>
                  </Tooltip>
                </TooltipProvider>
                <Checkbox
                  v-else
                  :checked="isRowSelected(row, index)"
                  :disabled="!isRowSelectable(row, index)"
                  :aria-label="`选择第 ${index + 1} 行`"
                  :data-testid="`row-select-${getRowKey(row, index)}`"
                  @update:checked="toggleRowSelection(row, index, $event)"
                />
              </td>
              <td
                v-for="(col, colIndex) in processedColumns"
                :key="col.key"
                class="data-table-cell has-[.inline-edit-cell.is-editing]:relative has-[.inline-edit-cell.is-editing]:z-[25] has-[.inline-edit-cell.is-editing]:overflow-visible"
                :class="[
                  selectable && colIndex === 0 ? '!pl-space-2' : '',
                  col.key === primaryColumnKey ? 'data-table-cell--primary' : '',
                  isDetailColumn(col) ? 'data-table-cell--detail' : '',
                  col.multiline ? 'data-table-cell--multiline' : '',
                  getAlignClass(col.align),
                  col.fixed ? `fixed-${col.fixed}` : '',
                  col.fixed === 'left' && showLeftShadow ? 'has-shadow' : '',
                  col.fixed === 'left' && isHorizontallyOverflowing && !showLeftShadow ? 'is-overflow-edge' : '',
                  col.fixed === 'right' && showRightShadow ? 'has-shadow' : '',
                  col.cellClass ?? '',
                ]"
                :style="{
                  ...(col.fixed ? {
                    position: 'sticky',
                    [col.fixed]: getFixedOffset(col),
                    zIndex: col.fixed === 'left' ? 6 : 5
                  } : {})
                }"
              >
                <button
                  v-if="isDetailColumn(col)"
                  type="button"
                  class="data-table-row-detail-trigger"
                  :aria-label="getDetailLabel(row, index)"
                  @click.stop="handleRowClick(row, index)"
                >
                  {{ getDetailLabel(row, index) }}
                </button>
                <slot :name="`cell-${col.key}`" :row="row" :value="row[col.key]">
                  {{ row[col.key] ?? '-' }}
                </slot>
              </td>
              <td
                v-if="hasDesktopRowActions"
                class="data-table-cell data-table-actions-cell"
                :class="{ 'has-shadow': showRightShadow }"
                @click.stop
                @pointerdown.stop
              >
                <DesktopTableRowActions
                  :row="toActionRow(row)"
                  :actions="resolveRowActions(row, index)"
                />
              </td>
            </tr>
            <tr v-if="data.length === 0" class="data-table-empty-row">
              <td :colspan="processedColumns.length + (selectable ? 1 : 0) + (hasDesktopRowActions ? 1 : 0)" class="data-table-empty-cell">
                <Empty role="status">
                  <EmptyHeader>
                    <EmptyMedia variant="icon">
                      <component :is="emptyIcon" aria-hidden="true" />
                    </EmptyMedia>
                    <EmptyTitle>{{ emptyCopy.title }}</EmptyTitle>
                    <EmptyDescription v-if="emptyCopy.description">
                      {{ emptyCopy.description }}
                    </EmptyDescription>
                  </EmptyHeader>
                  <EmptyContent v-if="emptyReason === 'filtered'">
                    <Button type="button" variant="outline" data-testid="data-table-clear-filters" @click="emit('filter-reset')">
                      清除筛选
                    </Button>
                  </EmptyContent>
                  <EmptyContent v-else-if="$slots['empty-actions']">
                    <slot name="empty-actions" />
                  </EmptyContent>
                </Empty>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div
        v-if="isBatchBarVisible"
        class="data-table-batch-bar pointer-events-none z-[65] hidden justify-center sm:flex"
        :class="[
          effectiveScrollMode === 'contained' ? 'absolute inset-x-0 bottom-1' : 'sticky bottom-[52px] my-space-2',
          {
            'data-table-batch-bar--above-floating-footer': !isSummaryRowVisible && effectiveScrollMode === 'contained',
            'is-above-hscroll': !isSummaryRowVisible && effectiveScrollMode === 'contained' && showDockedHScroll,
          },
        ]"
      >
        <slot name="batch-bar" :selected-rows="selectedRowsOnPage" />
      </div>
      <div
        v-if="showDockedHScroll && !isSummaryRowVisible"
        class="data-table-hscroll-bar hidden shrink-0 items-center px-space-1 py-space-1 sm:flex"
        :class="{ 'mb-16': effectiveScrollMode === 'contained' }"
      >
        <div
          ref="hScrollTrackRef"
          role="scrollbar"
          aria-orientation="horizontal"
          aria-label="表格横向滚动条"
          :aria-valuenow="Math.round(scrollLeft)"
          aria-valuemin="0"
          :aria-valuemax="Math.round(maxScrollLeft)"
          tabindex="0"
          data-testid="data-table-hscroll-bar"
          class="data-table-hscroll-track relative h-2.5 w-full cursor-pointer select-none rounded-pill bg-muted/80 ring-1 ring-border/60 transition-colors hover:bg-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring/50"
          @pointerdown="handleHScrollTrackPointerDown"
          @keydown="handleHScrollKeydown"
        >
          <div
            data-testid="data-table-hscroll-thumb"
            class="data-table-hscroll-thumb absolute inset-y-0 rounded-pill bg-muted-foreground/45 transition-colors hover:bg-muted-foreground/65"
            :class="{ 'bg-muted-foreground/75': isDraggingHScroll }"
            :style="hScrollThumbStyle"
            @pointerdown.stop.prevent="handleHScrollThumbPointerDown"
          />
        </div>
      </div>
      </div>

      <!-- 固定吸底汇总条（脱离主滚动 table，固定于 .data-table-content 下方、分页条正上方） -->
      <div
        v-if="isSummaryRowVisible"
        class="data-table-summary-dock relative z-40 shrink-0"
        :class="[
          {
            'has-mobile-cards': resolvedMobileMode === 'card',
            'has-docked-hscroll': showDockedHScroll,
            '!mx-0 !mt-space-2 !mb-0 !pr-0': hasCustomSummaryDock,
          },
          `data-table-summary-dock--${effectiveScrollMode}`
        ]"
        :style="hasCustomSummaryDock ? undefined : summaryDockStyle"
      >
        <slot v-if="hasCustomSummaryDock" name="summary-dock" />
        <div
          v-else
          ref="summaryScrollerRef"
          class="data-table-summary-scroller w-full overflow-x-auto overflow-y-auto"
          @scroll="handleSummaryScroll"
        >
          <table
            class="data-table-summary-table w-full table-fixed border-separate border-spacing-0"
            :style="summaryTableStyle"
            aria-label="列表汇总"
          >
            <colgroup>
              <col
                v-for="(colStyle, colIdx) in summaryColStyles"
                :key="colIdx"
                :style="colStyle"
              />
            </colgroup>
            <DataTableSummaryRow
              :columns="processedColumns"
              :selectable="selectable ?? false"
              :has-desktop-row-actions="hasDesktopRowActions"
              :show-left-shadow="showLeftShadow"
              :show-right-shadow="showRightShadow"
              :is-overflowing="isHorizontallyOverflowing"
              :get-fixed-offset="getSummaryFixedOffset"
              :summary-data="props.summaryData ?? null"
              :loading="props.summaryLoading ?? false"
              :error="props.summaryError ?? null"
              :summary-preferences="effectiveSummaryPreferences"
              :total="total"
              :unit="props.summaryUnit ?? '条'"
              :selected-rows="selectedRowsOnPage"
              @select-metric="handleSelectSummaryMetric"
              @retry="emit('summary-retry')"
            />
          </table>
        </div>
        <div
          v-if="showDockedHScroll"
          class="data-table-hscroll-bar mt-space-1 hidden shrink-0 items-center px-space-1 sm:flex"
        >
          <div
            ref="hScrollTrackRef"
            role="scrollbar"
            aria-orientation="horizontal"
            aria-label="表格横向滚动条"
            :aria-valuenow="Math.round(scrollLeft)"
            aria-valuemin="0"
            :aria-valuemax="Math.round(maxScrollLeft)"
            tabindex="0"
            data-testid="data-table-hscroll-bar"
            class="data-table-hscroll-track relative h-2.5 w-full cursor-pointer select-none rounded-pill bg-muted/80 ring-1 ring-border/60 transition-colors hover:bg-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring/50"
            @pointerdown="handleHScrollTrackPointerDown"
            @keydown="handleHScrollKeydown"
          >
            <div
              data-testid="data-table-hscroll-thumb"
              class="data-table-hscroll-thumb absolute inset-y-0 rounded-pill bg-muted-foreground/45 transition-colors hover:bg-muted-foreground/65"
              :class="{ 'bg-muted-foreground/75': isDraggingHScroll }"
              :style="hScrollThumbStyle"
              @pointerdown.stop.prevent="handleHScrollThumbPointerDown"
            />
          </div>
        </div>
      </div>

      <!-- 分页区（固定在卡片底部） -->
      <div
        v-if="!$slots['replacement'] && !embedded && !isInitialLoading"
        class="data-table-footer"
        :class="{
          'data-table-footer--compact': compactPagination,
          'data-table-footer--hidden-mobile': props.mobileInfiniteScroll
        }"
      >
        <span v-if="!isTotalInSummaryRow" class="total-text">共 {{ total }} 条</span>
        <Pagination
          class="data-table-pagination"
          :page="page"
          :items-per-page="pageSize"
          :total="total"
          :sibling-count="1"
          show-edges
          @update:page="handlePageChange"
        >
          <PaginationContent>
            <PaginationPrevious />
            <template v-for="entry in paginationEntries" :key="entry.key">
              <PaginationItem
                v-if="entry.type === 'page'"
                :value="entry.value"
                :aria-label="`第 ${entry.value} 页`"
              >
                {{ entry.value }}
              </PaginationItem>
              <PaginationEllipsis v-else />
            </template>
            <PaginationNext />
          </PaginationContent>
        </Pagination>
        <SelectField
          :model-value="pageSize"
          class="page-size-field"
          trigger-class="page-size-select"
          :options="pageSizeOptions"
          aria-label="每页显示条数"
          @update:model-value="handlePageSizeChange"
        />
      </div>
      </template>
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

// 固定列（选择列、fixed 列、操作列）hover 背景：wash-hover 是半透明叠色，
// 固定列必须不透明才能遮住横向滚动到下方的内容；叠在 card 上合成后与普通单元格透出的行底色一致，
// 且固定列自身不透明会盖住行背景，不会出现两层 wash 叠加变深。
$sticky-row-hover-bg: linear-gradient(var(--wash-hover), var(--wash-hover)), hsl(var(--card));

// ==================== 表格容器 ====================
.data-table-state {
  flex: 1;
  min-height: 240px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: hsl(var(--card));
  border: 1px solid var(--hairline);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-1);
}

.data-table-loading {
  flex: 1;
  min-height: 240px;
  overflow: hidden;
}

.data-table-inline-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-3;
  padding: $space-2 $space-3;
  border-bottom: 1px solid hsl(var(--border));
  background: color-mix(in srgb, hsl(var(--status-warning)) var(--status-bg-mix), transparent);
  color: hsl(var(--foreground));
}

.data-table-inline-error-copy {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: $space-1;
  font-size: var(--font-size-caption);
}

.data-table-inline-error-copy span {
  color: hsl(var(--muted-foreground));
}

.data-table-wrapper {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.data-table-row-menu-trigger {
  position: fixed;
  width: 0;
  height: 0;
  overflow: hidden;
  pointer-events: none;
}

// ==================== 表格卡片（固定高度）====================
.data-table-card {
  --data-table-actions-width: 0px;
  background: hsl(var(--card));
  border: 1px solid var(--hairline);
  border-radius: var(--radius-xl);
  box-shadow: none;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.data-table-card--fill {
  min-height: 0;
}

.data-table-card--page,
.data-table-card--auto {
  flex: 0 0 auto;
  overflow: visible;
}

.data-table-card--no-scroll {
  overflow: visible;
}

.data-table-card--embedded {
  // 只读嵌入没有固定高度，也没有外层卡片兜住宽度：卡片自己裁圆角，窄屏由 .data-table-content 横向滚动。
  overflow: hidden;
  border-radius: var(--radius-lg);

  .data-table-content {
    max-width: 100%;
    overflow-x: auto;
  }

  .data-table {
    width: 100%;
    table-layout: auto;
    min-width: max-content;
  }

  .data-table-cell {
    white-space: normal;
    overflow-wrap: anywhere;
  }

  .data-table-row:last-child {
    border-bottom: 0;
  }
}

// ==================== 表格内容区（可滚动）====================
.data-table-content {
  position: relative;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: auto;  // 支持横向滚动（固定列模式）
}
.data-table-summary-scroller {
  &::-webkit-scrollbar { width: 8px; height: 0; }
  &::-webkit-scrollbar:horizontal { display: none; height: 0; }
  &::-webkit-scrollbar-thumb { background: transparent; }
  @supports not selector(::-webkit-scrollbar) { scrollbar-width: none; }
}
.data-table-content--replacement {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

.data-table-card:has(.data-table-content--replacement) {
  min-height: 0;
  overflow: hidden;
}

.data-table-content--page {
  overflow-y: visible;
}

.data-table-content--none {
  overflow: visible;
}

// ==================== 表格样式 ====================
.data-table {
  width: 100%; border-collapse: separate; border-spacing: 0; table-layout: fixed; min-width: max-content;
  &.is-measuring {
    table-layout: auto !important; width: max-content !important; min-width: 0 !important;
    col, th { width: auto !important; min-width: 0 !important; max-width: none !important; }
    .data-table-selection-cell { width: 40px !important; min-width: 40px !important; max-width: 40px !important; }
    .data-table-actions-header, .data-table-actions-cell { width: auto !important; min-width: 0 !important; max-width: none !important; }
    .data-table-cell--multiline { white-space: normal !important; max-width: 320px !important; }
  }
}

.data-table-mobile-list {
  display: none;
}

/*
 * The row remains a pointer enhancement, not a focusable table row.
 * This control is intentionally quiet in the visual design: sighted users
 * still use the existing row click, while keyboard and screen-reader users
 * get a real, named details entry in the tab order. Closing a detail sheet
 * puts focus back on the ROW (tabindex=-1, ring on the whole row) — not on
 * this trigger, which would pop the「查看…详情」button into the first cell.
 */
.data-table-row-detail-trigger,
.data-table-mobile-detail-trigger {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  white-space: nowrap;
  border: 0;
  clip: rect(0 0 0 0);
  clip-path: inset(50%);
}

.data-table-row-detail-trigger:focus-visible,
.data-table-mobile-detail-trigger:focus-visible {
  position: static;
  width: auto;
  height: var(--touch-target);
  min-height: var(--touch-target);
  max-width: 100%;
  padding: 0 $space-2;
  margin: 0 $space-1 $space-1 0;
  overflow: visible;
  clip: auto;
  clip-path: none;
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-md);
  background: hsl(var(--card));
  color: hsl(var(--foreground));
  font-size: var(--font-size-caption);
  font-weight: 500;
  line-height: 1;
  white-space: nowrap;
  text-decoration: none;
  outline: 2px solid hsl(var(--ring) / 0.5);
  outline-offset: 2px;
}

.data-table-row-detail-trigger:hover,
.data-table-mobile-detail-trigger:hover {
  background: var(--wash-hover);
}

.data-table-cell--detail {
  position: relative;
}

.data-table-mobile-detail-trigger:focus-visible {
  display: inline-flex;
  align-items: center;
}

.data-table-mobile-card-selection {
  display: flex;
  justify-content: flex-end;
  min-height: 24px;
  margin-bottom: $space-1;
}

.data-table-selection-cell {
  width: 40px;
  min-width: 40px;
  padding-left: $space-4;
  padding-right: $space-1;
  text-align: left;
  vertical-align: middle;
}

.data-table-header-cell.data-table-selection-cell {
  position: sticky;
  left: 0;
  z-index: 50;
  background: hsl(var(--muted));
}

.data-table-row .data-table-selection-cell {
  position: sticky;
  left: 0;
  z-index: 7;
  background: hsl(var(--card));
}

.data-table-row:hover .data-table-selection-cell,
.data-table-row.is-context-open .data-table-selection-cell {
  background: $sticky-row-hover-bg;
}

.data-table-mobile-card {
  background: hsl(var(--card));
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-lg);
  padding: $space-3;
  transition: background var(--duration-base) var(--ease-standard), border-color var(--duration-base) var(--ease-standard);

  &.is-interactive {
    cursor: pointer;
  }

}

.data-table-mobile-card-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: $space-2;
}

.data-table-mobile-card-title {
  min-width: 0;
  font-size: var(--font-size-body-strong);
  font-weight: 600;
  color: hsl(var(--foreground));
  overflow-wrap: anywhere;
}

.data-table-mobile-card-status {
  flex-shrink: 0;
  font-size: var(--font-size-body);
  color: hsl(var(--muted-foreground));
}

.data-table-mobile-card-subtitle {
  margin-top: $space-1;
  font-size: var(--font-size-body);
  color: hsl(var(--muted-foreground));
  overflow-wrap: anywhere;
}

.data-table-mobile-card-meta {
  display: flex;
  flex-wrap: wrap;
  gap: $space-1 $space-3;
  margin-top: $space-2;
  font-size: var(--font-size-body);
  color: hsl(var(--muted-foreground));
}

.data-table-mobile-card-meta-item {
  min-width: 0;
  max-width: 100%;
  overflow-wrap: anywhere;
}

.data-table-mobile-card-actions {
  display: flex;
  flex-wrap: wrap;
  gap: $space-2;
  margin-top: $space-2;
  padding-top: 0;
  border-top: none;

  &:not(:has(button, a, [role='button'])) {
    display: none;
  }
}

.data-table-mobile-empty {
  min-height: 180px;
  display: flex;
  align-items: center;
  justify-content: center;
}

// 表头（sticky 固定）
.data-table-header {
  position: sticky;
  top: 0;
  z-index: 30;
  background: hsl(var(--muted));  // 表头背景（list-page.md 3.2）
}

.data-table-header-cell {
  position: sticky;
  top: 0;
  z-index: 30;
  background: hsl(var(--muted));
  font-size: var(--font-size-control-sm);  // 表头字号（list-page.md 3.2）
  font-weight: 600;  // 表头字重（list-page.md 3.2）
  color: hsl(var(--muted-foreground));   // 表头文字色（list-page.md 3.2）
  padding: 12px 16px;
  text-align: left;
  white-space: nowrap;
  border-bottom: 1px solid hsl(var(--border));

  &.text-center { text-align: center; }
  &.text-right { text-align: right; }

  // 固定列样式
  &.fixed-left, &.fixed-right {
    background: hsl(var(--muted));
  }

  // 固定列阴影（滚动时显示）
  &.fixed-left.has-shadow {
    box-shadow: 1px 0 0 hsl(var(--border)), 8px 0 12px hsl(var(--foreground) / 0.04);
  }

  &.fixed-right.has-shadow {
    box-shadow: -1px 0 0 hsl(var(--border)), -8px 0 12px hsl(var(--foreground) / 0.04);
  }
}

.data-table-tools {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 32px;
  padding: 6px 12px;
  border-bottom: 1px solid hsl(var(--border));
  background: hsl(var(--card));
  flex-shrink: 0;
}
.data-table-tools-left {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  flex: 1 1 auto;
  overflow: hidden;
}

.data-table-tools-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: nowrap;
  flex-shrink: 0;
  gap: 6px;
  margin-left: auto;
}

.data-table-tools-divider {
  width: 1px;
  height: 18px;
  margin: 0 4px;
  background: hsl(var(--border));
  flex-shrink: 0;
}
.data-table-replacement {
  display: flex;
  flex: 1;
  min-height: 0;
  flex-direction: column;
  overflow: hidden;
  background: hsl(var(--card));
}

.data-table-content--board {
  min-height: 0;
  overflow: hidden;
}

// 表格行
.data-table-row {
  height: 44px;  // 行高（list-page.md 3.2）
  transition: background var(--duration-base) var(--ease-standard);
  border-bottom: 1px solid hsl(var(--border));  // 行分割线（list-page.md 3.2）

  // 右键菜单打开期间保留 hover 态，标明菜单作用的行
  &:hover,
  &.is-context-open {
    background: var(--wash-hover);  // Hover 背景（list-page.md 3.2）
  }

  &:last-child {
    border-bottom: none;
  }

  &.is-interactive {
    cursor: pointer;
  }

  &.is-interactive:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: calc(-1 * #{2px});
  }
}

// 表格单元格
.data-table-cell {
  font-size: var(--font-size-body);
  color: hsl(var(--muted-foreground));
  height: var(--touch-target);
  padding: 0 $space-3;
  vertical-align: middle;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;

  &:has(.data-table-stacked-cell) {
    height: auto;
    padding-top: 8px;
    padding-bottom: 8px;
    white-space: normal;
  }

  :deep(.data-table-stacked-cell) {
    display: flex;
    min-width: 0;
    max-width: 100%;
    flex-direction: column;
    gap: 2px;
  }

  &.text-right :deep(.data-table-stacked-cell) {
    align-items: flex-end;
  }

  &.text-center :deep(.data-table-stacked-cell) {
    align-items: center;
  }

  &.text-center { text-align: center; }
  &.text-right { text-align: right; }

  // 固定列样式
  &.fixed-left, &.fixed-right {
    background: hsl(var(--card));  // 固定列背景
  }

  // hover 时固定列背景同步
  .data-table-row:hover &.fixed-left,
  .data-table-row:hover &.fixed-right,
  .data-table-row.is-context-open &.fixed-left,
  .data-table-row.is-context-open &.fixed-right {
    background: $sticky-row-hover-bg;
  }

  // 固定列阴影（滚动时显示）
  &.fixed-left.has-shadow {
    box-shadow: 1px 0 0 hsl(var(--border)), 8px 0 12px hsl(var(--foreground) / 0.04);
  }

  &.fixed-right.has-shadow {
    box-shadow: -1px 0 0 hsl(var(--border)), -8px 0 12px hsl(var(--foreground) / 0.04);
  }
}
.data-table-cell--primary {
  color: hsl(var(--foreground));
  font-weight: 600;
}

.data-table-actions-header,
.data-table-actions-cell {
  position: sticky;
  right: 0;
  width: var(--data-table-actions-width);
  min-width: var(--data-table-actions-width);
  max-width: var(--data-table-actions-width);
  // 操作列是固定宽度的功能列，标题和按钮保持同一视觉轴线，避免右贴边显得突兀。
  text-align: center;
  background: hsl(var(--card));
  box-shadow: -1px 0 0 hsl(var(--border)), -8px 0 12px hsl(var(--foreground) / 0.04);
  z-index: 7;
}

.data-table-card.has-desktop-row-actions {
  --data-table-actions-width: 176px;
}

.data-table-actions-header {
  z-index: 46;
  background: hsl(var(--muted));
}

.data-table-row:hover .data-table-actions-cell,
.data-table-row.is-context-open .data-table-actions-cell {
  background: $sticky-row-hover-bg;
}

@media (max-width: $bp-sm - 1) {
  .data-table-card.has-desktop-row-actions {
    --data-table-actions-width: 0px;
  }

  .data-table-actions-header,
  .data-table-actions-cell {
    display: none;
  }
}

.data-table-empty-row {
  height: 180px;

  &:hover {
    background: transparent;
  }
}

.data-table-empty-cell {
  padding: $space-6;
  text-align: center;
}

// ==================== 分页区 ====================
.data-table-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: $space-3 $space-4;
  border-top: 1px solid hsl(var(--border));
  background: hsl(var(--card));
  flex-shrink: 0;
}

.total-text {
  font-size: var(--font-size-body);
  color: hsl(var(--muted-foreground));
  white-space: nowrap; // 防止换行
  flex-shrink: 0; // 不压缩宽度
}

.page-size-field {
  width: 112px;
  flex-shrink: 0;
}

.page-size-select {
  min-height: var(--touch-target);
  border-radius: var(--radius-md);
  font-size: var(--font-size-caption);
  cursor: pointer;

  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: 2px;
  }
}

.data-table-footer--compact {
  gap: $space-2;
}

// ==================== 响应式（MASTER.md §10）====================
@media (max-width: $bp-md - 1) {
  // 表格内容区：横向滚动 + 固定列（touch 优化）
  .data-table-content {
    -webkit-overflow-scrolling: touch;
  }

  // 固定列：touch target 合规 + 禁止手势冲突
  .data-table-header-cell.fixed-left,
  .data-table-header-cell.fixed-right,
  .data-table-cell.fixed-left,
  .data-table-cell.fixed-right {
    // 确保 touch target 合规
    min-height: var(--touch-target);
  }

  // 单元格：更紧凑的 padding
  .data-table-cell {
    padding: 0 $space-1;
  }

  // 固定列阴影：移动端更明显（便于感知边界）
  .data-table-header-cell.fixed-left.has-shadow,
  .data-table-cell.fixed-left.has-shadow {
    box-shadow: 1px 0 0 hsl(var(--border)), 10px 0 16px hsl(var(--foreground) / 0.06);
  }

  .data-table-header-cell.fixed-right.has-shadow,
  .data-table-cell.fixed-right.has-shadow {
    box-shadow: -1px 0 0 hsl(var(--border)), -10px 0 16px hsl(var(--foreground) / 0.06);
  }

  // 分页区：换行布局
  .data-table-footer {
    flex-wrap: wrap;
    gap: $space-2;
  }

  // 行高：Touch Target 合规（44px）
  .data-table-row {
    min-height: var(--touch-target);  // 44px
  }
}

@media (max-width: $bp-sm - 1) {
  .data-table-card.has-mobile-cards {
    // 移动端卡片列表由页面主体负责纵向滚动，避免页面 + DataTable 双滚动。
    overflow: visible;
  }

  .data-table-scroll-stage.has-mobile-cards,
  .data-table-content.has-mobile-cards {
    overflow: visible;
    padding: 0;
    background: transparent;
  }

  .data-table-content.has-mobile-cards .data-table,
  .data-table-summary-dock.has-mobile-cards {
    display: none;
  }
  .data-table-content.has-mobile-cards .data-table-mobile-list {
    display: flex;
    flex-direction: column;
    gap: var(--mobile-list-card-gap, $space-3);
    padding-bottom: $space-4;
  }

  .data-table-card.has-mobile-cards {
    height: auto !important;
    min-height: 0;
    border: 0;
    border-radius: 0;
    box-shadow: none;
    background: transparent;
  }

  .data-table-mobile-card {
    border: none;
    border-radius: var(--mobile-card-radius, var(--radius-lg));
    padding: var(--mobile-card-pad, $space-4);
    box-shadow: var(--mobile-card-shadow, var(--shadow-1));
    transition: transform var(--duration-base) var(--ease-standard),
      box-shadow var(--duration-base) var(--ease-standard);

    &.is-interactive:active {
      transform: scale(var(--press-scale));
    }
  }

  .data-table-tools {
    flex-wrap: wrap;
    gap: $space-2;
    min-height: var(--touch-target);
    padding: 0 0 $space-3;
    background: transparent;
    border-bottom: none;
  }

  .data-table-tools-actions {
    width: 100%;
    margin-left: 0;
  }

  .data-table-tools-left,
  .data-table-desktop-only-tools {
    display: none;
  }

  .data-table-tools--desktop-only {
    display: none;
  }

  .data-table-footer {
    padding: $space-3 0 calc($space-3 + var(--safe-bottom));
    justify-content: center;
    background: transparent;
    border-top: none;
  }

  .data-table-footer--hidden-mobile {
    display: none;
  }

  .data-table-footer .total-text {
    width: 100%;
    text-align: center;
    white-space: normal;
  }

  .data-table-footer .page-size-field {
    display: none;
  }

  .data-table-footer--compact {
    align-items: stretch;
  }
}

// ==================== 桌面端模板 3：脱壳独立条目卡（非 embedded）====================
@media (min-width: $bp-sm) {
  .data-table-desktop-only-tools {
    display: contents;
  }

  .data-table-card:not(.data-table-card--embedded) {
    position: relative;
    background: transparent;
    border: 0;
    border-radius: 0;
    box-shadow: none;
    overflow: visible;
    .data-table-tools {
      min-height: 32px;
      gap: 16px;
      padding: 0;
      margin-bottom: 12px;
      border-bottom: 0;
      background: transparent;
    }

    .data-table-replacement {
      background: transparent;
    }

    .data-table-content {
      min-height: 0; padding: 0 4px 16px; margin: 0 -4px;
      &.has-docked-hscroll { padding-left: 0; padding-right: 0; margin-left: 0; margin-right: 0; }
      &::-webkit-scrollbar:horizontal { display: none; height: 0; }
      &:not(.data-table-content--page):not(.data-table-content--none):not(.data-table-content--replacement) {
        scrollbar-gutter: stable; margin-right: -12px; padding-bottom: 76px;
        &.has-docked-hscroll { margin-right: -8px; &:not(.has-summary-row) { padding-bottom: 12px; } }
      }

      &:not(.data-table-content--page):not(.data-table-content--none):not(.data-table-content--replacement)::before {
        content: '';
        display: block;
        position: sticky;
        top: 0;
        left: 0;
        z-index: 55;
        width: 100%;
        height: var(--radius-lg);
        margin-top: calc(var(--radius-lg) * -1);
        opacity: 0;
        pointer-events: none;
        background: var(--canvas-ambient);
        background-attachment: fixed;
        mask-size: var(--radius-lg) var(--radius-lg);
        mask-repeat: no-repeat;
        mask-image: radial-gradient(circle at 100% 100%, transparent var(--radius-lg), hsl(var(--foreground)) calc(var(--radius-lg) + 0.75px)), radial-gradient(circle at 0 100%, transparent var(--radius-lg), hsl(var(--foreground)) calc(var(--radius-lg) + 0.75px));
        mask-position: left top, right top;
        -webkit-mask-size: var(--radius-lg) var(--radius-lg);
        -webkit-mask-repeat: no-repeat;
        -webkit-mask-image: radial-gradient(circle at 100% 100%, transparent var(--radius-lg), hsl(var(--foreground)) calc(var(--radius-lg) + 0.75px)), radial-gradient(circle at 0 100%, transparent var(--radius-lg), hsl(var(--foreground)) calc(var(--radius-lg) + 0.75px));
        -webkit-mask-position: left top, right top;
      }

      &.is-scrolled-y {
        &:not(.data-table-content--page):not(.data-table-content--none):not(.data-table-content--replacement)::before {
          opacity: 1;
        }

        .data-table-header-cell {
          box-shadow: 0 6px 16px -8px hsl(var(--foreground) / 0.1), inset 0 1px 0 var(--surface-glass-border);
        }
      }
    }

    .data-table-batch-bar--above-floating-footer { bottom: 68px; &.is-above-hscroll { bottom: 92px; } }
    .data-table-summary-dock {
      margin: 2px -4px -6px -4px;
      &.has-docked-hscroll { margin-left: 0; margin-right: 0; .data-table-summary-scroller { padding-left: 0; padding-right: 0; } }
      &:not(.data-table-summary-dock--page):not(.data-table-summary-dock--none) { margin-right: -12px; padding-right: var(--data-table-scrollbar-width, 0px); &.has-docked-hscroll { margin-right: -8px; } .data-table-summary-scroller { scrollbar-gutter: stable; } }
    }
    .data-table-summary-scroller { padding: 6px 4px; }
    &.data-table-card--has-batch-bar:not(.data-table-card--has-summary) .data-table-content:not(.data-table-content--page):not(.data-table-content--none):not(.data-table-content--replacement) {
      padding-bottom: 128px;
    }

    .data-table {
      border-collapse: separate;
      border-spacing: 0 8px;
      margin-top: -8px;
    }

    .data-table-header {
      background: transparent;
    }

    .data-table-header-cell {
      height: 36px;
      padding: 6px 16px;
      background: var(--surface-table-header);
      backdrop-filter: blur(var(--surface-table-header-blur)) saturate(160%);
      -webkit-backdrop-filter: blur(var(--surface-table-header-blur)) saturate(160%);
      font-size: var(--font-size-caption);
      font-weight: 600;
      letter-spacing: 0.01em;
      color: hsl(var(--muted-foreground));
      border-top: 1px solid var(--hairline);
      border-bottom: 1px solid var(--hairline);
      box-shadow: inset 0 1px 0 var(--surface-glass-border);
      transition: box-shadow var(--duration-base) var(--ease-standard),
        border-color var(--duration-base) var(--ease-standard);

      &:first-child {
        border-left: 1px solid var(--hairline);
        border-top-left-radius: var(--radius-lg);
        border-bottom-left-radius: var(--radius-lg);
      }

      &:last-child {
        border-right: 1px solid var(--hairline);
        border-top-right-radius: var(--radius-lg);
        border-bottom-right-radius: var(--radius-lg);
      }

      &.fixed-left,
      &.fixed-right,
      &.data-table-selection-cell,
      &.data-table-actions-header {
        background: var(--surface-table-header);
        backdrop-filter: blur(var(--surface-table-header-blur)) saturate(160%);
        -webkit-backdrop-filter: blur(var(--surface-table-header-blur)) saturate(160%);
      }

      &.fixed-left.is-overflow-edge { background: var(--surface-table-header); box-shadow: 1px 0 0 var(--hairline), inset 0 1px 0 var(--surface-glass-border); }
      &.fixed-left.has-shadow { background: var(--surface-table-header); box-shadow: 1px 0 0 hsl(var(--border)), 10px 0 16px -6px hsl(var(--foreground) / 0.12), inset 0 1px 0 var(--surface-glass-border); }
      &.fixed-right.has-shadow, &.data-table-actions-header.has-shadow { background: var(--surface-table-header); box-shadow: -1px 0 0 hsl(var(--border)), -10px 0 16px -6px hsl(var(--foreground) / 0.12), inset 0 1px 0 var(--surface-glass-border); }
    }

    .data-table-row > .data-table-cell {
      height: 56px; padding: 10px 16px; background: hsl(var(--card)); border-top: 1px solid var(--hairline); border-bottom: 1px solid var(--hairline);
      box-shadow: 0 2px 8px -4px hsl(var(--foreground) / 0.06), inset 0 1px 0 hsl(var(--card));
      transition: background-color var(--duration-base) var(--ease-standard), border-color var(--duration-base) var(--ease-standard), box-shadow var(--duration-base) var(--ease-standard);
      &:first-child { border-left: 1px solid var(--hairline); border-top-left-radius: var(--radius-lg); border-bottom-left-radius: var(--radius-lg); }
      &:last-child { border-right: 1px solid var(--hairline); border-top-right-radius: var(--radius-lg); border-bottom-right-radius: var(--radius-lg); }
    }

    .data-table-row {
      height: auto; background: transparent; border-bottom: 0;
      &:hover, &.is-context-open {
        background: transparent;
        > .data-table-cell, > .data-table-cell:first-child, > .data-table-cell:last-child,
        > .data-table-cell.fixed-left, > .data-table-cell.fixed-right, > .data-table-selection-cell, > .data-table-actions-cell {
          background: hsl(var(--card)); border-color: color-mix(in srgb, hsl(var(--brand)) 22%, var(--hairline));
          box-shadow: 0 10px 22px -12px hsl(var(--foreground) / 0.12), inset 0 1px 0 hsl(var(--card));
        }
        :deep(.desktop-table-row-action), :deep(.desktop-table-row-more) { border-color: hsl(var(--border)); color: hsl(var(--foreground)); }
      }
      &.is-selected, &.is-highlighted {
        > .data-table-cell, > .data-table-cell:first-child, > .data-table-cell:last-child,
        > .data-table-cell.fixed-left, > .data-table-cell.fixed-right, > .data-table-selection-cell, > .data-table-actions-cell {
          background: color-mix(in srgb, hsl(var(--brand)) 5%, hsl(var(--card))); border-color: hsl(var(--brand));
        }
        &:hover > .data-table-cell, &:hover > .data-table-cell:first-child, &:hover > .data-table-cell:last-child,
        &:hover > .data-table-cell.fixed-left, &:hover > .data-table-cell.fixed-right, &:hover > .data-table-selection-cell, &:hover > .data-table-actions-cell {
          background: color-mix(in srgb, hsl(var(--brand)) 9%, hsl(var(--card)));
          box-shadow: 0 10px 22px -12px hsl(var(--foreground) / 0.12), inset 0 1px 0 hsl(var(--card));
        }
      }
      &.has-multiline > .data-table-cell { vertical-align: middle; }
      > .data-table-cell.fixed-left.is-overflow-edge { box-shadow: 1px 0 0 var(--hairline), 4px 0 8px -4px hsl(var(--foreground) / 0.05), 0 2px 8px -4px hsl(var(--foreground) / 0.06); }
      > .data-table-cell.fixed-left.has-shadow, &:hover > .data-table-cell.fixed-left.has-shadow, &.is-context-open > .data-table-cell.fixed-left.has-shadow, &.is-selected:hover > .data-table-cell.fixed-left.has-shadow {
        box-shadow: 1px 0 0 hsl(var(--border)), 10px 0 16px -6px hsl(var(--foreground) / 0.12), 0 2px 8px -4px hsl(var(--foreground) / 0.06);
      }
      > .data-table-cell.fixed-right.has-shadow, &:hover > .data-table-cell.fixed-right.has-shadow, &.is-context-open > .data-table-cell.fixed-right.has-shadow, &.is-selected:hover > .data-table-cell.fixed-right.has-shadow,
      > .data-table-actions-cell.has-shadow, &:hover > .data-table-actions-cell.has-shadow, &.is-context-open > .data-table-actions-cell.has-shadow, &.is-selected:hover > .data-table-actions-cell.has-shadow {
        box-shadow: -1px 0 0 hsl(var(--border)), -10px 0 16px -6px hsl(var(--foreground) / 0.12), 0 2px 8px -4px hsl(var(--foreground) / 0.06);
      }
    }

    .data-table-cell--multiline { white-space: normal; overflow-wrap: anywhere; vertical-align: middle; }
    .data-table-actions-cell { box-shadow: none; }
    .data-table-empty-cell {
      background: hsl(var(--card));
      border: 1px solid var(--hairline);
      border-radius: var(--radius-lg);
      box-shadow: var(--shadow-1);
    }

    .data-table-footer {
      position: relative;
      z-index: 60;
      height: 40px;
      min-height: 40px;
      padding: 0 8px 0 16px;
      margin-top: $space-2;
      border: 1px solid var(--hairline);
      border-radius: var(--radius-pill);
      background: var(--surface-glass);
      backdrop-filter: blur(var(--surface-glass-blur)) saturate(180%);
      -webkit-backdrop-filter: blur(var(--surface-glass-blur)) saturate(180%);
      box-shadow: var(--shadow-1);
      .total-text {
        font-size: var(--font-size-caption);
        font-variant-numeric: tabular-nums;
      }

      .page-size-field {
        width: 100px;
      }

      :deep(.page-size-select) {
        height: 28px;
        min-height: 28px;
        padding-inline: 10px;
        border-radius: var(--radius-pill);
        border-color: var(--hairline);
        background: color-mix(in srgb, hsl(var(--card)) 62%, transparent);
        font-size: var(--font-size-caption);
      }
    }

    &:not(.data-table-card--page):not(.data-table-card--no-scroll):not(.data-table-card--has-summary) > .data-table-footer {
      position: absolute;
      left: 50%;
      right: auto;
      bottom: 16px;
      transform: translateX(-50%);
      width: max-content;
      max-width: calc(100% - 24px);
      gap: 16px;
      padding: 0 8px 0 18px;
      margin-top: 0;
      background: linear-gradient(
        180deg,
        color-mix(in srgb, hsl(var(--card)) 68%, transparent) 0%,
        color-mix(in srgb, hsl(var(--card)) 48%, transparent) 100%
      );
      border: 1px solid color-mix(in srgb, hsl(var(--card)) 88%, hsl(var(--foreground)) 12%);
      backdrop-filter: blur(14px) saturate(200%) brightness(1.02);
      -webkit-backdrop-filter: blur(14px) saturate(200%) brightness(1.02);
      box-shadow:
        0 14px 34px -6px hsl(var(--foreground) / 0.22),
        0 4px 12px -2px hsl(var(--foreground) / 0.12),
        0 0 0 1px hsl(var(--foreground) / 0.06),
        inset 0 1.5px 0 hsl(var(--card) / 0.95),
        inset 0 -1px 0 hsl(var(--foreground) / 0.05);
    }

    &.data-table-card--has-summary {
      .data-table-content,
      .data-table-content:not(.data-table-content--page):not(.data-table-content--none):not(.data-table-content--replacement) {
        flex: 1;
        min-height: 0;
        padding-bottom: 4px;
      }
      &.data-table-card--has-batch-bar .data-table-content:not(.data-table-content--page):not(.data-table-content--none):not(.data-table-content--replacement) {
        padding-bottom: 68px;
      }
      > .data-table-footer {
        position: relative;
        left: auto;
        right: auto;
        bottom: auto;
        transform: none;
        display: grid;
        grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
        align-items: center;
        width: 100%;
        max-width: 100%;
        height: auto;
        min-height: 44px;
        gap: $space-3;
        padding: $space-2 $space-4;
        margin-top: $space-2;
        border: 1px solid var(--hairline);
        border-top: 1px solid var(--hairline);
        border-radius: var(--radius-lg);
        background: hsl(var(--card));
        backdrop-filter: none;
        -webkit-backdrop-filter: none;
        box-shadow: var(--shadow-1);

        .total-text {
          grid-column: 1;
          justify-self: start;
        }

        .data-table-pagination {
          grid-column: 2;
          width: auto;
          margin: 0;
          justify-self: center;
        }

        .page-size-field {
          grid-column: 3;
          justify-self: end;
        }
      }
    }
    &.data-table-card--compact {
      .data-table {
        border-spacing: 0 6px;
        margin-top: -6px;
      }

      .data-table-header-cell {
        padding: 0 12px;
      }

      .data-table-row > .data-table-cell {
        height: 44px;
        padding: 8px 12px;
      }
    }
  }
}

</style>

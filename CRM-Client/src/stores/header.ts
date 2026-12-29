// CRM-Client/src/stores/header.ts
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import type { Component } from 'vue'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import type { FilterSummaryItem } from '@/components/crmwolf/listViewState'

export interface HeaderAction {
  id: string
  label: string
  handler: () => void
  type?: 'primary' | 'success' | 'danger' | 'default'
  icon?: Component
  disabled?: boolean
  visible?: boolean
  ariaLabel?: string  // Phase 6: Accessibility
}

export interface HeaderLeftAction {
  /** 左侧按钮图标 */
  icon: Component
  /** 左侧按钮点击处理 */
  handler: () => void
  /** 按钮是否处于激活状态（用于样式） */
  active?: boolean
  /** aria-label */
  ariaLabel?: string
}

export interface TabItem {
  /** Tab 唯一标识 */
  key: string
  /** Tab 显示文字 */
  label: string
  /** 是否禁用 */
  disabled?: boolean
  /** 徽标内容（如待办数量） */
  badge?: number | string
  /** 徽标视觉语义：destructive（待办红点，默认）| muted（轻量计数） */
  badgeTone?: 'destructive' | 'muted'
  /** 是否在该页签前显示竖向分隔线 */
  dividerBefore?: boolean
  /** 可选测试定位标识 */
  testId?: string
  /** 是否为用户自定义视图 */
  isCustomView?: boolean
  /** 视图来源，用于区分系统预设与用户保存的视图 */
  viewKind?: 'built-in' | 'custom'
  /** 视图可见范围（系统内置 / 团队共享 / 仅自己可见） */
  viewScope?: 'built-in' | 'team' | 'personal'
  /** 当前用户是否具备管理该团队视图的权限 */
  canManageTeamView?: boolean
  /** 自定义视图 ID */
  customViewId?: number
  /** 视图保存的筛选条件（用于桌面端悬浮预览） */
  filterConditions?: ListFilterCondition[]
  /** 视图预计算的筛选摘要（用于无 DataTable 上下文时的悬浮预览） */
  filterSummary?: FilterSummaryItem[]
  /** 重命名处理 */
  onRename?: () => void
  /** 移到最前 / 置顶处理 */
  onMoveToFirst?: () => void
  /** 复制处理 */
  onDuplicate?: () => void
  /** 使用当前筛选/排序/列配置更新视图 */
  onUpdateFromCurrent?: () => void
  /** 删除处理 */
  onDelete?: () => void
}

export interface HeaderConfig {
  showBack?: boolean
  backRoute?: string | null
  actions?: HeaderAction[]
  /** 左侧自定义按钮（替代默认返回按钮） */
  leftAction?: HeaderLeftAction | null
  /** ContextTabs 配置（替代页面标题） */
  tabs?: TabItem[] | null
  /** 当前激活的 Tab */
  activeTab?: string
}

const areTabsEqual = (left: TabItem[] | null, right: TabItem[] | null): boolean => {
  if (left === right) return true
  if (left === null || right === null) return left === right
  if (left.length !== right.length) return false

  return left.every((tab, index) => {
    const nextTab = right[index]
    return nextTab !== undefined &&
      tab.key === nextTab.key &&
      tab.label === nextTab.label &&
      tab.disabled === nextTab.disabled &&
      tab.badge === nextTab.badge &&
      tab.badgeTone === nextTab.badgeTone &&
      tab.dividerBefore === nextTab.dividerBefore &&
      tab.testId === nextTab.testId &&
      tab.isCustomView === nextTab.isCustomView &&
      tab.viewKind === nextTab.viewKind &&
      tab.customViewId === nextTab.customViewId &&
      tab.viewScope === nextTab.viewScope &&
      tab.canManageTeamView === nextTab.canManageTeamView &&
      (tab.filterSummary === undefined) === (nextTab.filterSummary === undefined) &&
      (tab.filterSummary?.length ?? 0) === (nextTab.filterSummary?.length ?? 0) &&
      Boolean(tab.onUpdateFromCurrent) === Boolean(nextTab.onUpdateFromCurrent)
  })
}

const areActionsEqual = (left: HeaderAction[], right: HeaderAction[]): boolean => {
  if (left === right) return true
  if (left.length !== right.length) return false

  return left.every((action, index) => {
    const nextAction = right[index]
    return nextAction !== undefined &&
      action.id === nextAction.id &&
      action.label === nextAction.label &&
      action.type === nextAction.type &&
      action.icon === nextAction.icon &&
      action.disabled === nextAction.disabled &&
      action.visible === nextAction.visible &&
      action.ariaLabel === nextAction.ariaLabel
  })
}

export const useHeaderStore = defineStore('header', () => {
  const showBack = ref(false)
  const backRoute = ref<string | null>(null)
  const actions = ref<HeaderAction[]>([])
  const leftAction = ref<HeaderLeftAction | null>(null)
  const tabs = ref<TabItem[] | null>(null)
  const activeTab = ref<string>('')
  const mobileBottomNavHidden = ref(false)

  const hasActions = computed(() => actions.value.length > 0)
  const hasLeftAction = computed(() => leftAction.value !== null)
  const hasTabs = computed(() => tabs.value !== null && tabs.value.length > 0)

  function configure(config: HeaderConfig): void {
    if (config.showBack !== undefined) showBack.value = config.showBack
    if (config.backRoute !== undefined) backRoute.value = config.backRoute
    if (config.actions !== undefined) actions.value = config.actions
    if (config.leftAction !== undefined) leftAction.value = config.leftAction
    if (config.tabs !== undefined) tabs.value = config.tabs
    if (config.activeTab !== undefined) activeTab.value = config.activeTab
  }

  function clear(): void {
    showBack.value = false
    backRoute.value = null
    actions.value = []
    leftAction.value = null
    tabs.value = null
    activeTab.value = ''
    mobileBottomNavHidden.value = false
  }

  function setBack(show: boolean, route?: string): void {
    showBack.value = show
    backRoute.value = route ?? null
    // 设置 back 时清除 leftAction
    if (show) {
      leftAction.value = null
    }
  }

  function setActions(newActions: HeaderAction[]): void {
    if (areActionsEqual(actions.value, newActions)) {
      actions.value.forEach((action, index) => {
        const nextAction = newActions[index]
        if (nextAction !== undefined) {
          action.handler = nextAction.handler
        }
      })
      return
    }
    actions.value = newActions
  }

  function addAction(action: HeaderAction): void {
    actions.value.push(action)
  }

  function removeAction(id: string): void {
    actions.value = actions.value.filter(a => a.id !== id)
  }

  function setLeftAction(action: HeaderLeftAction | null): void {
    leftAction.value = action
    // 设置 leftAction 时禁用 back
    if (action) {
      showBack.value = false
      backRoute.value = null
    }
  }

  function setTabs(newTabs: TabItem[] | null, initialTab?: string): void {
    const nextActiveTab = ((): string => {
      if (!newTabs || newTabs.length === 0) return ''
      if (initialTab !== undefined && initialTab !== '' && newTabs.some(tab => tab.key === initialTab)) return initialTab
      if (activeTab.value && newTabs.some(tab => tab.key === activeTab.value)) return activeTab.value
      return newTabs[0]?.key ?? ''
    })()

    if (areTabsEqual(tabs.value, newTabs)) {
      tabs.value?.forEach((tab, index) => {
        const nextTab = newTabs?.[index]
        if (nextTab === undefined) return
        if (nextTab.onRename === undefined) {
          delete tab.onRename
        } else {
          tab.onRename = nextTab.onRename
        }
        if (nextTab.onMoveToFirst === undefined) {
          delete tab.onMoveToFirst
        } else {
          tab.onMoveToFirst = nextTab.onMoveToFirst
        }
        if (nextTab.onDuplicate === undefined) {
          delete tab.onDuplicate
        } else {
          tab.onDuplicate = nextTab.onDuplicate
        }
        if (nextTab.onUpdateFromCurrent === undefined) {
          delete tab.onUpdateFromCurrent
        } else {
          tab.onUpdateFromCurrent = nextTab.onUpdateFromCurrent
        }
        if (nextTab.onDelete === undefined) {
          delete tab.onDelete
        } else {
          tab.onDelete = nextTab.onDelete
        }
        if (nextTab.viewScope === undefined) {
          delete tab.viewScope
        } else {
          tab.viewScope = nextTab.viewScope
        }
        if (nextTab.canManageTeamView === undefined) {
          delete tab.canManageTeamView
        } else {
          tab.canManageTeamView = nextTab.canManageTeamView
        }
        if (nextTab.filterConditions === undefined) {
          delete tab.filterConditions
        } else {
          tab.filterConditions = nextTab.filterConditions
        }
        if (nextTab.filterSummary === undefined) {
          delete tab.filterSummary
        } else {
          tab.filterSummary = nextTab.filterSummary
        }
      })
    } else {
      tabs.value = newTabs
    }

    if (activeTab.value !== nextActiveTab) {
      activeTab.value = nextActiveTab
    }

    if (!newTabs || newTabs.length === 0) {
      activeTab.value = ''
    }
  }

  function setActiveTab(tabKey: string): void {
    activeTab.value = tabKey
  }

  function setMobileBottomNavHidden(hidden: boolean): void {
    mobileBottomNavHidden.value = hidden
  }

  return {
    showBack,
    backRoute,
    actions,
    leftAction,
    tabs,
    activeTab,
    mobileBottomNavHidden,
    hasActions,
    hasLeftAction,
    hasTabs,
    configure,
    clear,
    setBack,
    setActions,
    addAction,
    removeAction,
    setLeftAction,
    setTabs,
    setActiveTab,
    setMobileBottomNavHidden
  }
})

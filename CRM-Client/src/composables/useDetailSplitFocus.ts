/**
 * useDetailSplitFocus - 两级并排抽屉的右栏状态（v2）
 *
 * 层级相对入口：列表页打开的详情是一级（单抽屉，留作左栏目录）；在它里面打开的下一件东西是二级，
 * 进右栏（≥1280 并排 / 768–1279 原地替换 / 手机不并排）；在二级里再打开才是三级下钻——右栏换成下一件、
 * 路径多一段（最多三段）、‹ 逐级退。宿主只决定「右栏是什么」；这里管模式切换、路径抬头、‹ × Esc 的退法，
 * 以及关右栏后焦点回到打开它的那一行。
 */
import { computed, nextTick, ref, type ComputedRef, type Ref } from 'vue'
import { useMediaQuery } from '@vueuse/core'
import { SPLIT_DRAWER_QUERY, type DetailSplitMode, type DetailSplitPathSegment } from '@/components/ui/detail-sheet/detailSplit'
import type { DetailContextNode } from '@/types/detailContext'
import { useMobileViewport } from '@/composables/useMobileViewport'

/** 右栏里还能下钻的宿主（DealJourneyDetailHost 暴露的）：节点栈即路径段 */
export interface SplitFocusHost {
  nodes: readonly DetailContextNode[]
  back: () => Promise<void> | void
  navigate: (index: number) => Promise<void> | void
  /** 右栏正停在商机 / 合同上：抬头行尾放「问助手」 */
  canAskAssistant?: boolean
  askAssistant?: () => void
}

/** 右栏的抬头路径与下钻宿主：第一段是一级对象（可点，关右栏），末段是当前 */
export interface SplitFocusShape {
  segments: DetailSplitPathSegment[]
  host: SplitFocusHost | null
}

export interface DetailSplitFocusOptions<Focus> {
  /** 右栏是什么 → 路径段与下钻宿主（在 computed 里调用，读宿主的响应式状态） */
  shape: (focus: Focus) => SplitFocusShape
  /** 有焦点也不并排的场合（审批只读来源、内嵌在别的右栏里）；手机一律不并排 */
  disabled?: () => boolean
  /** 关右栏后的收尾（如收起阅读态） */
  onClose?: () => void
}

export interface DetailSplitFocus<Focus> {
  focus: Ref<Focus | null>
  splitMode: ComputedRef<DetailSplitMode>
  splitPath: ComputedRef<DetailSplitPathSegment[]>
  /** 右栏比它的根深了一层（旅程栈里不止旅程）：行首是「‹」，否则是「×」 */
  splitDrilled: ComputedRef<boolean>
  /** 打开右栏；第一次打开时记住触发元素，关右栏后焦点回到它 */
  openFocus: (next: Focus, trigger?: HTMLElement) => void
  closeFocus: () => Promise<void>
  /** ‹ / ×：下钻了先退一级，否则关右栏 */
  handleBack: () => Promise<void>
  /** 点路径段：第一段是一级（关右栏），其余交给下钻宿主 */
  handleNavigate: (index: number) => Promise<void>
  /** Esc：右栏开着就先退右栏，不让抽屉整个关掉；没开或不能并排时放行 */
  handleEscape: (event: KeyboardEvent) => void
}

/** 右栏是一段下钻栈（旅程 › 记录）：根可点关右栏，栈里的上级段交给宿主 */
export const stackSplitShape = (root: string, host: SplitFocusHost | null): SplitFocusShape => {
  const nodes = host?.nodes ?? []
  return {
    segments: [
      { label: root, clickable: true },
      ...nodes.map((node, index) => ({ label: node.label, clickable: index < nodes.length - 1 })),
    ],
    host,
  }
}

/** 右栏是叶子（清单 / 阅读 / 单据）：没有下钻栈；root 为 null 时抬头只有自己那一段 */
export const leafSplitShape = (root: string | null, label: string): SplitFocusShape => ({
  segments: root === null
    ? [{ label, clickable: false }]
    : [{ label: root, clickable: true }, { label, clickable: false }],
  host: null,
})

export function useDetailSplitFocus<Focus>(options: DetailSplitFocusOptions<Focus>): DetailSplitFocus<Focus> {
  const focus = ref<Focus | null>(null) as Ref<Focus | null>
  const isMobile = useMobileViewport()
  const isWideViewport = useMediaQuery(SPLIT_DRAWER_QUERY)
  let focusTrigger: HTMLElement | null = null
  const splitMode = computed<DetailSplitMode>(() => {
    if (focus.value === null || isMobile.value || options.disabled?.() === true) return 'single'
    return isWideViewport.value ? 'split' : 'replace'
  })

  const shape = computed<SplitFocusShape | null>(() => (focus.value === null ? null : options.shape(focus.value)))
  const splitPath = computed<DetailSplitPathSegment[]>(() => shape.value?.segments ?? [])
  const splitDrilled = computed<boolean>(() => (shape.value?.host?.nodes?.length ?? 0) > 1)

  const openFocus = (next: Focus, trigger?: HTMLElement): void => {
    if (focus.value === null) {
      const candidate = trigger ?? document.activeElement
      focusTrigger = candidate instanceof HTMLElement ? candidate : null
    }
    focus.value = next
  }

  const closeFocus = async (): Promise<void> => {
    if (focus.value === null) return
    focus.value = null
    options.onClose?.()
    await nextTick()
    const trigger = focusTrigger
    focusTrigger = null
    if (trigger !== null && trigger.isConnected) trigger.focus()
  }

  const handleBack = async (): Promise<void> => {
    if (splitDrilled.value) {
      await shape.value?.host?.back()
      return
    }
    await closeFocus()
  }

  const handleNavigate = async (index: number): Promise<void> => {
    const host = shape.value?.host ?? null
    if (index === 0 || host === null) {
      await closeFocus()
      return
    }
    await host.navigate(index - 1)
  }

  const handleEscape = (event: KeyboardEvent): void => {
    if (splitMode.value === 'single') return
    event.preventDefault()
    void handleBack()
  }

  return { focus, splitMode, splitPath, splitDrilled, openFocus, closeFocus, handleBack, handleNavigate, handleEscape }
}

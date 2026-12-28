<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import {
  ArrowRight,
  ArrowUpRight,
  Clock,
  Search,
  SearchX,
  Sparkles,
  X,
} from 'lucide-vue-next'
import {
  ErrorState,
  LoadingSkeleton,
  PersonAvatar,
  StatusBadge,
} from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import {
  Command,
  CommandGroup,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '@/components/ui/empty'
import { Kbd } from '@/components/ui/kbd'
import { useMobileViewport } from '@/composables/useMobileViewport'
import GlobalSearchActivityRow from './GlobalSearchActivityRow.vue'
import GlobalSearchMobilePage from './GlobalSearchMobilePage.vue'
import GlobalSearchResultRow from './GlobalSearchResultRow.vue'
import { formatRelativeRecentTime } from './highlightText'
import {
  CATEGORY_TABS,
  resolveSearchBadgeProps,
  useGlobalSearchSession,
} from './useGlobalSearchSession'

const isMobile = useMobileViewport()
const session = useGlobalSearchSession()

const {
  modalOpen,
  recentViews,
  recentError,
  query,
  activeTab,
  activeIndex,
  isComposing,
  handoffBusy,
  quickResponse,
  quickLoading,
  quickShowSkeleton,
  quickError,
  activityResponse,
  activityLoading,
  activityShowSkeleton,
  activityError,
  lastActivityQuery,
  recentShowSkeleton,
  trimmedQuery,
  isZeroInput,
  isActivitiesTab,
  needsActivitySubmit,
  quickPages,
  visibleGroups,
  flatQuickItems,
  activityItems,
  currentItemCount,
  primaryAction,
  tabCount,
  flatIndexFor,
  loadRecentViewsOnOpen,
  runQuickSearch,
  runActivitySearch,
  selectTab,
  switchToActivitiesTab,
  openQuickItem,
  openActivityItem,
  openRecentItem,
  openQuickPage,
  askSalesAssistant,
  triggerPrimaryAction,
  recentEntityIcon,
} = session

const inputRef = ref<HTMLInputElement | null>(null)
const listContainerRef = ref<{ $el?: HTMLElement } | HTMLElement | null>(null)
const LISTBOX_ID = 'global-search-listbox'
let compositionEndTimer: ReturnType<typeof setTimeout> | null = null

const activeOptionId = computed<string | undefined>(() => {
  if (currentItemCount.value === 0) return undefined
  const idx = activeIndex.value
  if (isZeroInput.value) {
    if (idx < recentViews.value.length) return `gs-opt-recent-${idx}`
    const pageIdx = idx - recentViews.value.length
    if (pageIdx >= 0 && pageIdx < quickPages.value.length) return `gs-opt-page-${pageIdx}`
    return undefined
  }
  if (isActivitiesTab.value) {
    return idx >= 0 && idx < activityItems.value.length ? `gs-opt-activity-${idx}` : undefined
  }
  return idx >= 0 && idx < flatQuickItems.value.length ? `gs-opt-quick-${idx}` : undefined
})

const activeCommandValue = computed<string>(() => {
  if (currentItemCount.value === 0) return ''
  const idx = activeIndex.value
  if (isZeroInput.value) {
    if (idx < recentViews.value.length) {
      const recent = recentViews.value[idx]
      return recent ? `recent:${recent.entity_type}:${recent.entity_id}` : ''
    }
    const page = quickPages.value[idx - recentViews.value.length]
    return page ? `page:${page.path}` : ''
  }
  if (isActivitiesTab.value) {
    const activity = activityItems.value[idx]
    return activity ? `activity:${activity.activity_id}` : ''
  }
  const quick = flatQuickItems.value[idx]
  return quick ? `quick:${quick.entity_type}:${quick.entity_id}` : ''
})

function handleCompositionStart(): void {
  if (compositionEndTimer !== null) {
    clearTimeout(compositionEndTimer)
    compositionEndTimer = null
  }
  isComposing.value = true
}

function handleCompositionEnd(): void {
  if (compositionEndTimer !== null) clearTimeout(compositionEndTimer)
  compositionEndTimer = setTimeout(() => {
    isComposing.value = false
    compositionEndTimer = null
  }, 0)
}

onBeforeUnmount(() => {
  if (compositionEndTimer !== null) {
    clearTimeout(compositionEndTimer)
    compositionEndTimer = null
  }
})

function focusSearchInput(selectAll = false): void {
  const el = inputRef.value
  if (el === null) return
  el.focus()
  if (selectAll) {
    el.select()
  }
}

function clearQueryAndFocus(): void {
  session.clearQuery()
  void nextTick(() => {
    focusSearchInput(false)
  })
}

function scrollActiveIntoView(): void {
  void nextTick(() => {
    const raw = listContainerRef.value
    const container =
      raw instanceof HTMLElement
        ? raw
        : raw?.$el instanceof HTMLElement
          ? raw.$el
          : null
    const activeEl = container?.querySelector<HTMLElement>('[data-active="true"]')
    if (typeof activeEl?.scrollIntoView === 'function') {
      activeEl.scrollIntoView({ block: 'nearest' })
    }
  })
}


function handleInputKeydown(event: KeyboardEvent): void {
  if (isComposing.value || event.isComposing || event.keyCode === 229) return

  if (event.key === 'ArrowDown') {
    if (currentItemCount.value === 0) return
    event.preventDefault()
    event.stopPropagation()
    activeIndex.value = (activeIndex.value + 1) % currentItemCount.value
    scrollActiveIntoView()
    return
  }

  if (event.key === 'ArrowUp') {
    if (currentItemCount.value === 0) return
    event.preventDefault()
    event.stopPropagation()
    activeIndex.value = (activeIndex.value - 1 + currentItemCount.value) % currentItemCount.value
    scrollActiveIntoView()
    return
  }

  if (event.key === 'Enter') {
    event.preventDefault()
    event.stopPropagation()
    triggerPrimaryAction()
  }
}

watch(modalOpen, (open) => {
  if (open && !isMobile.value) {
    void nextTick(() => {
      focusSearchInput(true)
    })
  }
})
</script>

<template>
  <!-- Dedicated Mobile Full-Screen Search Page (<768px) -->
  <GlobalSearchMobilePage v-if="isMobile" :session="session" />

  <!-- Desktop Centered Command-Palette Search Modal (>=768px) -->
  <Dialog v-else :open="modalOpen" @update:open="modalOpen = $event">
    <DialogContent
      size="lg"
      :elevated="true"
      :hide-close="true"
      class="gs-dialog-content flex flex-col gap-0 overflow-hidden bg-card p-0"
    >
      <DialogTitle class="sr-only">全站快捷搜索</DialogTitle>
      <DialogDescription class="sr-only">
        搜索客户、联系人、商机、合同、发票以及客户跟进记录
      </DialogDescription>

      <Command
        :model-value="activeCommandValue"
        :should-filter="false"
        :highlight-on-hover="false"
        class="gs-shell min-h-0 flex-1 rounded-none bg-transparent"
      >
        <!-- Desktop Search Input Bar -->
        <div
          class="gs-input-bar flex shrink-0 items-center gap-space-2 border-b border-border px-space-4 py-space-3"
          cmdk-input-wrapper
        >
          <div class="flex min-w-0 flex-1 items-center gap-space-2">
            <Search class="size-icon-sm shrink-0 text-muted-foreground" aria-hidden="true" />
            <input
              ref="inputRef"
              v-model="query"
              type="text"
              autocomplete="off"
              spellcheck="false"
              role="combobox"
              aria-autocomplete="list"
              :aria-expanded="modalOpen"
              :aria-controls="LISTBOX_ID"
              :aria-activedescendant="activeOptionId"
              class="gs-input min-w-0 flex-1 border-0 bg-transparent p-0 text-body text-foreground shadow-none placeholder:text-muted-foreground"
              placeholder="搜索客户、联系人、手机号、合同号，或拼音首字母…"
              aria-label="全站搜索"
              @compositionstart="handleCompositionStart"
              @compositionend="handleCompositionEnd"
              @keydown="handleInputKeydown"
            />
            <Button
              v-if="query.length > 0"
              type="button"
              variant="ghost"
              size="icon-sm"
              class="shrink-0 text-muted-foreground hover:bg-wash-hover hover:text-foreground"
              aria-label="清空搜索词"
              @click="clearQueryAndFocus"
            >
              <X class="size-icon-xs" aria-hidden="true" />
            </Button>
          </div>

          <Kbd>Esc</Kbd>
        </div>

        <!-- Category Tabs Bar -->
        <div
          class="gs-tabs-bar flex shrink-0 items-center justify-between gap-space-2 border-b border-border px-space-4 py-space-2"
          role="tablist"
          aria-label="搜索结果分类"
        >
          <div class="gs-tabs-scroll flex min-w-0 flex-1 items-center gap-space-1 overflow-x-auto">
            <div class="inline-flex items-center gap-space-1 rounded-pill bg-[var(--surface-segmented)] p-space-1">
              <button
                v-for="tab in CATEGORY_TABS"
                :key="tab.key"
                type="button"
                role="tab"
                :aria-selected="activeTab === tab.key"
                class="gs-tab-pill inline-flex h-control-sm shrink-0 items-center gap-space-1 rounded-pill px-space-3 text-caption font-medium"
                :class="
                  activeTab === tab.key
                    ? 'border border-hairline bg-card font-semibold text-foreground shadow-1'
                    : 'text-muted-foreground hover:bg-wash-hover hover:text-foreground'
                "
                @click="selectTab(tab.key)"
              >
                <span>{{ tab.label }}</span>
                <span
                  v-if="tabCount(tab.key) !== null"
                  class="tabular-nums text-muted-foreground"
                >
                  {{ tabCount(tab.key) }}
                </span>
              </button>
            </div>
          </div>

          <span class="gs-tabs-divider" aria-hidden="true" />

          <button
            type="button"
            role="tab"
            :aria-selected="isActivitiesTab"
            class="gs-tab-pill inline-flex h-control-sm shrink-0 items-center gap-space-1 rounded-pill border px-space-3 text-caption font-medium"
            :class="
              isActivitiesTab
                ? 'tone-surface border-brand/30 font-semibold shadow-1'
                : 'border-hairline bg-card text-muted-foreground hover:bg-wash-hover hover:text-foreground'
            "
            :data-tone="isActivitiesTab ? 'brand' : undefined"
            @click="selectTab('activities')"
          >
            <Sparkles class="size-icon-xs text-brand" aria-hidden="true" />
            <span>跟进内容</span>
            <span
              v-if="tabCount('activities') !== null"
              class="tabular-nums"
              :class="isActivitiesTab ? 'text-tone-brand' : 'text-muted-foreground'"
            >
              {{ tabCount('activities') }}
            </span>
          </button>
        </div>

        <!-- Scrollable Results / Zero-State Area -->
        <CommandList
          :id="LISTBOX_ID"
          ref="listContainerRef"
          class="gs-body min-h-0 max-h-none flex-1 overflow-y-auto px-space-3 py-space-3"
          :aria-label="isZeroInput ? '最近看过与常用页面' : '搜索结果'"
        >
          <!-- ZERO-INPUT STATE -->
          <template v-if="isZeroInput">
            <section class="mb-space-4">
              <div class="mb-space-2 flex items-center justify-between px-space-2">
                <span class="text-caption font-medium text-muted-foreground">最近看过</span>
                <span class="text-caption text-muted-foreground/80">仅自己可见</span>
              </div>

              <div v-if="recentShowSkeleton" class="px-space-2">
                <LoadingSkeleton type="list" :rows="3" />
              </div>

              <ErrorState
                v-else-if="recentError"
                :title="recentError"
                class="min-h-0 py-space-4"
              >
                <template #action>
                  <Button type="button" variant="outline" size="sm" @click="loadRecentViewsOnOpen">
                    重新加载
                  </Button>
                </template>
              </ErrorState>

              <Empty v-else-if="recentViews.length === 0" density="compact">
                <EmptyHeader>
                  <EmptyMedia variant="icon">
                    <Clock aria-hidden="true" />
                  </EmptyMedia>
                  <EmptyDescription>
                    你最近打开过的客户、商机、合同、发票会出现在这里
                  </EmptyDescription>
                </EmptyHeader>
              </Empty>

              <CommandGroup v-else class="space-y-space-1 p-0">
                <CommandItem
                  v-for="(item, idx) in recentViews"
                  :id="`gs-opt-recent-${idx}`"
                  :key="`${item.entity_type}:${item.entity_id}`"
                  :value="`recent:${item.entity_type}:${item.entity_id}`"
                  :data-active="activeIndex === idx ? 'true' : undefined"
                  class="gs-recent-row flex w-full cursor-pointer items-center gap-space-3 rounded-lg px-space-3 py-space-2 text-left text-body data-[highlighted]:bg-transparent data-[highlighted]:text-inherit"
                  :class="activeIndex === idx ? 'bg-wash-selected data-[highlighted]:bg-wash-selected' : 'hover:bg-wash-hover'"
                  @select.prevent="openRecentItem(item)"
                  @mouseenter="activeIndex = idx"
                >
                  <PersonAvatar
                    v-if="item.entity_type === 'contact'"
                    :name="item.title"
                    size="sm"
                    :show-name="false"
                  />
                  <span
                    v-else
                    class="flex size-control shrink-0 items-center justify-center rounded-md bg-surface-inset text-muted-foreground select-none"
                    aria-hidden="true"
                  >
                    <component :is="recentEntityIcon(item.entity_type)" class="size-icon-sm" />
                  </span>

                  <span class="min-w-0 flex-1">
                    <span class="flex items-center gap-space-2">
                      <span class="truncate text-body font-medium text-foreground">{{ item.title }}</span>
                      <span
                        v-if="item.code"
                        class="inline-flex shrink-0 rounded-sm border border-border bg-muted/60 px-space-1 py-0.5 font-mono text-caption text-muted-foreground tabular-nums"
                      >
                        {{ item.code }}
                      </span>
                    </span>
                    <span class="mt-0.5 block truncate text-caption text-muted-foreground">
                      {{ item.subtitle }}
                    </span>
                  </span>

                  <span class="flex shrink-0 items-center gap-space-2">
                    <StatusBadge
                      v-if="item.badge"
                      v-bind="resolveSearchBadgeProps(item.badge)"
                      size="small"
                    />
                    <span class="text-caption text-muted-foreground tabular-nums">
                      {{ formatRelativeRecentTime(item.viewed_at) }}
                    </span>
                  </span>
                </CommandItem>
              </CommandGroup>
            </section>

            <!-- Quick Page Shortcuts -->
            <section v-if="quickPages.length > 0">
              <div class="mb-space-2 px-space-2 text-caption font-medium text-muted-foreground">
                常用页面直达
              </div>
              <CommandGroup class="space-y-space-1 p-0">
                <CommandItem
                  v-for="(page, pageIdx) in quickPages"
                  :id="`gs-opt-page-${pageIdx}`"
                  :key="page.path"
                  :value="`page:${page.path}`"
                  :data-active="activeIndex === recentViews.length + pageIdx ? 'true' : undefined"
                  class="gs-quick-page flex w-full cursor-pointer items-center justify-between gap-space-3 rounded-lg px-space-3 py-space-2 text-left text-body data-[highlighted]:bg-transparent data-[highlighted]:text-inherit"
                  :class="activeIndex === recentViews.length + pageIdx ? 'bg-wash-selected data-[highlighted]:bg-wash-selected' : 'hover:bg-wash-hover'"
                  @select.prevent="openQuickPage(page)"
                  @mouseenter="activeIndex = recentViews.length + pageIdx"
                >
                  <span class="flex min-w-0 items-center gap-space-3">
                    <span
                      class="flex size-control shrink-0 items-center justify-center rounded-md bg-surface-inset text-muted-foreground select-none"
                      aria-hidden="true"
                    >
                      <component :is="page.icon" class="size-icon-sm" />
                    </span>
                    <span class="truncate text-body font-medium text-foreground">{{ page.label }}</span>
                  </span>

                  <span class="flex shrink-0 items-center gap-space-2">
                    <span
                      v-if="page.badge !== undefined"
                      class="tone-surface inline-flex shrink-0 items-center rounded-pill px-space-2 py-0.5 text-caption font-medium tabular-nums"
                      :data-tone="page.badgeTone"
                    >
                      {{ page.badge }}
                    </span>
                    <span
                      v-else-if="page.hint"
                      class="text-caption text-muted-foreground"
                    >
                      {{ page.hint }}
                    </span>
                  </span>
                </CommandItem>
              </CommandGroup>
            </section>
          </template>

          <!-- TIER-2 ON-DEMAND ACTIVITIES MODE -->
          <template v-else-if="isActivitiesTab">
            <div
              class="mb-space-3 flex flex-wrap items-center justify-between gap-space-2 rounded-md border border-hairline bg-surface-inset px-space-3 py-space-2 text-caption text-muted-foreground"
            >
              <span class="flex items-center gap-space-2">
                <Sparkles class="size-icon-xs text-brand" aria-hidden="true" />
                <template v-if="activityResponse && !needsActivitySubmit">
                  <span>
                    {{ activityResponse.mode_used === 'hybrid' ? '关键词 + 语义匹配' : '关键词匹配' }}
                    · {{ activityResponse.scope_label }}（{{ activityResponse.total }} 条命中）
                  </span>
                </template>
                <span v-else>按回车或点击按钮触发跟进记录与会议纪要检索</span>
              </span>
              <span class="text-caption text-muted-foreground/80">按回车触发</span>
            </div>

            <div
              v-if="activityResponse?.degraded_reason && !needsActivitySubmit"
              class="tone-surface mb-space-3 rounded-md px-space-3 py-space-2 text-caption"
              data-tone="warning"
            >
              {{ activityResponse.degraded_reason }}
            </div>

            <div v-if="activityShowSkeleton" class="px-space-2">
              <LoadingSkeleton type="list" :rows="3" />
            </div>

            <ErrorState
              v-else-if="activityError"
              :title="activityError"
            >
              <template #action>
                <Button type="button" variant="outline" size="sm" @click="runActivitySearch()">
                  重新加载
                </Button>
              </template>
            </ErrorState>

            <Empty v-else-if="needsActivitySubmit || activityResponse === null">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <Sparkles aria-hidden="true" />
                </EmptyMedia>
                <EmptyTitle>搜索跟进记录与会议纪要</EmptyTitle>
                <EmptyDescription>
                  在你有权查看的客户跟进记录与会议纪要中搜索「{{ trimmedQuery }}」
                </EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                <Button type="button" variant="outline" size="sm" @click="runActivitySearch()">
                  <Sparkles class="text-brand" aria-hidden="true" />
                  立即搜索跟进内容
                </Button>
              </EmptyContent>
            </Empty>

            <Empty v-else-if="activityItems.length === 0 && !activityLoading">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <SearchX aria-hidden="true" />
                </EmptyMedia>
                <EmptyTitle>未找到相关跟进内容</EmptyTitle>
                <EmptyDescription>
                  在你可见客户的跟进记录和会议纪要中，未找到与「{{ trimmedQuery }}」相关的内容
                </EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  :disabled="handoffBusy"
                  @click="askSalesAssistant"
                >
                  <Sparkles class="text-brand" aria-hidden="true" />
                  去销售助手问「{{ trimmedQuery }}」
                  <ArrowUpRight aria-hidden="true" />
                </Button>
              </EmptyContent>
            </Empty>

            <CommandGroup v-else class="space-y-space-2 p-0">
              <GlobalSearchActivityRow
                v-for="(item, idx) in activityItems"
                :key="`${lastActivityQuery}:${item.activity_id}`"
                :option-id="`gs-opt-activity-${idx}`"
                :item="item"
                :active="activeIndex === idx"
                @select="openActivityItem(item)"
                @hover="activeIndex = idx"
              />
            </CommandGroup>

            <!-- Tier-2 Bottom Assistant Handoff Strip -->
            <div
              v-if="activityItems.length > 0"
              class="tone-surface mt-space-4 flex items-center justify-between gap-space-2 rounded-lg border border-brand/20 px-space-3 py-space-2"
              data-tone="brand"
            >
              <span class="flex items-center gap-space-2 text-caption text-foreground">
                <Sparkles class="size-icon-xs shrink-0 text-brand" aria-hidden="true" />
                <span>需要跨客户归纳结论或汇总涉及金额？</span>
              </span>
              <Button
                type="button"
                variant="link"
                size="sm"
                class="h-auto px-0 py-0 text-caption"
                :disabled="handoffBusy"
                @click="askSalesAssistant"
              >
                带去销售助手问
                <ArrowUpRight aria-hidden="true" />
              </Button>
            </div>
          </template>

          <!-- TIER-1 REAL-TIME STRUCTURED RESULTS -->
          <template v-else>
            <div v-if="quickShowSkeleton" class="px-space-2">
              <LoadingSkeleton type="list" :rows="4" />
            </div>

            <ErrorState
              v-else-if="quickError"
              :title="quickError"
            >
              <template #action>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  @click="runQuickSearch(trimmedQuery, activeTab === 'activities' ? 'all' : activeTab)"
                >
                  重新加载
                </Button>
              </template>
            </ErrorState>

            <Empty
              v-else-if="!quickLoading && quickResponse !== null && flatQuickItems.length === 0"
            >
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <SearchX aria-hidden="true" />
                </EmptyMedia>
                <EmptyTitle>未找到与「{{ trimmedQuery }}」相关的单据</EmptyTitle>
                <EmptyDescription>
                  试试拼音首字母（如 yskj）、手机号尾号，或到历史跟进与销售助手中查找
                </EmptyDescription>
              </EmptyHeader>
              <EmptyContent class="flex-row flex-wrap justify-center gap-space-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  @click="switchToActivitiesTab"
                >
                  <Sparkles class="text-brand" aria-hidden="true" />
                  在跟进内容中搜「{{ trimmedQuery }}」
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  :disabled="handoffBusy"
                  @click="askSalesAssistant"
                >
                  去销售助手问「{{ trimmedQuery }}」
                  <ArrowUpRight aria-hidden="true" />
                </Button>
              </EmptyContent>
            </Empty>

            <div v-else class="space-y-space-4">
              <section
                v-for="(group, groupIdx) in visibleGroups"
                :key="group.entity_type"
              >
                <div class="mb-space-1 flex items-center justify-between px-space-2">
                  <span class="text-caption font-medium text-muted-foreground">
                    {{ group.label }}
                    <span class="ml-space-1 tabular-nums text-muted-foreground/80">{{ group.total }}</span>
                  </span>
                  <Button
                    v-if="activeTab === 'all' && group.total > group.items.length"
                    type="button"
                    variant="link"
                    size="sm"
                    class="h-auto px-0 py-0 text-caption"
                    @click="selectTab(group.entity_type)"
                  >
                    查看全部
                    <ArrowRight aria-hidden="true" />
                  </Button>
                </div>

                <CommandGroup class="space-y-space-1 p-0">
                  <GlobalSearchResultRow
                    v-for="(item, itemIdx) in group.items"
                    :key="`${quickResponse?.query ?? ''}:${item.entity_type}:${item.entity_id}`"
                    :option-id="`gs-opt-quick-${flatIndexFor(groupIdx, itemIdx)}`"
                    :item="item"
                    :active="activeIndex === flatIndexFor(groupIdx, itemIdx)"
                    @select="openQuickItem(item)"
                    @hover="activeIndex = flatIndexFor(groupIdx, itemIdx)"
                  />
                </CommandGroup>
              </section>

              <!-- Desktop Tier-1 bottom strip inviting Tier-2 follow-up search -->
              <div
                v-if="flatQuickItems.length > 0"
                class="flex items-center justify-between gap-space-2 rounded-lg border border-hairline bg-surface-inset px-space-3 py-space-2"
              >
                <span class="flex items-center gap-space-2 text-caption text-muted-foreground">
                  <Sparkles class="size-icon-xs shrink-0 text-brand" aria-hidden="true" />
                  <span>想找「{{ trimmedQuery }}」在历史跟进或会议纪要里聊过的话？</span>
                </span>
                <Button
                  type="button"
                  variant="link"
                  size="sm"
                  class="h-auto px-0 py-0 text-caption"
                  @click="switchToActivitiesTab"
                >
                  切到跟进内容
                  <ArrowRight aria-hidden="true" />
                </Button>
              </div>
            </div>
          </template>
        </CommandList>

        <!-- Desktop Footer Bar -->
        <div
          class="gs-footer flex shrink-0 items-center justify-between gap-space-3 border-t border-border bg-surface-inset px-space-4 py-space-2 text-caption text-muted-foreground"
        >
          <div class="flex items-center gap-space-3">
            <span class="inline-flex items-center gap-space-1">
              <Kbd>↑</Kbd><Kbd>↓</Kbd>
              切换
            </span>
            <template v-if="isZeroInput">
              <span class="inline-flex items-center gap-space-1">
                <Kbd>↵</Kbd>
                打开
              </span>
            </template>
            <template v-else>
              <span class="inline-flex items-center gap-space-1">
                <Kbd>Esc</Kbd>
                关闭
              </span>
            </template>
          </div>

          <div class="flex items-center gap-space-2">
            <span v-if="isZeroInput" class="text-caption text-muted-foreground">
              支持拼音首字母，如 <strong class="font-mono font-semibold text-foreground">yskj</strong>
            </span>
            <template v-else>
              <Button
                v-if="primaryAction.kind !== 'ask-assistant'"
                type="button"
                variant="ghost"
                size="sm"
                :disabled="handoffBusy"
                data-testid="gs-footer-assistant-btn"
                @click="askSalesAssistant"
              >
                去销售助手问
                <ArrowUpRight aria-hidden="true" />
              </Button>
              <Button
                type="button"
                variant="default"
                size="sm"
                :disabled="primaryAction.disabled"
                data-testid="gs-footer-primary-btn"
                @click="triggerPrimaryAction"
              >
                {{ primaryAction.label }}
                <span aria-hidden="true">↵</span>
              </Button>
            </template>
          </div>
        </div>
      </Command>
    </DialogContent>
  </Dialog>
</template>

<style lang="scss">
.crm-dialog-content.gs-dialog-content {
  max-height: min(82dvh, 660px);
}
</style>

<style scoped lang="scss">
.gs-input-bar:focus-within {
  box-shadow: inset 0 -2px 0 0 hsl(var(--ring) / 0.5);
}

.gs-input {
  appearance: none;
  border: 0;
  padding: 0;
  margin: 0;
  background: transparent;
  box-shadow: none;
  line-height: var(--line-height-body);

  &:focus,
  &:focus-visible {
    border: 0;
    outline: none;
    box-shadow: none;
  }
}

.gs-tabs-scroll {
  scrollbar-width: none;

  &::-webkit-scrollbar {
    display: none;
  }
}

.gs-tabs-divider {
  width: 1px;
  height: 18px;
  margin: 0 4px;
  background: hsl(var(--border));
  flex-shrink: 0;
}

.gs-tab-pill {
  transition:
    background-color var(--duration-base) var(--ease-standard),
    color var(--duration-base) var(--ease-standard),
    border-color var(--duration-base) var(--ease-standard);
}

.gs-recent-row {
  min-height: var(--control-h-lg);
  transition: background-color var(--duration-base) var(--ease-standard);
}

.gs-quick-page {
  transition:
    background-color var(--duration-base) var(--ease-standard),
    border-color var(--duration-base) var(--ease-standard);
}
</style>

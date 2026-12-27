<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import {
  ArrowRight,
  ArrowUpRight,
  Clock,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from 'lucide-vue-next'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { useMobileViewport } from '@/composables/useMobileViewport'
import GlobalSearchActivityRow from './GlobalSearchActivityRow.vue'
import GlobalSearchMobilePage from './GlobalSearchMobilePage.vue'
import GlobalSearchResultRow from './GlobalSearchResultRow.vue'
import { formatRelativeRecentTime } from './highlightText'
import {
  CATEGORY_TABS,
  TAB_CYCLE,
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
  isTier1ZeroHit,
  canTriggerPrimaryAction,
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
  recentAvatarTone,
} = session

const inputRef = ref<HTMLInputElement | null>(null)
const listContainerRef = ref<HTMLElement | null>(null)

function clearQueryAndFocus(): void {
  session.clearQuery()
  void nextTick(() => {
    inputRef.value?.focus()
  })
}

function scrollActiveIntoView(): void {
  void nextTick(() => {
    const activeEl = listContainerRef.value?.querySelector<HTMLElement>('[aria-selected="true"]')
    activeEl?.scrollIntoView({ block: 'nearest' })
  })
}

function handleKeydown(event: KeyboardEvent): void {
  if (isComposing.value || event.isComposing || event.keyCode === 229) return

  if (event.key === 'ArrowDown') {
    if (currentItemCount.value === 0) return
    event.preventDefault()
    activeIndex.value = (activeIndex.value + 1) % currentItemCount.value
    scrollActiveIntoView()
    return
  }

  if (event.key === 'ArrowUp') {
    if (currentItemCount.value === 0) return
    event.preventDefault()
    activeIndex.value = (activeIndex.value - 1 + currentItemCount.value) % currentItemCount.value
    scrollActiveIntoView()
    return
  }

  if (event.key === 'Tab') {
    event.preventDefault()
    const currentPos = TAB_CYCLE.indexOf(activeTab.value)
    const delta = event.shiftKey ? -1 : 1
    const nextPos = (currentPos + delta + TAB_CYCLE.length) % TAB_CYCLE.length
    const nextTab = TAB_CYCLE[nextPos]
    if (nextTab !== undefined) {
      if (nextTab === 'activities') {
        activeTab.value = 'activities'
        activeIndex.value = 0
      } else {
        selectTab(nextTab)
      }
    }
    return
  }

  if (event.key === 'Enter') {
    event.preventDefault()
    triggerPrimaryAction()
  }
}

watch(modalOpen, (open) => {
  if (open && !isMobile.value) {
    void nextTick(() => {
      inputRef.value?.focus()
      inputRef.value?.select()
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

      <div
        class="gs-shell flex min-h-0 flex-1 flex-col overflow-hidden"
        @keydown="handleKeydown"
      >
        <!-- Desktop Search Input Bar -->
        <div class="gs-input-bar flex shrink-0 items-center gap-space-2 border-b border-border px-space-4 py-space-3">
          <div class="flex min-w-0 flex-1 items-center gap-space-2">
            <Search class="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            <input
              ref="inputRef"
              v-model="query"
              type="text"
              autocomplete="off"
              spellcheck="false"
              class="gs-input min-w-0 flex-1 border-0 bg-transparent p-0 text-body text-foreground shadow-none ring-0 placeholder:text-muted-foreground focus:border-0 focus:shadow-none focus:outline-none focus:ring-0 focus-visible:outline-none"
              placeholder="搜索客户、联系人、手机号、合同号，或拼音首字母..."
              aria-label="全站搜索"
              @compositionstart="isComposing = true"
              @compositionend="isComposing = false"
            />
            <button
              v-if="query.length > 0"
              type="button"
              class="gs-clear-btn inline-flex shrink-0 items-center justify-center rounded-full text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              aria-label="清空搜索词"
              @click="clearQueryAndFocus"
            >
              <X class="size-3.5" aria-hidden="true" />
            </button>
          </div>

          <kbd
            class="gs-kbd inline-flex shrink-0 items-center rounded-sm border border-border bg-muted/60 px-space-2 py-0.5 font-mono text-caption text-muted-foreground"
          >
            Esc
          </kbd>
        </div>

        <!-- Category Tabs Bar (kept persistent across zero-input & typing to avoid layout shift, matching Mockup 3) -->
        <div
          class="gs-tabs-bar flex shrink-0 items-center justify-between gap-space-2 border-b border-border px-space-4 py-space-2"
          role="tablist"
          aria-label="搜索结果分类"
        >
          <div class="gs-tabs-scroll flex min-w-0 flex-1 items-center gap-space-1 overflow-x-auto">
            <button
              v-for="tab in CATEGORY_TABS"
              :key="tab.key"
              type="button"
              role="tab"
              :aria-selected="activeTab === tab.key"
              class="gs-tab-pill inline-flex shrink-0 items-center gap-1 rounded-pill px-space-3 py-space-1 text-caption font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              :class="
                activeTab === tab.key
                  ? 'bg-brand text-brand-foreground'
                  : 'text-muted-foreground hover:bg-accent hover:text-foreground'
              "
              @click="selectTab(tab.key)"
            >
              <span>{{ tab.label }}</span>
              <span
                v-if="tabCount(tab.key) !== null"
                class="tabular-nums"
                :class="activeTab === tab.key ? 'opacity-90' : 'text-muted-foreground/80'"
              >
                {{ tabCount(tab.key) }}
              </span>
            </button>
          </div>
          <div class="mx-space-1 h-4 w-px shrink-0 bg-border" aria-hidden="true" />

          <button
            type="button"
            role="tab"
            :aria-selected="isActivitiesTab"
            class="gs-tab-pill inline-flex shrink-0 items-center gap-1 rounded-pill border px-space-3 py-space-1 text-caption font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            :class="
              isActivitiesTab
                ? 'border-brand bg-brand text-brand-foreground'
                : 'border-brand/25 bg-brand/5 text-brand hover:bg-brand/10'
            "
            @click="selectTab('activities')"
          >
            <Sparkles class="size-3.5" aria-hidden="true" />
            <span>跟进内容</span>
            <span
              v-if="tabCount('activities') !== null"
              class="tabular-nums"
              :class="isActivitiesTab ? 'opacity-90' : 'text-brand/80'"
            >
              {{ tabCount('activities') }}
            </span>
          </button>
        </div>

        <!-- Scrollable Results / Zero-State Area -->
        <div
          ref="listContainerRef"
          class="gs-body min-h-0 flex-1 overflow-y-auto px-space-3 py-space-3"
          role="listbox"
          :aria-label="isZeroInput ? '最近看过与常用页面' : '搜索结果'"
        >
          <!-- ZERO-INPUT STATE -->
          <template v-if="isZeroInput">
            <section class="mb-space-4">
              <div class="mb-space-2 flex items-center justify-between px-space-2">
                <span class="text-caption font-medium text-muted-foreground">最近看过</span>
                <span class="text-caption text-muted-foreground/80">仅自己可见</span>
              </div>

              <div v-if="recentShowSkeleton" class="space-y-space-2 px-space-2">
                <Skeleton v-for="i in 3" :key="i" class="h-control-lg w-full rounded-lg" />
              </div>

              <div
                v-else-if="recentError"
                class="flex items-center justify-between rounded-lg border border-border bg-muted/40 px-space-3 py-space-3 text-caption text-muted-foreground"
              >
                <span>{{ recentError }}</span>
                <Button variant="ghost" size="sm" @click="loadRecentViewsOnOpen">
                  <RefreshCw class="mr-1 size-3.5" aria-hidden="true" />
                  重试
                </Button>
              </div>

              <div
                v-else-if="recentViews.length === 0"
                class="flex items-center gap-space-2 rounded-lg px-space-3 py-space-3 text-caption text-muted-foreground"
              >
                <Clock class="size-4 shrink-0 opacity-70" aria-hidden="true" />
                <span>你最近打开过的客户、商机、合同、发票会出现在这里</span>
              </div>

              <div v-else class="space-y-0.5">
                <button
                  v-for="(item, idx) in recentViews"
                  :key="`${item.entity_type}:${item.entity_id}`"
                  type="button"
                  role="option"
                  :aria-selected="activeIndex === idx"
                  class="gs-recent-row flex w-full items-center gap-space-3 rounded-lg px-space-3 py-space-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  :class="activeIndex === idx ? 'bg-brand/10' : 'hover:bg-accent/50'"
                  @click="openRecentItem(item)"
                  @mouseenter="activeIndex = idx"
                >
                  <span
                    class="gs-recent-avatar tone-surface flex shrink-0 items-center justify-center font-semibold select-none"
                    :class="item.entity_type === 'contact' ? 'rounded-full' : 'rounded-md'"
                    :data-tone="recentAvatarTone(item.entity_type)"
                    aria-hidden="true"
                  >
                    <template v-if="(item.entity_type === 'customer' || item.entity_type === 'contact') && item.monogram">
                      {{ item.monogram }}
                    </template>
                    <component :is="recentEntityIcon(item.entity_type)" v-else class="size-4" />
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
                    <Badge
                      v-if="item.badge"
                      variant="status"
                      :data-tone="item.badge.tone"
                    >
                      {{ item.badge.label }}
                    </Badge>
                    <span class="text-caption text-muted-foreground tabular-nums">
                      {{ formatRelativeRecentTime(item.viewed_at) }}
                    </span>
                  </span>
                </button>
              </div>
            </section>

            <!-- Quick Page Shortcuts (fixed 3 permission-filtered pages, vertical rows matching Mockup 3 Status A) -->
            <section v-if="quickPages.length > 0">
              <div class="mb-space-2 px-space-2 text-caption font-medium text-muted-foreground">
                常用页面直达
              </div>
              <div class="space-y-0.5">
                <button
                  v-for="(page, pageIdx) in quickPages"
                  :key="page.path"
                  type="button"
                  role="option"
                  :aria-selected="activeIndex === recentViews.length + pageIdx"
                  class="gs-quick-page flex w-full items-center justify-between gap-space-3 rounded-lg px-space-3 py-space-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  :class="activeIndex === recentViews.length + pageIdx ? 'bg-brand/10' : 'hover:bg-accent/50'"
                  @click="openQuickPage(page)"
                  @mouseenter="activeIndex = recentViews.length + pageIdx"
                >
                  <span class="flex min-w-0 items-center gap-space-3">
                    <span
                      class="gs-recent-avatar tone-surface flex shrink-0 items-center justify-center rounded-md"
                      data-tone="neutral"
                      aria-hidden="true"
                    >
                      <component :is="page.icon" class="size-4" />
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
                </button>
              </div>
            </section>
          </template>

          <!-- TIER-2 ON-DEMAND ACTIVITIES MODE -->
          <template v-else-if="isActivitiesTab">
            <div
              class="mb-space-3 flex flex-wrap items-center justify-between gap-space-2 rounded-md border border-border bg-muted/40 px-space-3 py-space-2 text-caption text-muted-foreground"
            >
              <span class="flex items-center gap-1.5">
                <Sparkles class="size-3.5 text-brand" aria-hidden="true" />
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

            <div v-if="activityShowSkeleton" class="space-y-space-2 px-space-2">
              <Skeleton v-for="i in 3" :key="i" class="h-control-lg w-full rounded-lg" />
            </div>

            <div
              v-else-if="activityError"
              class="flex flex-col items-center gap-space-3 py-space-8 text-center"
            >
              <p class="text-body text-muted-foreground">{{ activityError }}</p>
              <Button variant="outline" size="sm" @click="runActivitySearch()">
                <RefreshCw class="mr-1.5 size-3.5" aria-hidden="true" />
                重试
              </Button>
            </div>

            <div
              v-else-if="needsActivitySubmit || activityResponse === null"
              class="flex flex-col items-center gap-space-3 py-space-8 text-center"
            >
              <p class="text-body text-muted-foreground">
                在你有权查看的客户跟进记录与会议纪要中搜索「{{ trimmedQuery }}」
              </p>
              <Button size="sm" @click="runActivitySearch()">
                <Sparkles class="mr-1.5 size-3.5" aria-hidden="true" />
                按回车搜索跟进内容
              </Button>
            </div>

            <div
              v-else-if="activityItems.length === 0 && !activityLoading"
              class="flex flex-col items-center gap-space-3 py-space-8 text-center"
            >
              <p class="text-body text-muted-foreground">
                在你可见客户的跟进记录和会议纪要中，未找到与「{{ trimmedQuery }}」相关的内容
              </p>
              <Button size="sm" :disabled="handoffBusy" @click="askSalesAssistant">
                <Sparkles class="mr-1.5 size-3.5" aria-hidden="true" />
                去销售助手问「{{ trimmedQuery }}」
                <ArrowUpRight class="ml-1 size-3.5" aria-hidden="true" />
              </Button>
            </div>

            <div v-else class="space-y-space-2">
              <GlobalSearchActivityRow
                v-for="(item, idx) in activityItems"
                :key="item.activity_id"
                :item="item"
                :active="activeIndex === idx"
                @select="openActivityItem(item)"
                @hover="activeIndex = idx"
              />
            </div>

            <!-- Tier-2 Bottom Assistant Handoff Strip -->
            <div
              v-if="activityItems.length > 0"
              class="mt-space-4 flex items-center justify-between gap-space-2 rounded-lg border border-brand/20 bg-brand/5 px-space-3 py-space-2"
            >
              <span class="flex items-center gap-1.5 text-caption text-foreground">
                <Sparkles class="size-3.5 shrink-0 text-brand" aria-hidden="true" />
                <span>需要跨客户归纳结论或汇总涉及金额？</span>
              </span>
              <button
                type="button"
                class="inline-flex shrink-0 items-center gap-1 text-caption font-medium text-brand hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                :disabled="handoffBusy"
                @click="askSalesAssistant"
              >
                带去销售助手问
                <ArrowUpRight class="size-3.5" aria-hidden="true" />
              </button>
            </div>
          </template>

          <!-- TIER-1 REAL-TIME STRUCTURED RESULTS -->
          <template v-else>
            <div v-if="quickShowSkeleton" class="space-y-space-2 px-space-2">
              <Skeleton v-for="i in 4" :key="i" class="h-control-lg w-full rounded-lg" />
            </div>

            <div
              v-else-if="quickError"
              class="flex flex-col items-center gap-space-3 py-space-8 text-center"
            >
              <p class="text-body text-muted-foreground">{{ quickError }}</p>
              <Button
                variant="outline"
                size="sm"
                @click="runQuickSearch(trimmedQuery, activeTab === 'activities' ? 'all' : activeTab)"
              >
                <RefreshCw class="mr-1.5 size-3.5" aria-hidden="true" />
                重试
              </Button>
            </div>

            <div
              v-else-if="!quickLoading && quickResponse !== null && flatQuickItems.length === 0"
              class="flex flex-col items-center gap-space-3 py-space-8 text-center"
            >
              <p class="text-body font-medium text-foreground">
                未找到与「{{ trimmedQuery }}」相关的单据
              </p>
              <p class="text-caption text-muted-foreground">
                试试拼音首字母（如 yskj）、手机号尾号，或到历史跟进与销售助手中查找
              </p>
              <div class="mt-space-1 flex flex-wrap items-center justify-center gap-space-2">
                <Button variant="outline" size="sm" @click="switchToActivitiesTab">
                  <Sparkles class="mr-1.5 size-3.5 text-brand" aria-hidden="true" />
                  在跟进内容中搜「{{ trimmedQuery }}」↵
                </Button>
                <Button size="sm" :disabled="handoffBusy" @click="askSalesAssistant">
                  去销售助手问「{{ trimmedQuery }}」
                  <ArrowUpRight class="ml-1 size-3.5" aria-hidden="true" />
                </Button>
              </div>
            </div>

            <div v-else class="space-y-space-4">
              <section
                v-for="(group, groupIdx) in visibleGroups"
                :key="group.entity_type"
              >
                <div class="mb-space-1 flex items-center justify-between px-space-2">
                  <span class="text-caption font-medium text-muted-foreground">
                    {{ group.label }}
                    <span class="ml-1 tabular-nums text-muted-foreground/80">{{ group.total }}</span>
                  </span>
                  <button
                    v-if="activeTab === 'all' && group.total > group.items.length"
                    type="button"
                    class="inline-flex items-center gap-0.5 text-caption text-brand hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    @click="selectTab(group.entity_type)"
                  >
                    查看全部
                    <ArrowRight class="size-3" aria-hidden="true" />
                  </button>
                </div>

                <div class="space-y-0.5">
                  <GlobalSearchResultRow
                    v-for="(item, itemIdx) in group.items"
                    :key="`${item.entity_type}:${item.entity_id}`"
                    :item="item"
                    :active="activeIndex === flatIndexFor(groupIdx, itemIdx)"
                    @select="openQuickItem(item)"
                    @hover="activeIndex = flatIndexFor(groupIdx, itemIdx)"
                  />
                </div>
              </section>

              <!-- Desktop Tier-1 bottom strip inviting Tier-2 follow-up search -->
              <div
                v-if="flatQuickItems.length > 0"
                class="flex items-center justify-between gap-space-2 rounded-lg border border-border bg-muted/40 px-space-3 py-space-2"
              >
                <span class="flex items-center gap-1.5 text-caption text-muted-foreground">
                  <Sparkles class="size-3.5 shrink-0 text-brand" aria-hidden="true" />
                  <span>想找「{{ trimmedQuery }}」在历史跟进或会议纪要里聊过的话？</span>
                </span>
                <button
                  type="button"
                  class="inline-flex shrink-0 items-center gap-1 text-caption font-medium text-brand hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  @click="switchToActivitiesTab"
                >
                  切到跟进内容
                  <ArrowRight class="size-3.5" aria-hidden="true" />
                </button>
              </div>
            </div>
          </template>
        </div>

        <!-- Desktop Footer Bar -->
        <div
          class="gs-footer flex shrink-0 items-center justify-between gap-space-3 border-t border-border bg-muted/30 px-space-4 py-space-2 text-caption text-muted-foreground"
        >
          <div class="flex items-center gap-space-3">
            <span class="inline-flex items-center gap-1">
              <kbd class="gs-kbd-sm">↑</kbd><kbd class="gs-kbd-sm">↓</kbd>
              切换
            </span>
            <template v-if="isZeroInput">
              <span class="inline-flex items-center gap-1">
                <kbd class="gs-kbd-sm">↵</kbd>
                打开
              </span>
            </template>
            <template v-else>
              <span class="inline-flex items-center gap-1">
                <kbd class="gs-kbd-sm">Tab</kbd>
                切分类
              </span>
              <span class="inline-flex items-center gap-1">
                <kbd class="gs-kbd-sm">Esc</kbd>
                关闭
              </span>
            </template>
          </div>

          <div class="flex items-center gap-space-3">
            <span v-if="isZeroInput" class="text-caption text-muted-foreground">
              支持拼音首字母，如 <strong class="font-mono font-semibold text-foreground">yskj</strong>
            </span>
            <template v-else>
              <button
                type="button"
                class="inline-flex items-center gap-1 font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
                :class="
                  isTier1ZeroHit
                    ? 'rounded-pill bg-brand px-space-3 py-space-1 text-brand-foreground shadow-1 hover:bg-brand/90'
                    : 'text-foreground hover:text-brand'
                "
                :disabled="handoffBusy"
                data-testid="gs-footer-assistant-btn"
                @click="askSalesAssistant"
              >
                去销售助手问
                <ArrowUpRight class="size-3.5" aria-hidden="true" />
              </button>
              <button
                type="button"
                class="inline-flex items-center gap-1 rounded-md px-space-3 py-space-1 font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
                :class="
                  isTier1ZeroHit
                    ? 'border border-border bg-card text-foreground hover:bg-accent'
                    : 'bg-brand text-brand-foreground shadow-1 hover:bg-brand/90'
                "
                :disabled="!canTriggerPrimaryAction"
                data-testid="gs-footer-primary-btn"
                @click="triggerPrimaryAction"
              >
                <template v-if="isActivitiesTab && (needsActivitySubmit || activityResponse === null)">搜跟进内容</template>
                <template v-else-if="isActivitiesTab && activityItems.length > 0">打开客户时间线</template>
                <template v-else-if="isActivitiesTab">去销售助手问</template>
                <template v-else-if="isTier1ZeroHit">搜跟进内容</template>
                <template v-else>打开详情</template>
                <span aria-hidden="true">↵</span>
              </button>
            </template>
          </div>
        </div>
      </div>
    </DialogContent>
  </Dialog>
</template>

<style lang="scss">
.crm-dialog-content.gs-dialog-content {
  max-height: min(82dvh, 660px);
}
</style>

<style scoped lang="scss">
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

.gs-clear-btn {
  width: 24px;
  height: 24px;
  transition: background-color var(--duration-base) var(--ease-standard), color var(--duration-base) var(--ease-standard);
}

.gs-tabs-scroll {
  scrollbar-width: none;

  &::-webkit-scrollbar {
    display: none;
  }
}

.gs-tab-pill {
  transition: background-color var(--duration-base) var(--ease-standard), color var(--duration-base) var(--ease-standard), border-color var(--duration-base) var(--ease-standard);
}

.gs-recent-row {
  min-height: var(--control-h-lg);
  transition: background-color var(--duration-base) var(--ease-standard);
}

.gs-recent-avatar {
  width: 32px;
  height: 32px;
  font-size: var(--font-size-control-sm);
}

.gs-quick-page {
  transition: background-color var(--duration-base) var(--ease-standard), border-color var(--duration-base) var(--ease-standard);
}

.gs-kbd-sm {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  padding: 0 4px;
  border-radius: 4px;
  border: 1px solid hsl(var(--border));
  background: hsl(var(--card));
  font-family: var(--font-mono);
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
}
</style>

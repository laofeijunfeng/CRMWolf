<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import {
  ArrowRight,
  ArrowUpRight,
  ChevronRight,
  Clock,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import GlobalSearchMobileActivityCard from './GlobalSearchMobileActivityCard.vue'
import GlobalSearchMobileCard from './GlobalSearchMobileCard.vue'
import { formatRelativeRecentTime } from './highlightText'
import { CATEGORY_TABS, type GlobalSearchSession } from './useGlobalSearchSession'
const props = defineProps<{
  session: GlobalSearchSession
}>()

const inputRef = ref<HTMLInputElement | null>(null)
const tabsRef = ref<HTMLElement | null>(null)
const queryModel = computed<string>({
  get: () => props.session.query.value,
  set: (value: string) => {
    props.session.setQuery(value)
  },
})

function handleClear(): void {
  props.session.clearQuery()
  void nextTick(() => {
    inputRef.value?.focus()
  })
}

function handleFormSubmit(): void {
  if (props.session.isActivitiesTab.value) {
    void props.session.runActivitySearch()
    inputRef.value?.blur()
    return
  }
  if (props.session.flushQuickSearch()) {
    inputRef.value?.blur()
    return
  }
  if (props.session.isTier1ZeroHit.value) {
    props.session.switchToActivitiesTab()
    inputRef.value?.blur()
    return
  }
  inputRef.value?.blur()
}

function handleOverlayKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    event.preventDefault()
    props.session.closeModal()
  }
}

let previousBodyOverflow: string | null = null

function lockBodyScroll(locked: boolean): void {
  if (typeof document === 'undefined') return
  if (locked) {
    if (previousBodyOverflow === null) {
      previousBodyOverflow = document.body.style.overflow
      document.body.style.overflow = 'hidden'
    }
  } else if (previousBodyOverflow !== null) {
    // If handing off to an opening DetailSheet, let Reka's scroll lock own body overflow.
    if (!props.session.hasActiveSheet.value) {
      document.body.style.overflow = previousBodyOverflow
    }
    previousBodyOverflow = null
  }
}

function scrollActiveTabIntoView(): void {
  void nextTick(() => {
    const activeTabEl = tabsRef.value?.querySelector<HTMLElement>('[aria-selected="true"]')
    if (typeof activeTabEl?.scrollIntoView === 'function') {
      activeTabEl.scrollIntoView({ inline: 'nearest', block: 'nearest' })
    }
  })
}

watch(
  () => props.session.modalOpen.value,
  (open) => {
    lockBodyScroll(open)
    if (open) {
      void nextTick(() => {
        inputRef.value?.focus()
      })
      scrollActiveTabIntoView()
    }
  },
  { immediate: true },
)

watch(
  () => props.session.activeTab.value,
  () => {
    if (props.session.modalOpen.value) {
      scrollActiveTabIntoView()
    }
  },
)

onBeforeUnmount(() => {
  lockBodyScroll(false)
})
</script>

<template>
  <Teleport to="body">
    <Transition name="gs-mobile-page">
      <div
        v-if="session.modalOpen.value"
        role="dialog"
        aria-modal="true"
        aria-label="全站快捷搜索"
        class="gs-mobile-page"
        data-testid="mobile-global-search-page"
        @keydown="handleOverlayKeydown"
      >
        <!-- Sticky Native Mobile Search Header -->
        <header class="gs-mobile-header">
          <form class="gs-mobile-search-row" @submit.prevent="handleFormSubmit">
            <div class="gs-mobile-search-pill">
              <Search class="gs-mobile-search-icon" aria-hidden="true" />
              <input
                ref="inputRef"
                v-model="queryModel"
                type="search"
                enterkeyhint="search"
                autocomplete="off"
                autocapitalize="none"
                autocorrect="off"
                spellcheck="false"
                class="gs-mobile-search-input"
                placeholder="搜索客户、联系人、手机号、合同号..."
                aria-label="全站搜索"
                @compositionstart="session.setComposing(true)"
                @compositionend="session.setComposing(false)"
              />
              <button
                v-if="session.query.value.length > 0"
                type="button"
                class="gs-mobile-clear-btn"
                aria-label="清空搜索词"
                @click="handleClear"
              >
                <X class="size-3.5" aria-hidden="true" />
              </button>
            </div>

            <button
              type="button"
              class="gs-mobile-cancel-btn"
              @click="session.closeModal()"
            >
              取消
            </button>
          </form>

          <!-- Unified Horizontal Category Pill Strip (aligned with Mockup 4 & CRMWolf Mobile v2) -->
          <div
            ref="tabsRef"
            class="gs-mobile-tabs"
            role="tablist"
            aria-label="搜索结果分类"
          >
            <button
              v-for="tab in CATEGORY_TABS"
              :key="tab.key"
              type="button"
              role="tab"
              :aria-selected="session.activeTab.value === tab.key"
              class="gs-mobile-tab-pill"
              :class="
                session.activeTab.value === tab.key
                  ? 'gs-mobile-tab-pill--active'
                  : 'gs-mobile-tab-pill--idle'
              "
              @click="session.selectTab(tab.key)"
            >
              <span>{{ tab.label }}</span>
              <span
                v-if="session.tabCount(tab.key) !== null"
                class="gs-mobile-tab-count tabular-nums"
              >
                {{ session.tabCount(tab.key) }}
              </span>
            </button>

            <button
              type="button"
              role="tab"
              :aria-selected="session.isActivitiesTab.value"
              class="gs-mobile-tab-pill gs-mobile-tab-pill--activities"
              :class="
                session.isActivitiesTab.value
                  ? 'gs-mobile-tab-pill--activities-active'
                  : 'gs-mobile-tab-pill--activities-idle'
              "
              @click="session.selectTab('activities')"
            >
              <Sparkles class="size-3.5 shrink-0" aria-hidden="true" />
              <span>跟进内容</span>
              <span
                v-if="session.tabCount('activities') !== null"
                class="gs-mobile-tab-count tabular-nums"
              >
                {{ session.tabCount('activities') }}
              </span>
            </button>
          </div>
        </header>

        <!-- Scrollable Native Mobile Body -->
        <main
          class="gs-mobile-body"
          role="listbox"
          :aria-label="session.isZeroInput.value ? '最近看过与常用页面' : '搜索结果'"
        >
          <!-- ZERO-INPUT STATE: iOS Inset Grouped White Cards -->
          <template v-if="session.isZeroInput.value">
            <section class="gs-mobile-section">
              <div class="gs-mobile-section-head">
                <span>最近看过</span>
                <span class="gs-mobile-section-hint">仅自己可见</span>
              </div>

              <div v-if="session.recentShowSkeleton.value" class="space-y-space-2">
                <Skeleton v-for="i in 3" :key="i" class="h-control-lg w-full rounded-xl" />
              </div>

              <div v-else-if="session.recentError.value" class="gs-mobile-group-card gs-mobile-empty-row">
                <span class="text-caption text-muted-foreground">{{ session.recentError.value }}</span>
                <Button variant="ghost" size="sm" @click="session.loadRecentViewsOnOpen()">
                  <RefreshCw class="mr-1 size-3.5" aria-hidden="true" />
                  重试
                </Button>
              </div>

              <div
                v-else-if="session.recentViews.value.length === 0"
                class="gs-mobile-group-card gs-mobile-empty-row text-caption text-muted-foreground"
              >
                <Clock class="size-4 shrink-0 opacity-65" aria-hidden="true" />
                <span>最近打开的客户、商机、合同、发票会出现在这里</span>
              </div>

              <div v-else class="gs-mobile-group-card">
                <button
                  v-for="(item, idx) in session.recentViews.value"
                  :key="`${item.entity_type}:${item.entity_id}`"
                  type="button"
                  role="option"
                  aria-selected="false"
                  class="gs-mobile-group-row"
                  :class="idx > 0 ? 'gs-mobile-group-row--divided' : ''"
                  @click="session.openRecentItem(item)"
                >
                  <span
                    class="gs-mobile-row-avatar tone-surface flex shrink-0 items-center justify-center font-semibold select-none"
                    :class="item.entity_type === 'contact' ? 'rounded-full' : 'rounded-xl'"
                    :data-tone="session.recentAvatarTone(item.entity_type)"
                    aria-hidden="true"
                  >
                    <template v-if="(item.entity_type === 'customer' || item.entity_type === 'contact') && item.monogram">
                      {{ item.monogram }}
                    </template>
                    <component :is="session.recentEntityIcon(item.entity_type)" v-else class="size-4" />
                  </span>

                  <span class="min-w-0 flex-1">
                    <span class="block truncate text-body font-medium text-foreground">{{ item.title }}</span>
                    <span v-if="item.subtitle" class="mt-0.5 block truncate text-caption text-muted-foreground">{{ item.subtitle }}</span>
                  </span>

                  <span class="flex shrink-0 items-center gap-1 text-caption text-muted-foreground tabular-nums">
                    <span>{{ formatRelativeRecentTime(item.viewed_at) }}</span>
                    <ChevronRight class="size-4 opacity-45" aria-hidden="true" />
                  </span>
                </button>
              </div>
            </section>

            <section v-if="session.quickPages.value.length > 0" class="gs-mobile-section">
              <div class="gs-mobile-section-head">
                <span>常用页面直达</span>
              </div>

              <div class="gs-mobile-group-card">
                <button
                  v-for="(page, idx) in session.quickPages.value"
                  :key="page.path"
                  type="button"
                  role="option"
                  aria-selected="false"
                  class="gs-mobile-group-row"
                  :class="idx > 0 ? 'gs-mobile-group-row--divided' : ''"
                  @click="session.openQuickPage(page)"
                >
                  <span
                    class="gs-mobile-row-avatar tone-surface flex shrink-0 items-center justify-center rounded-xl"
                    data-tone="neutral"
                    aria-hidden="true"
                  >
                    <component :is="page.icon" class="size-4" />
                  </span>

                  <span class="min-w-0 flex-1 truncate text-body font-medium text-foreground">
                    {{ page.label }}
                  </span>

                  <span class="flex shrink-0 items-center gap-1.5">
                    <span
                      v-if="page.badge !== undefined"
                      class="tone-surface inline-flex shrink-0 items-center rounded-pill px-space-2 py-0.5 text-caption font-medium tabular-nums"
                      :data-tone="page.badgeTone"
                    >
                      {{ page.badge }}
                    </span>
                    <span v-else-if="page.hint" class="text-caption text-muted-foreground">
                      {{ page.hint }}
                    </span>
                    <ChevronRight class="size-4 text-muted-foreground opacity-45" aria-hidden="true" />
                  </span>
                </button>
              </div>
            </section>

            <p class="gs-mobile-pinyin-hint">支持拼音首字母检索，如 yskj</p>
          </template>

          <!-- TIER-2 ON-DEMAND ACTIVITIES MODE -->
          <template v-else-if="session.isActivitiesTab.value">
            <div class="gs-mobile-activity-scope">
              <Sparkles class="size-3.5 shrink-0 text-brand" aria-hidden="true" />
              <template v-if="session.activityResponse.value && !session.needsActivitySubmit.value">
                <span>
                  {{ session.activityResponse.value.mode_used === 'hybrid' ? '关键词 + 语义匹配' : '关键词匹配' }}
                  · {{ session.activityResponse.value.scope_label }}（{{ session.activityResponse.value.total }} 条命中）
                </span>
              </template>
              <span v-else>点击下方按钮或键盘搜索键触发跟进与会议纪要检索</span>
            </div>

            <div
              v-if="session.activityResponse.value?.degraded_reason && !session.needsActivitySubmit.value"
              class="tone-surface mb-space-3 rounded-xl px-space-3 py-space-2 text-caption"
              data-tone="warning"
            >
              {{ session.activityResponse.value.degraded_reason }}
            </div>

            <div v-if="session.activityShowSkeleton.value" class="space-y-space-2">
              <Skeleton v-for="i in 3" :key="i" class="h-control-lg w-full rounded-xl" />
            </div>

            <div v-else-if="session.activityError.value" class="gs-mobile-empty-card">
              <p class="text-body text-muted-foreground">{{ session.activityError.value }}</p>
              <Button variant="outline" size="sm" @click="session.runActivitySearch()">
                <RefreshCw class="mr-1.5 size-3.5" aria-hidden="true" />
                重试
              </Button>
            </div>

            <div
              v-else-if="session.needsActivitySubmit.value || session.activityResponse.value === null"
              class="gs-mobile-empty-card"
            >
              <p class="text-body text-muted-foreground">
                在可见客户的跟进记录与会议纪要中搜「{{ session.trimmedQuery.value }}」
              </p>
              <Button size="sm" @click="session.runActivitySearch()">
                <Sparkles class="mr-1.5 size-3.5" aria-hidden="true" />
                立即搜索跟进内容
              </Button>
            </div>

            <div
              v-else-if="session.activityItems.value.length === 0 && !session.activityLoading.value"
              class="gs-mobile-empty-card"
            >
              <p class="text-body text-muted-foreground">
                在可见客户的跟进记录和会议纪要中，未找到与「{{ session.trimmedQuery.value }}」相关的内容
              </p>
              <Button
                class="w-full"
                :disabled="session.handoffBusy.value"
                @click="session.askSalesAssistant()"
              >
                <Sparkles class="mr-1.5 size-4" aria-hidden="true" />
                去销售助手问「{{ session.trimmedQuery.value }}」
                <ArrowUpRight class="ml-1 size-4" aria-hidden="true" />
              </Button>
            </div>

            <div v-else class="space-y-space-2">
              <GlobalSearchMobileActivityCard
                v-for="item in session.activityItems.value"
                :key="item.activity_id"
                :item="item"
                @select="session.openActivityItem(item)"
              />

              <button
                v-if="session.activityItems.value.length > 0"
                type="button"
                class="gs-mobile-assistant-card"
                :disabled="session.handoffBusy.value"
                @click="session.askSalesAssistant()"
              >
                <span class="flex min-w-0 items-center gap-space-2 text-control-sm text-foreground">
                  <Sparkles class="size-4 shrink-0 text-brand" aria-hidden="true" />
                  <span class="truncate">需要跨客户归纳结论或汇总金额？</span>
                </span>
                <span class="inline-flex shrink-0 items-center gap-0.5 text-control-sm font-semibold text-brand">
                  问助手
                  <ArrowUpRight class="size-3.5" aria-hidden="true" />
                </span>
              </button>
            </div>
          </template>

          <!-- TIER-1 REAL-TIME GROUPED CARDS -->
          <template v-else>
            <div v-if="session.quickShowSkeleton.value" class="space-y-space-2">
              <Skeleton v-for="i in 4" :key="i" class="h-control-lg w-full rounded-xl" />
            </div>

            <div v-else-if="session.quickError.value" class="gs-mobile-empty-card">
              <p class="text-body text-muted-foreground">{{ session.quickError.value }}</p>
              <Button
                variant="outline"
                size="sm"
                @click="session.runQuickSearch(session.trimmedQuery.value, session.activeTab.value === 'activities' ? 'all' : session.activeTab.value)"
              >
                <RefreshCw class="mr-1.5 size-3.5" aria-hidden="true" />
                重试
              </Button>
            </div>

            <div
              v-else-if="
                !session.quickLoading.value &&
                session.quickResponse.value !== null &&
                session.flatQuickItems.value.length === 0
              "
              class="gs-mobile-empty-card"
            >
              <p class="text-body font-semibold text-foreground">
                未找到与「{{ session.trimmedQuery.value }}」相关的单据
              </p>
              <p class="text-caption text-muted-foreground">
                试试拼音首字母（如 yskj）、手机号尾号，或到历史跟进与销售助手中查找
              </p>
              <div class="mt-space-2 flex w-full flex-col gap-space-2">
                <Button
                  class="w-full"
                  :disabled="session.handoffBusy.value"
                  @click="session.askSalesAssistant()"
                >
                  去销售助手问「{{ session.trimmedQuery.value }}」
                  <ArrowUpRight class="ml-1 size-4" aria-hidden="true" />
                </Button>
                <Button
                  variant="outline"
                  class="w-full bg-card"
                  @click="session.switchToActivitiesTab()"
                >
                  <Sparkles class="mr-1.5 size-4 text-brand" aria-hidden="true" />
                  在跟进内容中搜「{{ session.trimmedQuery.value }}」
                </Button>
              </div>
            </div>

            <div v-else class="space-y-space-4">
              <section
                v-for="group in session.visibleGroups.value"
                :key="group.entity_type"
              >
                <div class="gs-mobile-section-head">
                  <span class="flex items-center gap-1.5">
                    <span>{{ group.label }}</span>
                    <span class="tabular-nums opacity-70">{{ group.total }}</span>
                  </span>
                  <button
                    v-if="session.activeTab.value === 'all' && group.total > group.items.length"
                    type="button"
                    class="gs-mobile-view-all-btn"
                    @click="session.selectTab(group.entity_type)"
                  >
                    查看全部
                    <ArrowRight class="size-3" aria-hidden="true" />
                  </button>
                </div>

                <div class="space-y-space-2">
                  <GlobalSearchMobileCard
                    v-for="item in group.items"
                    :key="`${item.entity_type}:${item.entity_id}`"
                    :item="item"
                    @select="session.openQuickItem(item)"
                  />
                </div>
              </section>
            </div>
          </template>
        </main>

        <!-- Floating Soft-Brand Bottom Follow-up Bar (aligned with Mockup 4) -->
        <div
          v-if="
            !session.isZeroInput.value &&
            !session.isActivitiesTab.value &&
            !session.quickLoading.value &&
            session.flatQuickItems.value.length > 0
          "
          class="gs-mobile-bottom-dock"
        >
          <button
            type="button"
            class="gs-mobile-bottom-bar"
            data-testid="mobile-gs-activities-bar"
            @click="session.switchToActivitiesTab()"
          >
            <span class="flex min-w-0 items-center gap-space-2">
              <Sparkles class="size-4 shrink-0 text-brand" aria-hidden="true" />
              <span class="truncate text-control-sm font-medium text-brand">
                搜「{{ session.trimmedQuery.value }}」在历史跟进里聊过的话
              </span>
            </span>
            <span class="inline-flex shrink-0 items-center gap-0.5 text-control-sm font-semibold text-brand">
              查看
              <ArrowRight class="size-3.5" aria-hidden="true" />
            </span>
          </button>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.gs-mobile-page {
  position: fixed;
  inset: 0;
  z-index: calc(var(--z-modal-elevated, 1200) + 1);
  display: flex;
  flex-direction: column;
  height: 100vh;
  height: 100dvh;
  background: hsl(var(--background));
  padding-top: var(--safe-top);
  overflow: hidden;
  overscroll-behavior: none;
  -webkit-tap-highlight-color: transparent;
}

.gs-mobile-header {
  flex-shrink: 0;
  background: hsl(var(--background));
  padding: $space-3 var(--mobile-page-x, #{$space-4}) $space-1;
}

.gs-mobile-search-row {
  display: flex;
  align-items: center;
  gap: $space-2;
}

.gs-mobile-search-pill {
  flex: 1;
  min-width: 0;
  height: var(--entry-record-h, 40px);
  display: flex;
  align-items: center;
  gap: $space-2;
  padding: 0 $space-2 0 $space-3;
  border-radius: var(--radius-pill);
  background: hsl(var(--card));
  border: 1.5px solid hsl(var(--border) / 0.85);
  box-shadow: var(--mobile-card-shadow, var(--shadow-1));
  transition: border-color var(--duration-base) var(--ease-standard);

  &:focus-within {
    border-color: hsl(var(--brand));
  }
}

.gs-mobile-search-icon {
  width: 16px;
  height: 16px;
  flex-shrink: 0;
  color: hsl(var(--muted-foreground));
}

.gs-mobile-search-input {
  flex: 1;
  min-width: 0;
  min-height: 0;
  height: 100%;
  appearance: none;
  border: 0;
  padding: 0;
  margin: 0;
  background: transparent;
  box-shadow: none;
  color: hsl(var(--foreground));
  font-size: var(--font-size-body-strong);
  line-height: var(--line-height-body);

  &::placeholder {
    color: hsl(var(--muted-foreground));
    font-size: var(--font-size-body);
  }

  &:focus,
  &:focus-visible {
    border: 0;
    outline: none;
    box-shadow: none;
  }

  &::-webkit-search-cancel-button,
  &::-webkit-search-decoration {
    -webkit-appearance: none;
    appearance: none;
  }
}

.gs-mobile-clear-btn {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  min-width: 22px;
  min-height: 22px;
  padding: 0;
  flex-shrink: 0;
  border-radius: var(--radius-pill);
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));
  touch-action: manipulation;
  user-select: none;

  &::after {
    content: '';
    position: absolute;
    inset: -9px;
  }

  &:active {
    transform: scale(var(--press-scale));
  }
}

.gs-mobile-cancel-btn {
  flex-shrink: 0;
  min-width: 0;
  min-height: var(--entry-record-h, 40px);
  padding: 0 $space-1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: var(--font-size-body);
  font-weight: 500;
  white-space: nowrap;
  color: hsl(var(--brand));
  touch-action: manipulation;
  user-select: none;

  &:active {
    opacity: 0.7;
  }
}

.gs-mobile-tabs {
  display: flex;
  align-items: center;
  gap: $space-2;
  margin: $space-3 calc(-1 * var(--mobile-page-x, #{$space-4})) 0;
  padding: 2px var(--mobile-page-x, #{$space-4}) $space-2;
  overflow-x: auto;
  overflow-y: hidden;
  overscroll-behavior-x: contain;
  scrollbar-width: none;

  &::-webkit-scrollbar {
    display: none;
  }
}

.gs-mobile-tab-pill {
  position: relative;
  flex-shrink: 0;
  height: 34px;
  min-height: 34px;
  min-width: 0;
  padding: 0 $space-3;
  border: 1px solid transparent;
  border-radius: var(--radius-pill);
  scroll-margin-inline: var(--mobile-page-x, #{$space-4});
  display: inline-flex;
  align-items: center;
  gap: var(--control-gap-sm, 4px);
  font-size: var(--font-size-control-sm);
  font-weight: 500;
  white-space: nowrap;
  touch-action: manipulation;
  user-select: none;
  transition:
    background-color var(--duration-base) var(--ease-standard),
    color var(--duration-base) var(--ease-standard),
    transform var(--duration-base) var(--ease-standard);

  &::after {
    content: '';
    position: absolute;
    inset: -5px 0;
  }

  &:active {
    transform: scale(var(--press-scale));
  }
}

.gs-mobile-tab-pill--active {
  background: hsl(var(--primary));
  color: hsl(var(--primary-foreground));
  font-weight: 600;
  box-shadow: var(--shadow-2);
}

.gs-mobile-tab-pill--idle {
  background: hsl(var(--card));
  color: hsl(var(--foreground));
  border-color: var(--hairline);
  box-shadow: var(--shadow-1);
}

.gs-mobile-tab-pill--activities-active {
  background: hsl(var(--brand));
  color: hsl(var(--brand-foreground));
  font-weight: 600;
  box-shadow: var(--shadow-2);
}

.gs-mobile-tab-pill--activities-idle {
  background: color-mix(in srgb, hsl(var(--brand)) 10%, hsl(var(--card)));
  color: hsl(var(--brand));
  border-color: hsl(var(--brand) / 0.16);
  box-shadow: var(--shadow-1);
}

.gs-mobile-tab-count {
  opacity: 0.75;
}

.gs-mobile-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior-y: contain;
  padding: $space-2 var(--mobile-page-x, #{$space-4}) $space-6;
}

.gs-mobile-section + .gs-mobile-section {
  margin-top: $space-4;
}

.gs-mobile-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 $space-1 $space-2;
  font-size: var(--font-size-caption);
  font-weight: 500;
  color: hsl(var(--muted-foreground));
}

.gs-mobile-section-hint {
  opacity: 0.75;
}

.gs-mobile-view-all-btn {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 2px;
  min-height: 24px;
  min-width: 0;
  padding: 0 $space-1;
  font-size: var(--font-size-caption);
  font-weight: 500;
  color: hsl(var(--brand));
  touch-action: manipulation;
  user-select: none;

  &::after {
    content: '';
    position: absolute;
    inset: -10px -6px;
  }
}

.gs-mobile-group-card {
  border-radius: var(--mobile-card-radius, var(--radius-xl));
  border: 1px solid var(--hairline);
  background: hsl(var(--card));
  box-shadow: var(--mobile-card-shadow, var(--shadow-1));
  overflow: hidden;
}

.gs-mobile-empty-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-2;
  padding: $space-3 $space-4;
}

.gs-mobile-group-row {
  position: relative;
  width: 100%;
  min-width: 0;
  min-height: 56px;
  display: flex;
  align-items: center;
  gap: $space-3;
  padding: $space-3 $space-4;
  text-align: left;
  touch-action: manipulation;
  user-select: none;
  transition: background-color var(--duration-base) var(--ease-standard);

  &:active {
    background: hsl(var(--accent));
  }
}

.gs-mobile-group-row--divided::before {
  content: '';
  position: absolute;
  top: 0;
  left: 64px;
  right: $space-4;
  height: 1px;
  background: var(--hairline);
}

.gs-mobile-row-avatar {
  width: 36px;
  height: 36px;
  font-size: var(--font-size-body);
}

.gs-mobile-pinyin-hint {
  margin: $space-4 0 0;
  text-align: center;
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
  opacity: 0.75;
}

.gs-mobile-activity-scope {
  display: flex;
  align-items: center;
  gap: $space-2;
  margin-bottom: $space-3;
  padding: $space-2 $space-3;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-md);
  background: hsl(var(--card));
  box-shadow: var(--mobile-card-shadow, var(--shadow-1));
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
}

.gs-mobile-empty-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: $space-2;
  padding: $space-6 $space-4;
  border-radius: var(--mobile-card-radius, var(--radius-xl));
  border: 1px solid var(--hairline);
  background: hsl(var(--card));
  box-shadow: var(--mobile-card-shadow, var(--shadow-1));
  text-align: center;
}

.gs-mobile-assistant-card {
  width: 100%;
  min-width: 0;
  min-height: var(--touch-target, 44px);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-2;
  padding: $space-3 $space-4;
  border: 1px solid hsl(var(--brand) / 0.16);
  border-radius: var(--mobile-panel-radius, var(--radius-lg));
  background: color-mix(in srgb, hsl(var(--brand)) 10%, hsl(var(--card)));
  touch-action: manipulation;
  user-select: none;

  &:active {
    transform: scale(var(--press-scale));
  }
}

.gs-mobile-bottom-dock {
  flex-shrink: 0;
  padding: $space-2 var(--mobile-page-x, #{$space-4}) calc(#{$space-3} + var(--safe-bottom));
  background: linear-gradient(
    to bottom,
    hsl(var(--background) / 0) 0%,
    hsl(var(--background) / 0.92) 24%,
    hsl(var(--background)) 100%
  );
}

.gs-mobile-bottom-bar {
  width: 100%;
  min-width: 0;
  min-height: var(--touch-target, 44px);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-2;
  padding: 0 $space-4;
  border: 1px solid hsl(var(--brand) / 0.18);
  border-radius: var(--mobile-panel-radius, var(--radius-lg));
  background: color-mix(in srgb, hsl(var(--brand)) 11%, hsl(var(--card)));
  box-shadow: var(--mobile-card-shadow, var(--shadow-1));
  touch-action: manipulation;
  user-select: none;
  transition: transform var(--duration-base) var(--ease-standard);

  &:active {
    transform: scale(var(--press-scale));
  }
}

.gs-mobile-page-enter-active,
.gs-mobile-page-leave-active {
  transition:
    opacity var(--duration-overlay) var(--ease-standard),
    transform var(--duration-overlay) var(--ease-standard);
}

.gs-mobile-page-leave-active {
  pointer-events: none;
}

.gs-mobile-page-enter-from,
.gs-mobile-page-leave-to {
  opacity: 0;
  transform: translateY(12px);
}
</style>

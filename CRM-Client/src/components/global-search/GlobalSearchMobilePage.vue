<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import {
  ArrowRight,
  ArrowUpRight,
  ChevronRight,
  Clock,
  Search,
  SearchX,
  Sparkles,
  X,
} from 'lucide-vue-next'
import {
  ErrorState,
  LoadingSkeleton,
  MobileMonogram,
  StatusBadge,
} from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '@/components/ui/empty'
import GlobalSearchMobileActivityCard from './GlobalSearchMobileActivityCard.vue'
import GlobalSearchMobileCard from './GlobalSearchMobileCard.vue'
import { formatRelativeRecentTime } from './highlightText'
import {
  CATEGORY_TABS,
  resolveSearchBadgeProps,
  type GlobalSearchSession,
} from './useGlobalSearchSession'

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

function handleOpenChange(open: boolean): void {
  if (!open) {
    props.session.closeModal()
  }
}

function blurThen(action: () => void): void {
  inputRef.value?.blur()
  action()
}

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
</script>

<template>
  <Dialog :open="session.modalOpen.value" @update:open="handleOpenChange">
    <DialogContent
      size="full"
      :elevated="true"
      :hide-close="true"
      class="gs-mobile-dialog-content flex flex-col gap-0 overflow-hidden bg-background p-0"
    >
      <DialogTitle class="sr-only">全站快捷搜索</DialogTitle>
      <DialogDescription class="sr-only">
        搜索客户、联系人、商机、合同、发票以及客户跟进记录
      </DialogDescription>

      <div
        class="gs-mobile-page"
        data-testid="mobile-global-search-page"
      >
        <!-- Sticky Native Mobile Search Header -->
        <header class="gs-mobile-header">
          <form class="gs-mobile-search-row" @submit.prevent="handleFormSubmit">
            <div class="gs-mobile-search-pill h-touch-target">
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
                placeholder="搜索客户、联系人、手机号、合同号…"
                aria-label="全站搜索"
                @compositionstart="session.setComposing(true)"
                @compositionend="session.setComposing(false)"
              />
              <button
                v-if="session.query.value.length > 0"
                type="button"
                class="gs-mobile-clear-btn h-touch-target min-w-touch-target"
                aria-label="清空搜索词"
                @click="handleClear"
              >
                <span class="gs-mobile-clear-badge" aria-hidden="true">
                  <X class="size-icon-xs" />
                </span>
              </button>
            </div>

            <button
              type="button"
              class="gs-mobile-cancel-btn h-touch-target min-w-touch-target"
              @click="session.closeModal()"
            >
              取消
            </button>
          </form>

          <!-- Unified Horizontal Category Pill Strip -->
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
              class="gs-mobile-tab-pill h-touch-target"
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
              class="gs-mobile-tab-pill gs-mobile-tab-pill--activities h-touch-target"
              :class="
                session.isActivitiesTab.value
                  ? 'gs-mobile-tab-pill--activities-active'
                  : 'gs-mobile-tab-pill--activities-idle'
              "
              @click="session.selectTab('activities')"
            >
              <Sparkles class="size-icon-xs shrink-0" aria-hidden="true" />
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
        <div
          class="gs-mobile-body"
          :aria-label="session.isZeroInput.value ? '最近看过与常用页面' : '搜索结果'"
        >
          <!-- ZERO-INPUT STATE: iOS Inset Grouped White Cards -->
          <template v-if="session.isZeroInput.value">
            <section class="gs-mobile-section">
              <div class="gs-mobile-section-head">
                <span>最近看过</span>
                <span class="gs-mobile-section-hint">仅自己可见</span>
              </div>

              <div v-if="session.recentShowSkeleton.value">
                <LoadingSkeleton type="list" :rows="3" />
              </div>

              <div v-else-if="session.recentError.value" class="gs-mobile-group-card">
                <ErrorState
                  :title="session.recentError.value"
                  class="min-h-0 py-space-4"
                >
                  <template #action>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      @click="session.loadRecentViewsOnOpen()"
                    >
                      重新加载
                    </Button>
                  </template>
                </ErrorState>
              </div>

              <div v-else-if="session.recentViews.value.length === 0" class="gs-mobile-group-card">
                <Empty density="compact">
                  <EmptyHeader>
                    <EmptyMedia variant="icon">
                      <Clock aria-hidden="true" />
                    </EmptyMedia>
                    <EmptyDescription>
                      最近打开的客户、商机、合同、发票会出现在这里
                    </EmptyDescription>
                  </EmptyHeader>
                </Empty>
              </div>

              <div v-else class="gs-mobile-group-card" role="listbox" aria-label="最近看过">
                <button
                  v-for="(item, idx) in session.recentViews.value"
                  :key="`${item.entity_type}:${item.entity_id}`"
                  type="button"
                  role="option"
                  aria-selected="false"
                  class="gs-mobile-group-row"
                  :class="idx > 0 ? 'gs-mobile-group-row--divided' : ''"
                  @click="blurThen(() => session.openRecentItem(item))"
                >
                  <MobileMonogram
                    v-if="item.entity_type === 'customer' || item.entity_type === 'contact'"
                    :name="item.title"
                    tone="neutral"
                  />
                  <span
                    v-else
                    class="gs-mobile-row-icon flex shrink-0 items-center justify-center bg-surface-inset text-muted-foreground select-none"
                    aria-hidden="true"
                  >
                    <component :is="session.recentEntityIcon(item.entity_type)" class="size-icon-lg" />
                  </span>

                  <span class="min-w-0 flex-1">
                    <span class="block truncate text-body font-medium text-foreground">{{ item.title }}</span>
                    <span v-if="item.subtitle" class="mt-0.5 block truncate text-caption text-muted-foreground">{{ item.subtitle }}</span>
                  </span>

                  <span class="flex shrink-0 items-center gap-space-1 text-caption text-muted-foreground tabular-nums">
                    <StatusBadge
                      v-if="item.badge"
                      v-bind="resolveSearchBadgeProps(item.badge)"
                      size="small"
                    />
                    <span>{{ formatRelativeRecentTime(item.viewed_at) }}</span>
                    <ChevronRight class="size-icon-sm opacity-50" aria-hidden="true" />
                  </span>
                </button>
              </div>
            </section>

            <section v-if="session.quickPages.value.length > 0" class="gs-mobile-section">
              <div class="gs-mobile-section-head">
                <span>常用页面直达</span>
              </div>

              <div class="gs-mobile-group-card" role="listbox" aria-label="常用页面直达">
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
                    class="gs-mobile-row-icon flex shrink-0 items-center justify-center bg-surface-inset text-muted-foreground select-none"
                    aria-hidden="true"
                  >
                    <component :is="page.icon" class="size-icon-lg" />
                  </span>

                  <span class="min-w-0 flex-1 truncate text-body font-medium text-foreground">
                    {{ page.label }}
                  </span>

                  <span class="flex shrink-0 items-center gap-space-2">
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
                    <ChevronRight class="size-icon-sm text-muted-foreground opacity-50" aria-hidden="true" />
                  </span>
                </button>
              </div>
            </section>

            <p class="gs-mobile-pinyin-hint">支持拼音首字母检索，如 yskj</p>
          </template>

          <!-- TIER-2 ON-DEMAND ACTIVITIES MODE -->
          <template v-else-if="session.isActivitiesTab.value">
            <div class="gs-mobile-activity-scope">
              <Sparkles class="size-icon-xs shrink-0 text-brand" aria-hidden="true" />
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

            <div v-if="session.activityShowSkeleton.value">
              <LoadingSkeleton type="list" :rows="3" />
            </div>

            <div v-else-if="session.activityError.value" class="gs-mobile-state-card">
              <ErrorState
                :title="session.activityError.value"
              >
                <template #action>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    @click="session.runActivitySearch()"
                  >
                    重新加载
                  </Button>
                </template>
              </ErrorState>
            </div>

            <div
              v-else-if="session.needsActivitySubmit.value || session.activityResponse.value === null"
              class="gs-mobile-state-card"
            >
              <Empty>
                <EmptyHeader>
                  <EmptyMedia variant="icon">
                    <Sparkles aria-hidden="true" />
                  </EmptyMedia>
                  <EmptyTitle>搜索跟进记录与会议纪要</EmptyTitle>
                  <EmptyDescription>
                    在可见客户的跟进记录与会议纪要中搜「{{ session.trimmedQuery.value }}」
                  </EmptyDescription>
                </EmptyHeader>
                <EmptyContent class="w-full">
                  <Button
                    type="button"
                    class="w-full"
                    @click="session.runActivitySearch()"
                  >
                    <Sparkles aria-hidden="true" />
                    立即搜索跟进内容
                  </Button>
                </EmptyContent>
              </Empty>
            </div>

            <div
              v-else-if="session.activityItems.value.length === 0 && !session.activityLoading.value"
              class="gs-mobile-state-card"
            >
              <Empty>
                <EmptyHeader>
                  <EmptyMedia variant="icon">
                    <SearchX aria-hidden="true" />
                  </EmptyMedia>
                  <EmptyTitle>未找到相关跟进内容</EmptyTitle>
                  <EmptyDescription>
                    在可见客户的跟进记录和会议纪要中，未找到与「{{ session.trimmedQuery.value }}」相关的内容
                  </EmptyDescription>
                </EmptyHeader>
                <EmptyContent class="w-full">
                  <Button
                    type="button"
                    class="w-full"
                    :disabled="session.handoffBusy.value"
                    @click="session.askSalesAssistant()"
                  >
                    <Sparkles aria-hidden="true" />
                    去销售助手问「{{ session.trimmedQuery.value }}」
                    <ArrowUpRight aria-hidden="true" />
                  </Button>
                </EmptyContent>
              </Empty>
            </div>

            <div v-else class="space-y-space-2">
              <div class="space-y-space-2" role="listbox" aria-label="跟进内容结果">
                <GlobalSearchMobileActivityCard
                  v-for="item in session.activityItems.value"
                  :key="item.activity_id"
                  :item="item"
                  @select="blurThen(() => session.openActivityItem(item))"
                />
              </div>
              <button
                v-if="session.activityItems.value.length > 0"
                type="button"
                class="gs-mobile-assistant-card tone-surface"
                data-tone="brand"
                :disabled="session.handoffBusy.value"
                @click="session.askSalesAssistant()"
              >
                <span class="flex min-w-0 items-center gap-space-2 text-body text-foreground">
                  <Sparkles class="size-icon-sm shrink-0 text-brand" aria-hidden="true" />
                  <span class="truncate">需要跨客户归纳结论或汇总金额？</span>
                </span>
                <span class="inline-flex shrink-0 items-center gap-space-1 text-body font-semibold text-brand">
                  问助手
                  <ArrowUpRight class="size-icon-xs" aria-hidden="true" />
                </span>
              </button>
            </div>
          </template>

          <!-- TIER-1 REAL-TIME GROUPED CARDS -->
          <template v-else>
            <div v-if="session.quickShowSkeleton.value">
              <LoadingSkeleton type="list" :rows="4" />
            </div>

            <div v-else-if="session.quickError.value" class="gs-mobile-state-card">
              <ErrorState
                :title="session.quickError.value"
              >
                <template #action>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    @click="session.runQuickSearch(session.trimmedQuery.value, session.activeTab.value === 'activities' ? 'all' : session.activeTab.value)"
                  >
                    重新加载
                  </Button>
                </template>
              </ErrorState>
            </div>

            <div
              v-else-if="
                !session.quickLoading.value &&
                session.quickResponse.value !== null &&
                session.flatQuickItems.value.length === 0
              "
              class="gs-mobile-state-card"
            >
              <Empty>
                <EmptyHeader>
                  <EmptyMedia variant="icon">
                    <SearchX aria-hidden="true" />
                  </EmptyMedia>
                  <EmptyTitle>未找到与「{{ session.trimmedQuery.value }}」相关的单据</EmptyTitle>
                  <EmptyDescription>
                    试试拼音首字母（如 yskj）、手机号尾号，或到历史跟进与销售助手中查找
                  </EmptyDescription>
                </EmptyHeader>
                <EmptyContent class="w-full gap-space-2">
                  <Button
                    type="button"
                    class="w-full"
                    @click="session.switchToActivitiesTab()"
                  >
                    <Sparkles aria-hidden="true" />
                    在跟进内容中搜「{{ session.trimmedQuery.value }}」
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    class="w-full bg-card"
                    :disabled="session.handoffBusy.value"
                    @click="session.askSalesAssistant()"
                  >
                    去销售助手问「{{ session.trimmedQuery.value }}」
                    <ArrowUpRight aria-hidden="true" />
                  </Button>
                </EmptyContent>
              </Empty>
            </div>

            <div v-else class="space-y-space-4">
              <section
                v-for="group in session.visibleGroups.value"
                :key="group.entity_type"
              >
                <div class="gs-mobile-section-head">
                  <span class="flex items-center gap-space-1">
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
                    <ArrowRight class="size-icon-xs" aria-hidden="true" />
                  </button>
                </div>

                <div class="space-y-space-2" role="listbox" :aria-label="group.label">
                  <GlobalSearchMobileCard
                    v-for="item in group.items"
                    :key="`${item.entity_type}:${item.entity_id}`"
                    :item="item"
                    @select="blurThen(() => session.openQuickItem(item))"
                  />
                </div>
              </section>
            </div>
          </template>
        </div>

        <!-- Floating Bottom Follow-up Bar -->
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
            class="gs-mobile-bottom-bar tone-surface"
            data-tone="brand"
            data-testid="mobile-gs-activities-bar"
            @click="session.switchToActivitiesTab()"
          >
            <span class="flex min-w-0 items-center gap-space-2">
              <Sparkles class="size-icon-sm shrink-0 text-brand" aria-hidden="true" />
              <span class="truncate text-body font-medium text-tone-brand">
                搜「{{ session.trimmedQuery.value }}」在历史跟进里聊过的话
              </span>
            </span>
            <span class="inline-flex shrink-0 items-center gap-space-1 text-body font-semibold text-brand">
              查看
              <ArrowRight class="size-icon-xs" aria-hidden="true" />
            </span>
          </button>
        </div>
      </div>
    </DialogContent>
  </Dialog>
</template>

<style lang="scss">
@media (max-width: 767px) {
  .crm-dialog-content.gs-mobile-dialog-content {
    padding: 0 !important;
    border: 0 !important;
    overflow: hidden !important;
  }
}
</style>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.gs-mobile-page {
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100dvh;
  background: hsl(var(--background));
  overflow: hidden;
  overscroll-behavior: none;
  -webkit-tap-highlight-color: transparent;
}

.gs-mobile-header {
  flex-shrink: 0;
  min-height: calc(56px + var(--safe-top));
  background: hsl(var(--background));
  padding: calc(#{$space-2} + var(--safe-top)) var(--mobile-page-x, #{$space-4}) $space-1;
}

.gs-mobile-search-row {
  display: flex;
  align-items: center;
  gap: $space-2;
}

.gs-mobile-search-pill {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: $space-2;
  padding: 0 $space-1 0 $space-3;
  border-radius: var(--radius-pill);
  background: hsl(var(--card));
  border: 1px solid hsl(var(--border));
  box-shadow: var(--mobile-card-shadow, var(--shadow-1));
  transition: border-color var(--duration-base) var(--ease-standard);

  &:focus-within {
    border-color: hsl(var(--brand));
  }
}

.gs-mobile-search-icon {
  width: var(--icon-sm);
  height: var(--icon-sm);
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
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  flex-shrink: 0;
  background: transparent;
  touch-action: manipulation;
  user-select: none;

  &:active {
    transform: scale(var(--press-scale));
  }
}

.gs-mobile-clear-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: var(--radius-pill);
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));
}

.gs-mobile-cancel-btn {
  flex-shrink: 0;
  padding: 0 $space-2;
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
  margin: $space-2 calc(-1 * var(--mobile-page-x, #{$space-4})) 0;
  padding: $space-1 var(--mobile-page-x, #{$space-4}) $space-2;
  overflow-x: auto;
  overflow-y: hidden;
  overscroll-behavior-x: contain;
  scrollbar-width: none;

  &::-webkit-scrollbar {
    display: none;
  }
}

.gs-mobile-tab-pill {
  flex-shrink: 0;
  min-width: var(--touch-target);
  padding: 0 $space-3;
  border: 1px solid transparent;
  border-radius: var(--radius-pill);
  scroll-margin-inline: var(--mobile-page-x, #{$space-4});
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--control-gap-sm, 4px);
  font-size: var(--font-size-body);
  font-weight: 500;
  white-space: nowrap;
  touch-action: manipulation;
  user-select: none;
  transition:
    background-color var(--duration-base) var(--ease-standard),
    color var(--duration-base) var(--ease-standard),
    transform var(--duration-base) var(--ease-standard);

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
  background: hsl(var(--primary));
  color: hsl(var(--primary-foreground));
  font-weight: 600;
  box-shadow: var(--shadow-2);
}

.gs-mobile-tab-pill--activities-idle {
  background: color-mix(in srgb, hsl(var(--brand)) 12%, hsl(var(--card)));
  color: color-mix(in srgb, hsl(var(--brand)) var(--status-fg-mix), hsl(var(--foreground)));
  border-color: hsl(var(--brand) / 0.2);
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
  padding: $space-2 var(--mobile-page-x, #{$space-4}) calc(#{$space-6} + var(--safe-bottom));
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
  display: inline-flex;
  align-items: center;
  gap: var(--control-gap-sm, 4px);
  min-height: var(--touch-target);
  min-width: var(--touch-target);
  padding: 0 $space-2;
  font-size: var(--font-size-caption);
  font-weight: 500;
  color: hsl(var(--brand));
  touch-action: manipulation;
  user-select: none;
}

.gs-mobile-group-card,
.gs-mobile-state-card {
  border-radius: var(--mobile-card-radius, var(--radius-xl));
  border: 1px solid var(--hairline);
  background: hsl(var(--card));
  box-shadow: var(--mobile-card-shadow, var(--shadow-1));
  overflow: hidden;
}

.gs-mobile-group-row {
  position: relative;
  width: 100%;
  min-width: 0;
  min-height: 60px;
  display: flex;
  align-items: center;
  gap: $space-3;
  padding: $space-3 $space-4;
  text-align: left;
  touch-action: manipulation;
  user-select: none;
  transition: background-color var(--duration-base) var(--ease-standard);

  &:active {
    background: var(--wash-hover);
  }
}

.gs-mobile-group-row--divided::before {
  content: '';
  position: absolute;
  top: 0;
  left: 72px;
  right: $space-4;
  height: 1px;
  background: var(--hairline);
}

.gs-mobile-row-icon {
  width: var(--mobile-avatar-size, 44px);
  height: var(--mobile-avatar-size, 44px);
  border-radius: 13px;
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
  border-radius: var(--mobile-card-radius, var(--radius-xl));
  background: hsl(var(--card));
  box-shadow: var(--mobile-card-shadow, var(--shadow-1));
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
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
  border: 1px solid hsl(var(--brand) / 0.2);
  border-radius: var(--mobile-card-radius, var(--radius-xl));
  box-shadow: var(--mobile-card-shadow, var(--shadow-1));
  touch-action: manipulation;
  user-select: none;
  transition: transform var(--duration-base) var(--ease-standard);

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
  border: 1px solid hsl(var(--brand) / 0.2);
  border-radius: var(--mobile-card-radius, var(--radius-xl));
  box-shadow: var(--mobile-card-shadow, var(--shadow-1));
  touch-action: manipulation;
  user-select: none;
  transition: transform var(--duration-base) var(--ease-standard);

  &:active {
    transform: scale(var(--press-scale));
  }
}
</style>

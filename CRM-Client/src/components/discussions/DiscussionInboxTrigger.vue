<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { getActivePinia, storeToRefs } from 'pinia'
import { AtSign, ChevronRight, Loader2 } from 'lucide-vue-next'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import type { DiscussionInboxItem } from '@/api/internalDiscussion'
import { useInternalDiscussionInboxStore } from '@/stores/internalDiscussionInbox'
import { formatDiscussionTime } from './discussionFormat'

interface Props {
  variant?: 'sidebar' | 'mobile-bar'
}

const props = withDefaults(defineProps<Props>(), {
  variant: 'sidebar',
})

const open = ref(false)
const inboxStore = getActivePinia() ? useInternalDiscussionInboxStore() : null
const storeRefs = inboxStore ? storeToRefs(inboxStore) : null

const unreadCount = computed(() => storeRefs?.unreadCount.value ?? 0)
const filterMode = computed<'unread' | 'all'>(() => storeRefs?.filterMode.value ?? 'unread')
const items = computed<DiscussionInboxItem[]>(() => storeRefs?.items.value ?? [])
const loading = computed(() => storeRefs?.loading.value ?? false)
const error = computed<string | null>(() => storeRefs?.error.value ?? null)
const markingAll = computed(() => storeRefs?.markingAll.value ?? false)

const badgeLabel = computed(() => {
  if (unreadCount.value <= 0) return ''
  return unreadCount.value > 99 ? '99+' : String(unreadCount.value)
})

const popoverSide = computed(() => (props.variant === 'sidebar' ? 'right' : 'bottom'))
const popoverAlign = computed(() => (props.variant === 'sidebar' ? 'start' : 'end'))

watch(open, isOpen => {
  if (isOpen && inboxStore) {
    void inboxStore.fetchInbox(filterMode.value)
  }
})

function switchFilter(mode: 'unread' | 'all'): void {
  if (!inboxStore) return
  if (mode === filterMode.value && items.value.length > 0) return
  void inboxStore.fetchInbox(mode)
}

async function handleItemClick(item: DiscussionInboxItem): Promise<void> {
  open.value = false
  if (!inboxStore) return
  await inboxStore.openInboxItem(item)
}

function handleRetry(): void {
  if (!inboxStore) return
  void inboxStore.fetchInbox()
}

function handleMarkAllRead(): void {
  if (!inboxStore) return
  void inboxStore.markAllRead()
}
</script>

<template>
  <Popover v-model:open="open">
    <TooltipProvider v-if="variant === 'sidebar'" :delay-duration="200">
      <Tooltip>
        <TooltipTrigger as-child>
          <PopoverTrigger as-child>
            <button
              type="button"
              class="relative inline-flex size-control shrink-0 items-center justify-center rounded-md border shadow-1 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
              :class="
                unreadCount > 0
                  ? 'border-brand/40 bg-brand/10 text-brand hover:border-brand/60'
                  : 'border-border bg-card text-muted-foreground hover:border-brand/40 hover:text-foreground'
              "
              aria-label="@我的讨论"
              data-testid="sidebar-discussion-inbox-trigger"
            >
              <AtSign class="size-icon-sm" aria-hidden="true" />
              <span
                v-if="badgeLabel"
                class="absolute -right-1 -top-1 inline-flex min-w-4 items-center justify-center rounded-pill bg-danger-indicator px-1 py-0.5 text-caption font-semibold leading-none text-destructive-foreground tabular-nums"
                data-testid="sidebar-discussion-unread-badge"
              >
                {{ badgeLabel }}
              </span>
            </button>
          </PopoverTrigger>
        </TooltipTrigger>
        <TooltipContent side="right">@我的讨论</TooltipContent>
      </Tooltip>
    </TooltipProvider>

    <PopoverTrigger v-else as-child>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        class="relative rounded-pill text-foreground"
        aria-label="@我的讨论"
        data-testid="mobile-discussion-inbox-trigger"
      >
        <AtSign class="size-icon-lg" aria-hidden="true" />
        <span
          v-if="badgeLabel"
          class="absolute right-0.5 top-0.5 inline-flex min-w-4 items-center justify-center rounded-pill bg-danger-indicator px-1 py-0.5 text-caption font-semibold leading-none text-destructive-foreground tabular-nums"
          data-testid="mobile-discussion-unread-badge"
        >
          {{ badgeLabel }}
        </span>
      </Button>
    </PopoverTrigger>

    <PopoverContent
      :side="popoverSide"
      :align="popoverAlign"
      :side-offset="8"
      class="w-popover-md max-w-[calc(100vw-1rem)] p-0"
      data-testid="discussion-inbox-popover"
    >
      <div class="flex max-h-[70vh] flex-col">
        <div class="flex items-center justify-between gap-2 border-b border-hairline px-3.5 py-3">
          <span class="text-body font-semibold text-foreground">@我的讨论</span>
          <div
            class="inline-flex items-center gap-0.5 rounded-pill bg-[var(--surface-segmented)] p-0.5"
            role="tablist"
            aria-label="切换未读与全部讨论"
          >
            <button
              type="button"
              role="tab"
              :aria-selected="filterMode === 'unread'"
              class="rounded-pill border-0 px-2.5 py-1 text-caption font-medium transition-colors"
              :class="
                filterMode === 'unread'
                  ? 'bg-card text-foreground shadow-1'
                  : 'bg-transparent text-muted-foreground hover:text-foreground'
              "
              data-testid="discussion-inbox-tab-unread"
              @click="switchFilter('unread')"
            >
              未读<span v-if="unreadCount > 0" class="ml-1 tabular-nums">{{ unreadCount }}</span>
            </button>
            <button
              type="button"
              role="tab"
              :aria-selected="filterMode === 'all'"
              class="rounded-pill border-0 px-2.5 py-1 text-caption font-medium transition-colors"
              :class="
                filterMode === 'all'
                  ? 'bg-card text-foreground shadow-1'
                  : 'bg-transparent text-muted-foreground hover:text-foreground'
              "
              data-testid="discussion-inbox-tab-all"
              @click="switchFilter('all')"
            >
              全部
            </button>
          </div>
        </div>

        <div class="flex flex-col gap-2 overflow-y-auto px-3 py-2.5">
          <div
            v-if="loading"
            class="flex items-center justify-center gap-2 py-7 text-caption text-muted-foreground"
          >
            <Loader2 class="size-icon-sm animate-spin" aria-hidden="true" />
            <span>加载中…</span>
          </div>

          <div
            v-else-if="error"
            class="flex items-center justify-center gap-2 py-7 text-caption text-muted-foreground"
          >
            <span class="text-tone-danger">{{ error }}</span>
            <Button type="button" variant="outline" size="sm" @click="handleRetry">
              重试
            </Button>
          </div>

          <div
            v-else-if="items.length === 0"
            class="flex items-center justify-center py-7 text-caption text-muted-foreground"
            data-testid="discussion-inbox-empty"
          >
            {{ filterMode === 'unread' ? '没有未读的 @ 讨论' : '还没有 @ 你的讨论' }}
          </div>

          <button
            v-for="item in items"
            v-else
            :key="item.notification_public_id"
            type="button"
            class="flex w-full flex-col gap-1.5 rounded-lg border px-3 py-2.5 text-left transition-colors hover:border-brand/35 hover:bg-wash-hover"
            :class="item.is_read ? 'border-hairline bg-card' : 'border-brand/25 bg-brand/5'"
            :data-testid="`discussion-inbox-item-${item.discussion_public_id}`"
            @click="handleItemClick(item)"
          >
            <div class="flex items-center justify-between gap-2">
              <div class="flex min-w-0 items-center gap-1.5">
                <span
                  v-if="!item.is_read"
                  class="size-1.5 shrink-0 rounded-pill bg-brand-indicator"
                  aria-hidden="true"
                />
                <span class="truncate text-body font-semibold text-foreground">{{ item.actor.name }}</span>
                <span class="shrink-0 text-caption text-muted-foreground">
                  {{ item.notification_type === 'REPLY' ? '回复了你' : '@ 了你' }}
                </span>
              </div>
              <span class="shrink-0 text-caption text-muted-foreground">
                {{ formatDiscussionTime(item.created_time) }}
              </span>
            </div>

            <p
              class="m-0 line-clamp-2 break-words text-body"
              :class="item.is_deleted ? 'italic text-muted-foreground' : 'text-foreground'"
            >
              {{ item.content_preview }}
            </p>

            <div class="flex items-center justify-between gap-2">
              <Badge
                variant="status"
                :data-tone="item.access_mode === 'redacted' ? 'warning' : 'brand'"
                class="max-w-[65%] truncate font-medium"
              >
                {{ item.source_badge }}
              </Badge>
              <span class="inline-flex shrink-0 items-center gap-0.5 text-caption font-medium text-brand">
                <span>{{ item.action_label }}</span>
                <ChevronRight class="size-icon-xs" aria-hidden="true" />
              </span>
            </div>
          </button>
        </div>

        <div class="flex items-center justify-between gap-2 border-t border-hairline px-3.5 py-2.5">
          <span class="text-caption text-muted-foreground">仅收 @我 与回复，不混审批通知</span>
          <button
            type="button"
            class="border-0 bg-transparent px-1 py-0.5 text-caption font-medium text-brand transition-opacity disabled:cursor-not-allowed disabled:opacity-disabled"
            :disabled="markingAll || unreadCount === 0"
            data-testid="discussion-inbox-mark-all-read"
            @click="handleMarkAllRead"
          >
            全部标为已读
          </button>
        </div>
      </div>
    </PopoverContent>
  </Popover>
</template>

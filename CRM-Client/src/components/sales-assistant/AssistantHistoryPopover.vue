<script setup lang="ts">
import { computed, onBeforeUnmount, ref, useId, watch } from 'vue'
import { assistantConversationsApi } from '@/api/assistantConversations'
import type { ConversationSummary } from '@/schemas/assistantConversations'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { formatLocalDate } from '@/utils/format'

type HistoryBucket = 'today' | 'yesterday' | 'week' | 'earlier'
type LoadMode = 'replace' | 'append'

const props = defineProps<{
  open: boolean
  currentId: string | null
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  select: [publicId: string]
}>()

const SEARCH_DEBOUNCE_MS = 250
const DAY_MS = 86_400_000
const UNTITLED_LABEL = '新会话'
const BUCKET_ORDER: readonly HistoryBucket[] = ['today', 'yesterday', 'week', 'earlier']
const BUCKET_LABELS: Readonly<Record<HistoryBucket, string>> = {
  today: '今天',
  yesterday: '昨天',
  week: '最近 7 天',
  earlier: '更早'
}

const labelIdPrefix = useId()
const query = ref('')
const debouncedQuery = ref('')
const items = ref<ConversationSummary[]>([])
const nextCursor = ref<string | null>(null)
const loading = ref(false)
const loadingMore = ref(false)
const failedMode = ref<LoadMode | null>(null)
const panelRef = ref<HTMLElement | null>(null)
let debounceTimer: number | undefined
let requestSeq = 0

/** 服务端时间可能是带时区的 ISO，也可能是本地业务时间（`YYYY-MM-DDTHH:mm:ss`），都按本地时间读。 */
const parseServerTime = (value: string): Date => new Date(value.replace(' ', 'T'))

/** 本地日历日的零点时间戳，用来比较「相差几天」。 */
const startOfLocalDay = (value: Date): number => new Date(value.getFullYear(), value.getMonth(), value.getDate()).getTime()

const bucketOf = (value: string, now: Date): HistoryBucket => {
  const date = parseServerTime(value)
  if (Number.isNaN(date.getTime())) return 'earlier'
  const dayDiff = Math.round((startOfLocalDay(now) - startOfLocalDay(date)) / DAY_MS)
  if (dayDiff <= 0) return 'today'
  if (dayDiff === 1) return 'yesterday'
  if (dayDiff < 7) return 'week'
  return 'earlier'
}

/** 今天只显示时刻，昨天显示「昨天」，更早的显示月日。 */
const timeLabel = (item: ConversationSummary, bucket: HistoryBucket): string => {
  const date = parseServerTime(item.last_active_time)
  if (Number.isNaN(date.getTime())) return '-'
  if (bucket === 'today') return `${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`
  if (bucket === 'yesterday') return BUCKET_LABELS.yesterday
  return formatLocalDate(date).slice(5)
}

const groups = computed(() => {
  const now = new Date()
  const byBucket = new Map<HistoryBucket, ConversationSummary[]>()
  for (const item of items.value) {
    const bucket = bucketOf(item.last_active_time, now)
    const bucketItems = byBucket.get(bucket)
    if (bucketItems === undefined) byBucket.set(bucket, [item])
    else bucketItems.push(item)
  }
  return BUCKET_ORDER
    .filter(bucket => byBucket.has(bucket))
    .map(bucket => ({
      bucket,
      items: (byBucket.get(bucket) ?? []).map((item) => {
        const title = item.title?.trim() ?? ''
        const preview = item.preview.trim()
        return {
          item,
          // 标题为空时回退到摘要；两者都没有时显示「新会话」。
          title: title !== '' ? title : preview !== '' ? preview : UNTITLED_LABEL,
          time: timeLabel(item, bucket)
        }
      })
    }))
})

const load = async (mode: LoadMode): Promise<void> => {
  const seq = ++requestSeq
  if (mode === 'replace') loading.value = true
  else loadingMore.value = true
  try {
    const page = await assistantConversationsApi.listConversations({
      q: debouncedQuery.value,
      cursor: mode === 'append' ? nextCursor.value : null
    })
    if (seq !== requestSeq) return
    items.value = mode === 'append' ? [...items.value, ...page.items] : page.items
    nextCursor.value = page.next_cursor
    failedMode.value = null
  } catch {
    if (seq !== requestSeq) return
    failedMode.value = mode
  } finally {
    if (seq === requestSeq) {
      loading.value = false
      loadingMore.value = false
    }
  }
}

const retry = (): void => {
  if (failedMode.value !== null) void load(failedMode.value)
}

const select = (publicId: string): void => {
  emit('select', publicId)
  emit('update:open', false)
}

const optionElements = (): HTMLButtonElement[] => Array.from(
  panelRef.value?.querySelectorAll<HTMLButtonElement>('[role="option"]') ?? []
)

/** listbox 的方向键：在选项之间移动，首个选项再往上回到搜索框。 */
const moveFocus = (event: KeyboardEvent, index: number): void => {
  if (index < 0) {
    event.preventDefault()
    panelRef.value?.querySelector<HTMLInputElement>('input[type="search"]')?.focus()
    return
  }
  const target = optionElements()[index]
  if (target === undefined) return
  event.preventDefault()
  target.focus()
}

const onSearchKeydown = (event: KeyboardEvent): void => {
  if (event.key === 'ArrowDown') moveFocus(event, 0)
}

const onListKeydown = (event: KeyboardEvent): void => {
  const index = optionElements().findIndex(option => option === document.activeElement)
  if (index === -1) return
  if (event.key === 'ArrowDown') moveFocus(event, index + 1)
  else if (event.key === 'ArrowUp') moveFocus(event, index - 1)
  else if (event.key === 'Home') moveFocus(event, 0)
  else if (event.key === 'End') moveFocus(event, optionElements().length - 1)
}

/**
 * Esc 关闭时 Reka 已把焦点交回触发按钮；点外部关闭时若焦点落空（点到不可聚焦的区域），也交回触发按钮。
 * 用户点了别的可聚焦控件时不抢焦点。
 */
const returnFocusIfLost = (): void => {
  const triggerId = panelRef.value?.closest('[role="dialog"]')?.getAttribute('aria-labelledby') ?? null
  const trigger = triggerId === null || triggerId === '' ? null : document.getElementById(triggerId)
  if (trigger instanceof HTMLElement) trigger.focus()
}

watch(query, (value) => {
  window.clearTimeout(debounceTimer)
  debounceTimer = window.setTimeout(() => {
    debouncedQuery.value = value.trim()
  }, SEARCH_DEBOUNCE_MS)
})

watch(debouncedQuery, () => {
  if (props.open) void load('replace')
})

watch(() => props.open, (open) => {
  if (open) {
    void load('replace')
    return
  }
  // 每次打开都从完整列表开始，不带上次的搜索词。
  window.clearTimeout(debounceTimer)
  query.value = ''
  debouncedQuery.value = ''
}, { immediate: true })

onBeforeUnmount(() => window.clearTimeout(debounceTimer))
</script>

<template>
  <Popover :open="open" @update:open="emit('update:open', $event)">
    <PopoverTrigger as-child>
      <slot name="trigger" />
    </PopoverTrigger>
    <PopoverContent align="end" :side-offset="8" class="w-popover-md" @close-auto-focus="returnFocusIfLost">
      <div ref="panelRef" class="grid gap-space-2" data-assistant-history>
        <Input v-model="query" type="search" placeholder="搜索会话" aria-label="搜索会话" @keydown="onSearchKeydown" />

        <div v-if="loading && items.length === 0" class="grid gap-space-2 py-space-1" role="status" aria-busy="true" aria-label="正在加载历史会话">
          <span class="sr-only">正在加载…</span>
          <Skeleton class="h-control" />
          <Skeleton class="h-control" />
          <Skeleton class="h-control" />
        </div>

        <div v-else-if="items.length === 0" class="flex flex-wrap items-center justify-center gap-space-2 py-space-3 text-center text-caption text-muted-foreground" role="status">
          <template v-if="failedMode === 'replace'">
            <span>会话加载失败</span>
            <Button type="button" variant="outline" size="sm" class="max-[767px]:min-h-touch-target" @click="retry">重试</Button>
          </template>
          <template v-else>{{ debouncedQuery === '' ? '还没有其他会话' : '没有找到相关的会话' }}</template>
        </div>

        <div v-else class="grid max-h-80 gap-space-3 overflow-y-auto" role="listbox" aria-label="历史会话" @keydown="onListKeydown">
          <div
            v-for="group in groups"
            :key="group.bucket"
            role="group"
            :aria-labelledby="`${labelIdPrefix}-${group.bucket}`"
            class="grid gap-space-1"
          >
            <div :id="`${labelIdPrefix}-${group.bucket}`" class="text-caption text-muted-foreground">
              {{ BUCKET_LABELS[group.bucket] }}
            </div>
            <button
              v-for="entry in group.items"
              :key="entry.item.public_id"
              type="button"
              role="option"
              :aria-selected="entry.item.public_id === currentId ? 'true' : 'false'"
              class="flex w-full min-w-0 items-center gap-space-2 rounded-md px-space-2 py-space-1 text-left hover:bg-wash-hover max-[767px]:min-h-touch-target"
              :class="entry.item.public_id === currentId ? 'bg-accent' : ''"
              @click="select(entry.item.public_id)"
            >
              <span class="grid min-w-0 flex-1 gap-space-1">
                <span class="truncate text-body text-foreground">{{ entry.title }}</span>
                <span v-if="entry.item.title?.trim()" class="truncate text-caption text-muted-foreground">{{ entry.item.preview }}</span>
              </span>
              <span class="shrink-0 text-caption tabular-nums text-muted-foreground">{{ entry.time }}</span>
            </button>
          </div>
        </div>

        <div v-if="failedMode !== null && items.length > 0" class="flex items-center justify-between gap-space-2" role="alert">
          <span class="text-caption text-tone-danger">会话加载失败</span>
          <Button type="button" variant="ghost" size="sm" class="max-[767px]:min-h-touch-target" @click="retry">重试</Button>
        </div>

        <Button
          v-if="nextCursor !== null && items.length > 0"
          type="button"
          variant="ghost"
          size="sm"
          class="w-full max-[767px]:min-h-touch-target"
          :loading="loadingMore"
          @click="load('append')"
        >显示更多会话</Button>
      </div>
    </PopoverContent>
  </Popover>
</template>

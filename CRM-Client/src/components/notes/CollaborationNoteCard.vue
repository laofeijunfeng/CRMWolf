<script setup lang="ts">
/**
 * CollaborationNoteCard.vue - 全客户唯一的「客户长期笔记」摘要卡片（桌面 / 手机复用）
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import {
  AlertTriangle,
  ChevronRight,
  FileText,
  History,
  Loader2,
  RefreshCw,
  Sparkles,
} from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { DetailGroup } from '@/components/ui/detail-sheet'
import {
  collaborationNoteApi,
  type CollaborationNoteResponse,
} from '@/api/collaborationNote'
import { handleApiError } from '@/utils/errorHandler'
import {
  formatNoteFooterMetadata,
  formatNoteRefineFailedNotice,
  formatNoteRefiningNotice,
  formatNoteRelativeTime,
} from './noteFormat'

const POLL_INTERVAL_MS = 3000

interface Props {
  note: CollaborationNoteResponse | null
  loading?: boolean | undefined
  error?: string | null | undefined
  activeInSplit?: boolean | undefined
  compactMobile?: boolean | undefined
  forceReadonly?: boolean | undefined
  scopeHint?: 'customer' | 'deal' | 'contract' | undefined
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  error: null,
  activeInSplit: false,
  compactMobile: false,
  forceReadonly: false,
  scopeHint: 'customer',
})

const emit = defineEmits<{
  open: []
  'open-history': []
  retry: []
  updated: [note: CollaborationNoteResponse]
  refine: []
}>()

const refiningSubmitting = ref(false)
let pollTimer: number | null = null
let pollSeq = 0

const effectiveReadonly = computed(() => {
  if (props.forceReadonly || props.scopeHint === 'contract') return true
  if (props.note !== null) return !props.note.can_edit
  return true
})

const canTriggerRefine = computed(() => {
  if (effectiveReadonly.value || props.note === null) return false
  return props.note.can_refine === true && props.note.has_refine_context === true
})

const isRefining = computed(() => {
  const status = props.note?.refine_status
  return status === 'PENDING' || status === 'RUNNING'
})

const isRefineFailed = computed(() => props.note?.refine_status === 'FAILED')

const scopePillText = computed(() => {
  const badge = props.note?.scope_badge
  if (badge !== undefined && badge !== '') return badge
  return 'AI 持续提炼'
})

const actionLabel = computed(() => {
  if (props.compactMobile) return '展开'
  if (effectiveReadonly.value) {
    return (props.note?.version_count ?? 0) > 0 ? '右栏展开 / 历史版本' : '右栏查看'
  }
  if (props.note?.exists === true) {
    return '右栏查看 / 微调'
  }
  return '右栏编写'
})

const isAvailable = computed(() => props.note === null || props.note.available)

const footerMetadata = computed(() => formatNoteFooterMetadata(props.note))
const refiningNotice = computed(() => formatNoteRefiningNotice(props.note))
const refineFailedNotice = computed(() => formatNoteRefineFailedNotice(props.note))

const previewLines = computed(() => {
  if (props.note === null || !props.note.exists) return []
  const lines = props.note.content
    .replace(/\r\n/g, '\n')
    .split('\n')
    .map((line) =>
      line
        .replace(/^\s*(?:#{1,6}\s+|[-*+]\s+\[[ xX]\]\s*|[-*+]\s+|>\s+)/, '')
        .replace(/\*\*([^*]+)\*\*/g, '$1')
        .trim(),
    )
    .filter((line) => line !== '')
    .slice(0, 3)
  if (lines.length > 0) return lines
  return props.note.excerpt !== '' ? [props.note.excerpt] : []
})

const mobileSummaryLine = computed(() => {
  if (props.note === null) return '正在加载客户长期笔记…'
  if (!props.note.available) {
    return props.note.unavailable_reason !== null && props.note.unavailable_reason !== ''
      ? props.note.unavailable_reason
      : '暂不可查看客户长期笔记'
  }
  if (isRefining.value) {
    return refiningNotice.value
  }
  if (!props.note.exists) {
    return props.note.has_refine_context && canTriggerRefine.value
      ? '还没有客户长期笔记，可由 AI 立即提炼或点此手动编写'
      : '还没有客户长期笔记，记完跟进后自动提炼或点此编写'
  }
  const rel = formatNoteRelativeTime(props.note.updated_time)
  const title = props.note.title !== '' ? props.note.title : '客户长期笔记'
  const suffix = rel !== '' ? ` · v${props.note.version} · ${rel}` : ` · v${props.note.version}`
  return `${title}${suffix}`
})

function clearPollTimer(): void {
  if (pollTimer !== null && typeof window !== 'undefined') {
    window.clearTimeout(pollTimer)
  }
  pollTimer = null
}

function schedulePoll(): void {
  clearPollTimer()
  if (typeof window === 'undefined') return
  if (props.activeInSplit || !isRefining.value || props.note === null || props.note.entity_id === '') {
    return
  }
  const targetType = props.note.entity_type
  const targetId = props.note.entity_id
  const seq = ++pollSeq
  pollTimer = window.setTimeout(async () => {
    pollTimer = null
    if (seq !== pollSeq) return
    try {
      const fresh = await collaborationNoteApi.get({
        entityType: targetType,
        entityId: targetId,
      })
      if (seq !== pollSeq) return
      emit('updated', fresh)
      if (fresh.refine_status === 'PENDING' || fresh.refine_status === 'RUNNING') {
        schedulePoll()
      }
    } catch {
      if (seq === pollSeq && isRefining.value && !props.activeInSplit) {
        schedulePoll()
      }
    }
  }, POLL_INTERVAL_MS)
}

watch(
  [
    (): string | undefined => props.note?.refine_status,
    (): string | undefined => props.note?.entity_type,
    (): string | undefined => props.note?.entity_id,
    (): boolean => props.activeInSplit,
  ],
  () => {
    pollSeq += 1
    if (!props.activeInSplit && isRefining.value) {
      schedulePoll()
    } else {
      clearPollTimer()
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  pollSeq += 1
  clearPollTimer()
})

function handleOpen(): void {
  if (!isAvailable.value) return
  emit('open')
}

function handleOpenHistory(): void {
  if (!isAvailable.value) return
  emit('open-history')
}

async function handleTriggerRefine(): Promise<void> {
  if (refiningSubmitting.value || isRefining.value || props.note === null || !canTriggerRefine.value) {
    return
  }
  refiningSubmitting.value = true
  try {
    const updated = await collaborationNoteApi.refine({
      entity_type: props.note.entity_type,
      entity_id: props.note.entity_id,
    })
    emit('updated', updated)
    emit('refine')
  } catch (error: unknown) {
    handleApiError(error, '提炼客户长期笔记')
  } finally {
    refiningSubmitting.value = false
  }
}
</script>

<template>
  <!-- Mobile compact card -->
  <section
    v-if="compactMobile"
    class="flex w-full min-w-0 flex-col gap-space-2"
    :data-testid="`collab-note-mobile-card-${scopeHint}`"
  >
    <div
      v-if="error !== null && error !== ''"
      class="flex items-center justify-between gap-space-2 rounded-[var(--mobile-panel-radius,var(--radius-lg))] bg-card px-space-4 py-space-3 text-caption text-muted-foreground"
    >
      <span>{{ error }}</span>
      <Button type="button" variant="ghost" size="sm" @click="emit('retry')">
        <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
        重试
      </Button>
    </div>
    <template v-else>
      <button
        type="button"
        class="flex w-full flex-col gap-space-1 rounded-[var(--mobile-panel-radius,var(--radius-lg))] border border-hairline bg-card px-space-4 py-space-3 text-left shadow-[var(--mobile-card-shadow,none)] disabled:cursor-default disabled:opacity-disabled"
        :disabled="loading || !isAvailable"
        data-testid="collab-note-open-btn"
        @click="handleOpen"
      >
        <div class="flex items-center justify-between gap-space-2">
          <div class="flex min-w-0 items-center gap-space-2">
            <span class="truncate text-body font-semibold text-foreground">客户长期笔记</span>
            <span class="shrink-0 rounded-pill bg-surface-inset px-space-2 py-0.5 text-caption font-medium text-muted-foreground">
              {{ scopePillText }}
            </span>
          </div>
          <span v-if="isAvailable" class="inline-flex shrink-0 items-center gap-0.5 text-caption font-medium text-brand">
            {{ actionLabel }}
            <ChevronRight class="h-3.5 w-3.5" aria-hidden="true" />
          </span>
        </div>
        <p class="m-0 truncate text-caption text-muted-foreground">{{ mobileSummaryLine }}</p>
      </button>

      <div
        v-if="isRefining"
        class="tone-surface flex items-center gap-space-2 rounded-md border border-info/30 px-space-3 py-space-2 text-caption"
        data-tone="info"
        data-testid="collab-note-refining-strip"
      >
        <Loader2 class="h-3.5 w-3.5 shrink-0 animate-spin" aria-hidden="true" />
        <span class="min-w-0 flex-1 leading-relaxed">{{ refiningNotice }}</span>
      </div>

      <div
        v-else-if="isRefineFailed"
        class="tone-surface flex items-center justify-between gap-space-2 rounded-md border border-warning/35 px-space-3 py-space-2 text-caption"
        data-tone="warning"
        data-testid="collab-note-failed-strip"
      >
        <div class="flex min-w-0 flex-1 items-start gap-space-2">
          <AlertTriangle class="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span class="leading-relaxed">{{ refineFailedNotice }}</span>
        </div>
        <Button
          v-if="canTriggerRefine"
          type="button"
          variant="outline"
          size="sm"
          class="shrink-0 bg-card"
          :loading="refiningSubmitting"
          data-testid="collab-note-failed-retry-btn"
          @click.stop="handleTriggerRefine"
        >
          重试
        </Button>
      </div>

      <div
        v-else-if="note !== null && !note.exists && canTriggerRefine"
        class="flex justify-end"
      >
        <Button
          type="button"
          variant="outline"
          size="sm"
          :loading="refiningSubmitting"
          data-testid="collab-note-empty-refine-btn"
          @click.stop="handleTriggerRefine"
        >
          <Sparkles v-if="!refiningSubmitting" class="h-3.5 w-3.5" aria-hidden="true" />
          AI 立即提炼
        </Button>
      </div>
    </template>
  </section>

  <!-- Desktop split locator strip: version/history/refine/status live solely in right pane -->
  <button
    v-else-if="activeInSplit"
    type="button"
    class="flex w-full cursor-pointer items-center justify-between gap-space-2 rounded-xl border border-brand/25 bg-brand/5 px-space-4 py-space-3 text-left transition-colors hover:bg-brand/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
    :data-testid="`collab-note-section-${scopeHint}`"
    @click="handleOpen"
  >
    <span class="inline-flex min-w-0 items-center gap-space-2 text-body font-semibold text-foreground">
      <FileText class="h-4 w-4 shrink-0 text-brand" aria-hidden="true" />
      <span class="truncate">客户长期笔记</span>
    </span>
    <span
      class="inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-caption font-medium text-brand"
      data-testid="collab-note-editing-badge"
    >
      <span>正在右栏查看</span>
      <ChevronRight class="h-3.5 w-3.5" aria-hidden="true" />
    </span>
  </button>

  <!-- Desktop card -->
  <DetailGroup
    v-else
    title="客户长期笔记"
    :icon="FileText"
    tone="brand"
    :data-testid="`collab-note-section-${scopeHint}`"
  >
    <template #headerExtra>
      <span
        class="inline-flex items-center whitespace-nowrap rounded-pill bg-surface-inset px-space-2 py-0.5 text-caption font-medium text-muted-foreground"
        data-testid="collab-note-scope-badge"
      >
        {{ scopePillText }}
      </span>
    </template>

    <template v-if="isAvailable && (error === null || error === '')" #action>
      <button
        type="button"
        class="inline-flex shrink-0 items-center gap-0.5 rounded-sm px-space-1 py-0.5 text-caption font-medium text-brand transition-colors hover:bg-brand/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
        data-testid="collab-note-open-btn"
        @click="handleOpen"
      >
        {{ actionLabel }}
        <ChevronRight class="h-3.5 w-3.5" aria-hidden="true" />
      </button>
    </template>

    <div
      v-if="error !== null && error !== ''"
      class="rounded-md bg-surface-inset px-space-3 py-space-2"
    >
      <div class="flex items-center justify-between gap-space-2">
        <span class="text-caption text-muted-foreground">{{ error }}</span>
        <Button type="button" variant="outline" size="sm" @click="emit('retry')">
          <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
          重试
        </Button>
      </div>
    </div>

    <div
      v-else-if="loading && note === null"
      class="py-space-2 text-caption text-muted-foreground"
    >
      正在加载客户长期笔记…
    </div>

    <div
      v-else-if="note !== null && !note.available"
      class="py-space-2 text-caption text-muted-foreground"
      data-testid="collab-note-unavailable"
    >
      <p class="m-0">
        {{ note.unavailable_reason ?? '当前单据暂不可查看客户长期笔记' }}
      </p>
    </div>

    <div v-else class="flex flex-col gap-space-2">
      <div
        role="button"
        tabindex="0"
        class="flex w-full cursor-pointer flex-col gap-space-2 rounded-md bg-surface-inset px-space-3 py-space-3 text-left transition-colors hover:bg-wash-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
        data-testid="collab-note-card"
        @click="handleOpen"
        @keydown.enter.self="handleOpen"
        @keydown.space.self.prevent="handleOpen"
      >
        <template v-if="note !== null && note.exists">
          <div class="flex min-w-0 items-center justify-between gap-space-2">
            <span class="min-w-0 flex-1 truncate text-body font-semibold text-foreground">
              {{ note.title !== '' ? note.title : '客户长期笔记' }}
            </span>
            <span
              class="shrink-0 rounded-sm bg-card px-space-2 py-0.5 text-caption font-medium text-muted-foreground tabular-nums"
              data-testid="collab-note-version-pill"
            >
              v{{ note.version }}
            </span>
          </div>

          <ul
            v-if="previewLines.length > 0"
            class="m-0 flex list-none flex-col gap-space-1 p-0 text-caption leading-relaxed text-muted-foreground"
          >
            <li v-for="(line, idx) in previewLines" :key="idx" class="truncate">
              · {{ line }}
            </li>
          </ul>
          <p v-else class="m-0 text-caption leading-relaxed text-muted-foreground">
            暂无正文摘要
          </p>

          <div class="flex flex-wrap items-center justify-between gap-space-2 pt-space-1">
            <span
              v-if="footerMetadata !== ''"
              class="min-w-0 flex-1 truncate text-caption text-muted-foreground"
              data-testid="collab-note-footer-meta"
            >
              {{ footerMetadata }}
            </span>
            <div class="flex shrink-0 items-center gap-space-2">
              <button
                v-if="canTriggerRefine && !isRefining"
                type="button"
                class="inline-flex items-center gap-1 rounded-sm px-space-1 py-0.5 text-caption font-medium text-brand transition-colors hover:bg-brand/10 disabled:opacity-disabled focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
                :disabled="refiningSubmitting"
                data-testid="collab-note-quick-refine-btn"
                @click.stop="handleTriggerRefine"
              >
                <Loader2 v-if="refiningSubmitting" class="h-3 w-3 animate-spin" aria-hidden="true" />
                <Sparkles v-else class="h-3 w-3" aria-hidden="true" />
                重新提炼
              </button>
              <button
                v-if="note.version_count > 0"
                type="button"
                class="inline-flex items-center gap-1 rounded-sm px-space-1 py-0.5 text-caption font-medium text-muted-foreground transition-colors hover:bg-wash-hover hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
                data-testid="collab-note-quick-history-btn"
                @click.stop="handleOpenHistory"
              >
                <History class="h-3 w-3" aria-hidden="true" />
                历史版本
              </button>
            </div>
          </div>
        </template>

        <template v-else>
          <div class="text-body font-semibold text-foreground">
            还没有客户长期笔记
          </div>
          <p class="m-0 text-caption leading-relaxed text-muted-foreground">
            记完第一条客户跟进或会议纪要后，AI 会自动结合客户与旅程上下文提炼全貌；也可点此先手动编写。
          </p>
          <div
            v-if="note !== null && note.has_refine_context && canTriggerRefine && !isRefining"
            class="pt-space-1"
          >
            <Button
              type="button"
              variant="outline"
              size="sm"
              class="bg-card"
              :loading="refiningSubmitting"
              data-testid="collab-note-empty-refine-btn"
              @click.stop="handleTriggerRefine"
            >
              <Sparkles v-if="!refiningSubmitting" class="h-3.5 w-3.5" aria-hidden="true" />
              AI 立即提炼
            </Button>
          </div>
        </template>
      </div>

      <!-- Refining background progress strip -->
      <div
        v-if="isRefining"
        class="tone-surface flex items-center gap-space-2 rounded-md border border-info/30 px-space-3 py-space-2 text-caption"
        data-tone="info"
        data-testid="collab-note-refining-strip"
      >
        <Loader2 class="h-3.5 w-3.5 shrink-0 animate-spin" aria-hidden="true" />
        <span class="min-w-0 flex-1 leading-relaxed">{{ refiningNotice }}</span>
      </div>

      <!-- Non-blocking failure strip -->
      <div
        v-else-if="isRefineFailed"
        class="tone-surface flex flex-wrap items-center justify-between gap-space-2 rounded-md border border-warning/35 px-space-3 py-space-2 text-caption"
        data-tone="warning"
        data-testid="collab-note-failed-strip"
      >
        <div class="flex min-w-0 flex-1 items-start gap-space-2">
          <AlertTriangle class="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span class="leading-relaxed">{{ refineFailedNotice }}</span>
        </div>
        <Button
          v-if="canTriggerRefine"
          type="button"
          variant="outline"
          size="sm"
          class="shrink-0 bg-card"
          :loading="refiningSubmitting"
          data-testid="collab-note-failed-retry-btn"
          @click.stop="handleTriggerRefine"
        >
          重试
        </Button>
      </div>
    </div>
  </DetailGroup>
</template>

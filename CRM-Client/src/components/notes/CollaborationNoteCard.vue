<script setup lang="ts">
/**
 * CollaborationNoteCard.vue - 通用协作笔记摘要卡片（适配旅程/商机/客户/合同 + 桌面/手机）
 */
import { computed } from 'vue'
import { ChevronRight, FileText, NotebookPen, RefreshCw } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import type { CollaborationNoteResponse } from '@/api/collaborationNote'
import { formatNoteRelativeTime, formatNoteStamp } from './noteFormat'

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
  scopeHint: 'deal',
})

const emit = defineEmits<{
  open: []
  retry: []
}>()

const effectiveReadonly = computed(() => {
  if (props.forceReadonly || props.scopeHint === 'contract') return true
  if (props.note !== null) return !props.note.can_edit
  return true
})

const headingTitle = computed(() => {
  if (props.scopeHint === 'customer') return '客户长期笔记'
  if (props.compactMobile && props.scopeHint === 'contract') return '大单协作笔记（只读参考）'
  return '大单协作笔记'
})

const scopePillText = computed(() => {
  const badge = props.note?.scope_badge
  if (badge !== undefined && badge !== '') return badge
  if (props.scopeHint === 'customer') return '跨交易通用'
  if (props.scopeHint === 'contract') return '来自所属旅程 · 只读'
  return '旅程与商机共用'
})

const actionLabel = computed(() => {
  if (props.compactMobile) return '展开'
  if (effectiveReadonly.value) return '右栏查看'
  return '右栏编辑'
})

const isAvailable = computed(() => props.note === null || props.note.available)

const cardStamp = computed(() => {
  if (props.note === null || !props.note.exists) return ''
  if (props.scopeHint === 'customer') {
    return formatNoteStamp(
      props.note.updated_by?.name,
      props.note.updated_by?.role_label,
      props.note.updated_time,
      'header',
    )
  }
  return formatNoteStamp(
    props.note.updated_by?.name,
    props.note.updated_by?.role_label,
    props.note.updated_time,
    'card',
  )
})

const mobileSummaryLine = computed(() => {
  if (props.note === null) return '正在加载协作笔记…'
  if (!props.note.available) {
    const reason = props.note.unavailable_reason
    return reason !== null && reason !== undefined && reason !== '' ? reason : '尚未关联业务旅程'
  }
  if (!props.note.exists) {
    if (props.scopeHint === 'contract') return '所属业务旅程还没有大单协作笔记'
    if (props.scopeHint === 'customer') return '还没有客户长期笔记，点展开编写'
    return '还没有大单协作笔记'
  }
  const rel = formatNoteRelativeTime(props.note.updated_time)
  const author = props.note.updated_by?.name ?? ''
  const suffix = author !== '' && rel !== '' ? ` · ${author}更新于 ${rel}` : rel !== '' ? ` · ${rel}` : ''
  return `${props.note.title}${suffix}`
})

const customerPreviewLines = computed(() => {
  if (props.note === null || !props.note.exists) return []
  return props.note.content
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
})

function handleOpen(): void {
  if (!isAvailable.value) return
  emit('open')
}
</script>

<template>
  <!-- Mobile compact card (Mockup 02 middle screen) -->
  <section
    v-if="compactMobile"
    class="w-full min-w-0"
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
    <button
      v-else
      type="button"
      class="flex w-full flex-col gap-space-1 rounded-[var(--mobile-panel-radius,var(--radius-lg))] border border-hairline bg-card px-space-4 py-space-3 text-left shadow-[var(--mobile-card-shadow,none)] disabled:cursor-default disabled:opacity-disabled"
      :disabled="loading || !isAvailable"
      data-testid="collab-note-open-btn"
      @click="handleOpen"
    >
      <div class="flex items-center justify-between gap-space-2">
        <span class="text-body font-semibold text-foreground">{{ headingTitle }}</span>
        <span v-if="isAvailable" class="inline-flex shrink-0 items-center gap-0.5 text-caption font-medium text-brand">
          {{ actionLabel }}
          <ChevronRight class="h-3.5 w-3.5" aria-hidden="true" />
        </span>
      </div>
      <p class="m-0 truncate text-caption text-muted-foreground">{{ mobileSummaryLine }}</p>
    </button>
  </section>

  <!-- Desktop card (Mockups 03 & 04) -->
  <section
    v-else
    class="flex min-w-0 flex-col gap-space-2 border-t border-hairline py-space-4"
    :data-testid="`collab-note-section-${scopeHint}`"
  >
    <header class="flex min-w-0 items-center justify-between gap-space-2">
      <div class="flex min-w-0 flex-wrap items-center gap-space-2">
        <FileText v-if="scopeHint === 'customer'" class="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        <NotebookPen v-else class="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        <h3 class="m-0 text-body font-semibold text-foreground">{{ headingTitle }}</h3>
        <span
          v-if="activeInSplit"
          class="inline-flex items-center whitespace-nowrap rounded-sm bg-brand/10 px-space-2 py-0.5 text-caption font-medium text-brand"
          data-testid="collab-note-editing-badge"
        >
          {{ effectiveReadonly ? '当前正在右栏查看' : '当前正在右栏编辑' }}
        </span>
        <span
          v-else-if="scopeHint === 'customer' || scopeHint === 'contract'"
          class="inline-flex items-center whitespace-nowrap rounded-sm bg-surface-inset px-space-2 py-0.5 text-caption font-medium text-muted-foreground"
        >
          {{ scopePillText }}
        </span>
      </div>

      <button
        v-if="!activeInSplit && isAvailable && (error === null || error === '')"
        type="button"
        class="inline-flex shrink-0 items-center gap-0.5 rounded-sm px-space-1 py-0.5 text-caption font-medium text-brand transition-colors hover:bg-brand/10 focus-visible:bg-brand/10 focus-visible:outline-none"
        data-testid="collab-note-open-btn"
        @click="handleOpen"
      >
        {{ actionLabel }}
        <ChevronRight class="h-3.5 w-3.5" aria-hidden="true" />
      </button>
    </header>

    <div
      v-if="error !== null && error !== ''"
      class="rounded-lg border border-hairline bg-surface-inset px-space-4 py-space-3"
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
      class="rounded-lg border border-hairline bg-surface-inset px-space-4 py-space-3"
    >
      <span class="text-caption text-muted-foreground">正在加载协作笔记…</span>
    </div>

    <div
      v-else-if="note !== null && !note.available"
      class="rounded-lg border border-hairline bg-surface-inset px-space-4 py-space-3"
      data-testid="collab-note-unavailable"
    >
      <p class="m-0 text-caption text-muted-foreground">
        {{ note.unavailable_reason ?? '该商机尚未关联业务旅程，关联后可使用大单协作笔记' }}
      </p>
    </div>

    <button
      v-else
      type="button"
      class="flex w-full flex-col gap-space-1 rounded-lg border px-space-4 py-space-3 text-left transition-colors focus-visible:outline-none"
      :class="[
        activeInSplit
          ? 'border-brand/40 bg-brand/10'
          : 'border-hairline bg-surface-inset hover:border-brand/35 focus-visible:border-brand/35',
        note === null || !note.exists ? 'border-dashed' : '',
      ]"
      data-testid="collab-note-card"
      @click="handleOpen"
    >
      <template v-if="note !== null && note.exists">
        <div class="flex min-w-0 items-center justify-between gap-space-2">
          <span class="flex-1 min-w-0 truncate text-body font-semibold text-foreground">
            {{ note.title !== '' ? note.title : headingTitle }}
          </span>
          <span
            v-if="scopeHint === 'customer'"
            class="shrink-0 text-caption text-muted-foreground"
          >
            {{ cardStamp }}
          </span>
          <span
            v-else-if="scopeHint === 'contract'"
            class="shrink-0 rounded-sm bg-card px-space-2 py-0.5 text-caption font-medium text-muted-foreground tabular-nums"
          >
            v{{ note.version }}
          </span>
          <span
            v-else
            class="shrink-0 rounded-sm bg-brand/10 px-space-2 py-0.5 text-caption font-medium text-brand"
          >
            {{ scopePillText }}
          </span>
        </div>

        <ul
          v-if="scopeHint === 'customer' && customerPreviewLines.length > 0"
          class="m-0 flex list-none flex-col gap-space-1 p-0 text-caption leading-relaxed text-muted-foreground"
        >
          <li v-for="(line, idx) in customerPreviewLines" :key="idx" class="truncate">
            · {{ line }}
          </li>
        </ul>
        <p v-else class="m-0 line-clamp-2 break-words text-caption leading-relaxed text-muted-foreground">
          {{ note.excerpt !== '' ? note.excerpt : '暂无正文摘要' }}
        </p>

        <div v-if="scopeHint === 'deal' && cardStamp !== ''" class="mt-space-1 text-caption text-muted-foreground">
          {{ cardStamp }}
        </div>
      </template>

      <template v-else>
        <div class="text-body font-semibold text-foreground">
          <template v-if="scopeHint === 'customer'">还没有客户长期笔记</template>
          <template v-else-if="scopeHint === 'contract'">所属业务旅程还没有大单协作笔记</template>
          <template v-else>还没有大单协作笔记</template>
        </div>
        <p class="m-0 text-caption leading-relaxed text-muted-foreground">
          <template v-if="scopeHint === 'customer'">
            沉淀跨多笔交易通用的客户采购节奏、合规门槛与合作雷区，绝不污染客户动态与评分。
          </template>
          <template v-else-if="scopeHint === 'contract'">
            待销售或售前在对应业务旅程/商机补充大单协作笔记后，此处将实时只读同步。
          </template>
          <template v-else>
            业务旅程与主商机共用同一份活文档；支持 B2B 预置模板、右栏对照编写与防覆盖保护。
          </template>
        </p>
      </template>
    </button>
  </section>
</template>

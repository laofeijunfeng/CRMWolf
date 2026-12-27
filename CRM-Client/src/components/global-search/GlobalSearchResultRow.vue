<script setup lang="ts">
import { computed } from 'vue'
import { Building2, CornerDownLeft, FileText, Receipt, TrendingUp, UserRound } from 'lucide-vue-next'
import { Badge } from '@/components/ui/badge'
import type { QuickSearchItem } from '@/schemas/globalSearch'
import { splitTextByRanges } from './highlightText'

const props = defineProps<{
  item: QuickSearchItem
  active: boolean
  compact?: boolean
}>()

const emit = defineEmits<{
  select: []
  hover: []
}>()

const titleChunks = computed(() => splitTextByRanges(props.item.title, props.item.title_highlights))
const codeChunks = computed(() =>
  props.item.code !== null && props.item.code !== undefined && props.item.code !== ''
    ? splitTextByRanges(props.item.code, props.item.code_highlights)
    : [],
)
const aliasChunks = computed(() =>
  props.item.matched_alias !== null && props.item.matched_alias !== undefined && props.item.matched_alias !== ''
    ? splitTextByRanges(props.item.matched_alias, props.item.matched_alias_highlights)
    : [],
)
const subtitleChunksList = computed(() =>
  props.item.subtitle_parts.map(segment => ({
    mono: segment.mono,
    chunks: splitTextByRanges(segment.text, segment.highlights),
  })),
)

const isMonogramEntity = computed(
  () => props.item.entity_type === 'customer' || props.item.entity_type === 'contact',
)

const avatarTone = computed<string>(() => {
  switch (props.item.entity_type) {
    case 'customer':
      return 'brand'
    case 'opportunity':
      return 'warning'
    case 'contract':
      return 'info'
    case 'invoice':
      return 'success'
    default:
      return 'neutral'
  }
})
</script>

<template>
  <button
    type="button"
    role="option"
    :aria-selected="active"
    class="gs-result-row group flex w-full items-center gap-space-3 rounded-lg px-space-3 py-space-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    :class="[
      active ? 'gs-result-row--active bg-brand/10' : 'hover:bg-accent/50',
      compact ? 'gs-result-row--compact' : '',
    ]"
    @click="emit('select')"
    @mouseenter="emit('hover')"
  >
    <!-- Leading monogram or entity icon -->
    <span
      class="gs-result-avatar tone-surface flex shrink-0 items-center justify-center font-semibold select-none"
      :class="[
        item.entity_type === 'contact' ? 'rounded-full' : 'rounded-md',
      ]"
      :data-tone="avatarTone"
      aria-hidden="true"
    >
      <template v-if="isMonogramEntity && item.monogram">
        {{ item.monogram }}
      </template>
      <Building2 v-else-if="item.entity_type === 'customer'" class="size-4" />
      <UserRound v-else-if="item.entity_type === 'contact'" class="size-4" />
      <TrendingUp v-else-if="item.entity_type === 'opportunity'" class="size-4" />
      <FileText v-else-if="item.entity_type === 'contract'" class="size-4" />
      <Receipt v-else class="size-4" />
    </span>

    <!-- Main text block -->
    <span class="min-w-0 flex-1">
      <span class="flex flex-wrap items-center gap-x-space-2 gap-y-space-1">
        <span class="truncate text-body font-medium text-foreground">
          <template v-for="(chunk, idx) in titleChunks" :key="idx">
            <mark v-if="chunk.highlighted" class="gs-mark">{{ chunk.text }}</mark>
            <template v-else>{{ chunk.text }}</template>
          </template>
        </span>

        <span
          v-if="item.title_tag"
          class="tone-surface inline-flex shrink-0 items-center rounded-sm px-space-1 py-0.5 text-caption font-medium"
          data-tone="brand"
        >
          {{ item.title_tag }}
        </span>

        <span
          v-if="item.matched_alias"
          class="inline-flex shrink-0 items-center rounded-sm border border-border bg-muted/60 px-space-1 py-0.5 text-caption text-muted-foreground"
        >
          别名：
          <template v-for="(chunk, idx) in aliasChunks" :key="idx">
            <mark v-if="chunk.highlighted" class="gs-mark">{{ chunk.text }}</mark>
            <template v-else>{{ chunk.text }}</template>
          </template>
        </span>

        <span
          v-if="item.code"
          class="inline-flex shrink-0 items-center rounded-sm border border-border bg-muted/60 px-space-1 py-0.5 font-mono text-caption text-muted-foreground tabular-nums"
        >
          <template v-for="(chunk, idx) in codeChunks" :key="idx">
            <mark v-if="chunk.highlighted" class="gs-mark">{{ chunk.text }}</mark>
            <template v-else>{{ chunk.text }}</template>
          </template>
        </span>
      </span>

      <span
        v-if="subtitleChunksList.length > 0"
        class="mt-0.5 flex flex-wrap items-center gap-x-1 text-caption text-muted-foreground"
      >
        <template v-for="(seg, segIdx) in subtitleChunksList" :key="segIdx">
          <span v-if="segIdx > 0" class="text-muted-foreground/60" aria-hidden="true">·</span>
          <span :class="seg.mono ? 'font-mono tabular-nums' : 'truncate'">
            <template v-for="(chunk, idx) in seg.chunks" :key="idx">
              <mark v-if="chunk.highlighted" class="gs-mark">{{ chunk.text }}</mark>
              <template v-else>{{ chunk.text }}</template>
            </template>
          </span>
        </template>
      </span>
    </span>

    <!-- Trailing status badge or action hint -->
    <span class="flex shrink-0 items-center gap-space-2">
      <Badge
        v-if="item.badge"
        variant="status"
        :data-tone="item.badge.tone"
        class="gs-status-pill"
      >
        {{ item.badge.label }}
      </Badge>
      <span
        v-else-if="item.open_hint && compact"
        class="tone-surface inline-flex shrink-0 items-center rounded-pill px-space-2 py-0.5 text-caption font-medium"
        data-tone="brand"
      >
        所属客户
      </span>
      <span
        v-else-if="item.open_hint"
        class="text-caption text-muted-foreground"
      >
        {{ item.open_hint }}
      </span>
      <CornerDownLeft
        v-if="active && !compact"
        class="hidden size-3.5 shrink-0 text-brand sm:block"
        aria-hidden="true"
      />
    </span>
  </button>
</template>

<style scoped lang="scss">
.gs-result-row {
  transition: background-color var(--duration-fast) var(--ease-standard);
  min-height: var(--control-h-lg);
}

.gs-result-row--compact {
  background-color: hsl(var(--card));
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-lg);
  padding: var(--space-3);
}

.gs-result-avatar {
  width: 34px;
  height: 34px;
  font-size: var(--font-size-control-sm);
}

.gs-mark {
  background-color: color-mix(in srgb, hsl(var(--brand)) 16%, transparent);
  color: hsl(var(--brand));
  font-weight: 600;
  border-radius: 3px;
  padding: 0 2px;
}

.gs-status-pill {
  font-size: var(--font-size-caption);
  font-weight: 500;
}
</style>

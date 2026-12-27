<script setup lang="ts">
import { computed } from 'vue'
import { Building2, FileText, Receipt, TrendingUp, UserRound } from 'lucide-vue-next'
import { Badge } from '@/components/ui/badge'
import type { QuickSearchItem } from '@/schemas/globalSearch'
import { splitTextByRanges, type TextHighlightChunk } from './highlightText'

interface MobileMetaSegment {
  chunks: TextHighlightChunk[]
  mono: boolean
}

const props = defineProps<{
  item: QuickSearchItem
}>()

const emit = defineEmits<{
  select: []
}>()

const titleChunks = computed(() => splitTextByRanges(props.item.title, props.item.title_highlights))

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

/**
 * Curate a strict single-line mobile subtitle:
 * - Contacts keep the masked phone pinned on the right so a long customer name never clips the number.
 * - Contracts & invoices lead with their document code inline (matching Mockup 4) and omit duplicated title text.
 * - Customers surface matched alias inline only when the alias carried the match.
 * - Opportunities omit a leading customer segment already contained in the title.
 */
const mobileSubtitle = computed<{
  leadingCode: TextHighlightChunk[] | null
  primarySegments: MobileMetaSegment[]
  pinnedPhone: TextHighlightChunk[] | null
}>(() => {
  const item = props.item
  const rawSegments = item.subtitle_parts
    .map(seg => ({
      rawText: seg.text.trim(),
      mono: seg.mono,
      chunks: splitTextByRanges(seg.text, seg.highlights),
    }))
    .filter(seg => seg.rawText.length > 0)

  if (item.entity_type === 'contact') {
    const phoneSeg = rawSegments.find(seg => seg.mono)
    const textSegs = rawSegments
      .filter(seg => !seg.mono)
      .slice(0, 2)
      .map(seg => ({ chunks: seg.chunks, mono: false }))
    return {
      leadingCode: null,
      primarySegments: textSegs,
      pinnedPhone: phoneSeg ? phoneSeg.chunks : null,
    }
  }

  if (item.entity_type === 'contract' || item.entity_type === 'invoice') {
    const codeChunks =
      item.code !== null && item.code !== undefined && item.code !== ''
        ? splitTextByRanges(item.code, item.code_highlights)
        : null
    const titleLower = item.title.trim().toLowerCase()
    const nonDuplicate = rawSegments.filter(seg => {
      const segLower = seg.rawText.toLowerCase()
      return (
        segLower !== titleLower &&
        !titleLower.startsWith(segLower) &&
        !segLower.startsWith(titleLower)
      )
    })
    const amountSeg = nonDuplicate.find(seg => seg.mono || seg.rawText.startsWith('¥'))
    const titleOrCodeMatched = item.title_highlights.length > 0 || item.code_highlights.length > 0
    const matchedContextSeg = !titleOrCodeMatched
      ? nonDuplicate.find(seg => seg !== amountSeg && seg.chunks.some(chunk => chunk.highlighted))
      : undefined
    const chosen: MobileMetaSegment[] = []
    if (amountSeg) {
      chosen.push({ chunks: amountSeg.chunks, mono: amountSeg.mono })
    }
    if (matchedContextSeg) {
      chosen.push({ chunks: matchedContextSeg.chunks, mono: matchedContextSeg.mono })
    }
    if (chosen.length === 0 && nonDuplicate[0]) {
      chosen.push({ chunks: nonDuplicate[0].chunks, mono: nonDuplicate[0].mono })
    }
    return {
      leadingCode: codeChunks,
      primarySegments: chosen,
      pinnedPhone: null,
    }
  }

  if (item.entity_type === 'opportunity') {
    const titleLower = item.title.trim().toLowerCase()
    const filtered = rawSegments
      .filter((seg, idx) => {
        if (!seg.rawText) return false
        if (idx === 0 && titleLower.includes(seg.rawText.toLowerCase())) return false
        return true
      })
      .slice(0, 3)
      .map(seg => ({ chunks: seg.chunks, mono: seg.mono }))
    return {
      leadingCode: null,
      primarySegments: filtered.length > 0 ? filtered : rawSegments.slice(0, 2).map(s => ({ chunks: s.chunks, mono: s.mono })),
      pinnedPhone: null,
    }
  }

  // Customer
  const segments: MobileMetaSegment[] = []
  const hasAliasMatch =
    item.matched_alias !== null &&
    item.matched_alias !== undefined &&
    item.matched_alias !== '' &&
    item.matched_alias_highlights.length > 0 &&
    item.title_highlights.length === 0
  if (hasAliasMatch && item.matched_alias !== null && item.matched_alias !== undefined) {
    segments.push({
      chunks: [{ text: '别名 ', highlighted: false }, ...splitTextByRanges(item.matched_alias, item.matched_alias_highlights)],
      mono: false,
    })
  }
  for (const seg of rawSegments.slice(0, hasAliasMatch ? 2 : 3)) {
    segments.push({ chunks: seg.chunks, mono: seg.mono })
  }
  return {
    leadingCode: null,
    primarySegments: segments,
    pinnedPhone: null,
  }
})
</script>

<template>
  <button
    type="button"
    role="option"
    aria-selected="false"
    class="gs-m-card flex w-full items-center gap-space-3 px-space-3 py-space-3 text-left"
    @click="emit('select')"
  >
    <!-- Leading soft-tinted avatar -->
    <span
      class="gs-m-card__avatar tone-surface flex shrink-0 items-center justify-center font-semibold select-none"
      :class="item.entity_type === 'contact' ? 'rounded-full' : 'rounded-xl'"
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

    <!-- Strict 2-line content column -->
    <span class="min-w-0 flex-1">
      <span class="flex min-w-0 items-center gap-1.5">
        <span class="min-w-0 truncate text-body font-semibold text-foreground">
          <template v-for="(chunk, idx) in titleChunks" :key="idx">
            <mark v-if="chunk.highlighted" class="gs-m-mark">{{ chunk.text }}</mark>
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
      </span>

      <span
        v-if="
          mobileSubtitle.leadingCode !== null ||
          mobileSubtitle.primarySegments.length > 0 ||
          mobileSubtitle.pinnedPhone !== null
        "
        class="mt-0.5 flex min-w-0 items-center gap-1 text-caption text-muted-foreground"
      >
        <span
          v-if="mobileSubtitle.leadingCode !== null"
          class="shrink-0 font-mono tabular-nums"
        >
          <template v-for="(chunk, idx) in mobileSubtitle.leadingCode" :key="idx">
            <mark v-if="chunk.highlighted" class="gs-m-mark">{{ chunk.text }}</mark>
            <template v-else>{{ chunk.text }}</template>
          </template>
        </span>

        <span
          v-if="mobileSubtitle.leadingCode !== null && mobileSubtitle.primarySegments.length > 0"
          class="shrink-0 text-muted-foreground/50"
          aria-hidden="true"
        >
          ·
        </span>

        <span
          v-if="mobileSubtitle.primarySegments.length > 0"
          class="min-w-0 truncate"
        >
          <template v-for="(seg, segIdx) in mobileSubtitle.primarySegments" :key="segIdx">
            <span v-if="segIdx > 0" class="text-muted-foreground/50" aria-hidden="true"> · </span>
            <span :class="seg.mono ? 'font-mono tabular-nums' : ''">
              <template v-for="(chunk, idx) in seg.chunks" :key="idx">
                <mark v-if="chunk.highlighted" class="gs-m-mark">{{ chunk.text }}</mark>
                <template v-else>{{ chunk.text }}</template>
              </template>
            </span>
          </template>
        </span>

        <span
          v-if="mobileSubtitle.pinnedPhone !== null && mobileSubtitle.primarySegments.length > 0"
          class="shrink-0 text-muted-foreground/50"
          aria-hidden="true"
        >
          ·
        </span>

        <span
          v-if="mobileSubtitle.pinnedPhone !== null"
          class="shrink-0 font-mono tabular-nums"
        >
          <template v-for="(chunk, idx) in mobileSubtitle.pinnedPhone" :key="idx">
            <mark v-if="chunk.highlighted" class="gs-m-mark">{{ chunk.text }}</mark>
            <template v-else>{{ chunk.text }}</template>
          </template>
        </span>
      </span>
    </span>

    <!-- Trailing compact status badge or contact 所属客户 pill -->
    <span class="flex shrink-0 items-center">
      <Badge
        v-if="item.badge"
        variant="status"
        :data-tone="item.badge.tone"
        class="gs-m-card__badge"
      >
        {{ item.badge.label }}
      </Badge>
      <span
        v-else-if="item.open_hint"
        class="tone-surface inline-flex shrink-0 items-center rounded-pill px-space-2 py-1 text-caption font-medium"
        data-tone="brand"
      >
        所属客户
      </span>
    </span>
  </button>
</template>

<style scoped lang="scss">
.gs-m-card {
  min-height: 60px;
  border-radius: var(--mobile-panel-radius, var(--radius-lg));
  border: 1px solid var(--hairline);
  background: hsl(var(--card));
  box-shadow: var(--mobile-card-shadow, var(--shadow-1));
  touch-action: manipulation;
  user-select: none;
  -webkit-tap-highlight-color: transparent;
  transition:
    transform var(--duration-base) var(--ease-standard),
    background-color var(--duration-base) var(--ease-standard);

  &:active {
    transform: scale(var(--press-scale));
    background: hsl(var(--accent));
  }
}

.gs-m-card__avatar {
  width: 38px;
  height: 38px;
  font-size: var(--font-size-body);
}

.gs-m-card__badge {
  font-size: var(--font-size-caption);
  font-weight: 500;
}

.gs-m-mark {
  background-color: color-mix(in srgb, hsl(var(--brand)) 16%, transparent);
  color: hsl(var(--brand));
  font-weight: 600;
  border-radius: 3px;
  padding: 0 2px;
}
</style>

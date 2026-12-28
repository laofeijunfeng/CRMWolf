<script setup lang="ts">
import { computed } from 'vue'
import { MobileMonogram, StatusBadge } from '@/components/crmwolf'
import type { QuickSearchItem } from '@/schemas/globalSearch'
import { getEntityIcon } from '@/utils/entityIcons'
import GlobalSearchHighlight from './GlobalSearchHighlight.vue'
import { splitTextByRanges, type TextHighlightChunk } from './highlightText'
import { resolveSearchBadgeProps } from './useGlobalSearchSession'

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

const isMonogramEntity = computed(
  () => props.item.entity_type === 'customer' || props.item.entity_type === 'contact',
)

const entityIcon = computed(() => getEntityIcon(props.item.entity_type))
const badgeProps = computed(() => (props.item.badge ? resolveSearchBadgeProps(props.item.badge) : null))

/**
 * Curate a strict single-line mobile subtitle:
 * - Contacts keep the masked phone pinned on the right so a long customer name never clips the number.
 * - Contracts & invoices lead with their document code inline and omit duplicated title text.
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
    <!-- Leading neutral monogram or unified entity icon -->
    <MobileMonogram
      v-if="isMonogramEntity"
      :name="item.title"
      tone="neutral"
    />
    <span
      v-else
      class="gs-m-card__icon flex shrink-0 items-center justify-center bg-surface-inset text-muted-foreground select-none"
      aria-hidden="true"
    >
      <component :is="entityIcon" class="size-icon-lg" />
    </span>

    <!-- Strict 2-line content column -->
    <span class="min-w-0 flex-1">
      <span class="flex min-w-0 items-center gap-space-2">
        <span class="min-w-0 truncate text-body font-semibold text-foreground">
          <GlobalSearchHighlight :text="item.title" :ranges="item.title_highlights" />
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
        class="mt-0.5 flex min-w-0 items-center gap-space-1 text-caption text-muted-foreground"
      >
        <span
          v-if="mobileSubtitle.leadingCode !== null"
          class="shrink-0 font-mono tabular-nums"
        >
          <GlobalSearchHighlight :chunks="mobileSubtitle.leadingCode" />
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
              <GlobalSearchHighlight :chunks="seg.chunks" />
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
          <GlobalSearchHighlight :chunks="mobileSubtitle.pinnedPhone" />
        </span>
      </span>
    </span>

    <!-- Trailing compact status badge or contact 所属客户 pill -->
    <span class="flex shrink-0 items-center">
      <StatusBadge
        v-if="badgeProps"
        :type="badgeProps.type"
        :status="badgeProps.status"
        :label="badgeProps.label"
        size="small"
      />
      <span
        v-else-if="item.open_hint"
        class="tone-surface inline-flex shrink-0 items-center rounded-pill px-space-2 py-space-1 text-caption font-medium"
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
  border-radius: var(--mobile-card-radius, var(--radius-xl));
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
    background: var(--wash-hover);
  }
}

.gs-m-card__icon {
  width: var(--mobile-avatar-size, 44px);
  height: var(--mobile-avatar-size, 44px);
  border-radius: 13px;
}
</style>

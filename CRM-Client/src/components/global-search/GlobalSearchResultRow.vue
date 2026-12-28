<script setup lang="ts">
import { computed } from 'vue'
import { CornerDownLeft } from 'lucide-vue-next'
import { PersonAvatar, StatusBadge } from '@/components/crmwolf'
import { CommandItem } from '@/components/ui/command'
import type { QuickSearchItem } from '@/schemas/globalSearch'
import { getEntityIcon } from '@/utils/entityIcons'
import GlobalSearchHighlight from './GlobalSearchHighlight.vue'
import { resolveSearchBadgeProps } from './useGlobalSearchSession'

const props = defineProps<{
  item: QuickSearchItem
  active: boolean
  optionId?: string
}>()

const emit = defineEmits<{
  select: []
  hover: []
}>()

const entityIcon = computed(() => getEntityIcon(props.item.entity_type))
const commandValue = computed(() => `quick:${props.item.entity_type}:${props.item.entity_id}`)
const badgeProps = computed(() => (props.item.badge ? resolveSearchBadgeProps(props.item.badge) : null))
</script>

<template>
  <CommandItem
    :id="optionId"
    :value="commandValue"
    :data-active="active ? 'true' : undefined"
    class="gs-result-row group flex w-full cursor-pointer items-center gap-space-3 rounded-lg px-space-3 py-space-2 text-left text-body data-[highlighted]:bg-transparent data-[highlighted]:text-inherit"
    :class="active ? 'bg-wash-selected data-[highlighted]:bg-wash-selected' : 'hover:bg-wash-hover'"
    @select.prevent="emit('select')"
    @mouseenter="emit('hover')"
  >
    <!-- Leading person avatar (contacts) or neutral unified entity icon -->
    <PersonAvatar
      v-if="item.entity_type === 'contact'"
      :name="item.title"
      size="sm"
      :show-name="false"
    />
    <span
      v-else
      class="flex size-control shrink-0 items-center justify-center rounded-md bg-surface-inset text-muted-foreground select-none"
      aria-hidden="true"
    >
      <component :is="entityIcon" class="size-icon-sm" />
    </span>

    <!-- Main text block -->
    <span class="min-w-0 flex-1">
      <span class="flex flex-wrap items-center gap-x-space-2 gap-y-space-1">
        <span class="truncate text-body font-medium text-foreground">
          <GlobalSearchHighlight :text="item.title" :ranges="item.title_highlights" />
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
          <GlobalSearchHighlight :text="item.matched_alias" :ranges="item.matched_alias_highlights" />
        </span>

        <span
          v-if="item.code"
          class="inline-flex shrink-0 items-center rounded-sm border border-border bg-muted/60 px-space-1 py-0.5 font-mono text-caption text-muted-foreground tabular-nums"
        >
          <GlobalSearchHighlight :text="item.code" :ranges="item.code_highlights" />
        </span>
      </span>

      <span
        v-if="item.subtitle_parts.length > 0"
        class="mt-0.5 flex flex-wrap items-center gap-x-space-1 text-caption text-muted-foreground"
      >
        <template v-for="(seg, segIdx) in item.subtitle_parts" :key="segIdx">
          <span v-if="segIdx > 0" class="text-muted-foreground/60" aria-hidden="true">·</span>
          <span :class="seg.mono ? 'font-mono tabular-nums' : 'truncate'">
            <GlobalSearchHighlight :text="seg.text" :ranges="seg.highlights" />
          </span>
        </template>
      </span>
    </span>

    <!-- Trailing status badge or action hint -->
    <span class="flex shrink-0 items-center gap-space-2">
      <StatusBadge
        v-if="badgeProps"
        :type="badgeProps.type"
        :status="badgeProps.status"
        :label="badgeProps.label"
        size="small"
      />
      <span
        v-else-if="item.open_hint"
        class="text-caption text-muted-foreground"
      >
        {{ item.open_hint }}
      </span>
      <CornerDownLeft
        v-if="active"
        class="size-icon-xs shrink-0 text-brand"
        aria-hidden="true"
      />
    </span>
  </CommandItem>
</template>

<style scoped lang="scss">
.gs-result-row {
  transition: background-color var(--duration-base) var(--ease-standard);
  min-height: var(--control-h-lg);
}
</style>

<script setup lang="ts">
import { computed } from 'vue'
import { CornerDownLeft, Sparkles } from 'lucide-vue-next'
import { PersonAvatar } from '@/components/crmwolf'
import { CommandItem } from '@/components/ui/command'
import type { ActivitySearchItem } from '@/schemas/globalSearch'
import { getEntityIcon } from '@/utils/entityIcons'
import GlobalSearchHighlight from './GlobalSearchHighlight.vue'

const props = defineProps<{
  item: ActivitySearchItem
  active: boolean
  optionId?: string
}>()

const emit = defineEmits<{
  select: []
  hover: []
}>()

const customerIcon = getEntityIcon('customer')
const commandValue = computed(() => `activity:${props.item.activity_id}`)

const occurredDate = computed(() => {
  const raw = props.item.occurred_at
  if (!raw) return ''
  return raw.slice(0, 10)
})
</script>

<template>
  <CommandItem
    :id="optionId"
    :value="commandValue"
    :data-active="active ? 'true' : undefined"
    class="gs-activity-row flex w-full cursor-pointer flex-col items-stretch gap-space-2 rounded-lg px-space-3 py-space-3 text-left text-body data-[highlighted]:bg-transparent data-[highlighted]:text-inherit"
    :class="active ? 'bg-wash-selected data-[highlighted]:bg-wash-selected' : 'hover:bg-wash-hover'"
    @select.prevent="emit('select')"
    @mouseenter="emit('hover')"
  >
    <div class="flex w-full items-center justify-between gap-space-2">
      <div class="flex min-w-0 items-center gap-space-2">
        <span
          class="flex size-control-sm shrink-0 items-center justify-center rounded-md bg-surface-inset text-muted-foreground select-none"
          aria-hidden="true"
        >
          <component :is="customerIcon" class="size-icon-xs" />
        </span>
        <span class="truncate text-body font-medium text-foreground">
          {{ item.customer_name }}
        </span>
        <span
          class="tone-surface inline-flex shrink-0 items-center rounded-sm px-space-2 py-0.5 text-caption font-medium"
          :data-tone="item.is_meeting ? 'info' : 'neutral'"
        >
          {{ item.activity_kind_label }}
        </span>
        <span
          v-if="item.match_source === 'semantic'"
          class="tone-surface inline-flex shrink-0 items-center gap-space-1 rounded-sm px-space-2 py-0.5 text-caption font-medium"
          data-tone="brand"
        >
          <Sparkles class="size-icon-xs" aria-hidden="true" />
          语义相近
        </span>
      </div>

      <div class="flex shrink-0 items-center gap-space-2 text-caption text-muted-foreground tabular-nums">
        <span>{{ occurredDate }}</span>
        <PersonAvatar
          v-if="item.author_name"
          :name="item.author_name"
          size="xs"
        />
        <CornerDownLeft
          v-if="active"
          class="size-icon-xs shrink-0 text-brand"
          aria-hidden="true"
        />
      </div>
    </div>

    <p class="gs-activity-snippet line-clamp-2 text-body text-muted-foreground">
      <GlobalSearchHighlight :text="item.snippet" :terms="item.highlight_terms" />
    </p>
  </CommandItem>
</template>

<style scoped lang="scss">
.gs-activity-row {
  transition: background-color var(--duration-base) var(--ease-standard);
}

.gs-activity-snippet {
  margin: 0;
  line-height: var(--line-height-body);
}
</style>

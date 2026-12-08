<script setup lang="ts">
import { cn } from '@/lib/utils'

interface Props {
  title?: string | undefined
  class?: string | undefined
  headerClass?: string | undefined
  contentClass?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  title: undefined,
  class: undefined,
  headerClass: undefined,
  contentClass: undefined,
})
</script>

<template>
  <section :class="cn('overflow-hidden rounded-lg border border-hairline bg-card shadow-1', props.class)">
    <header
      v-if="title !== undefined || Boolean($slots['header']) || Boolean($slots['action'])"
      :class="cn('flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3', props.headerClass)"
    >
      <slot name="header">
        <h3 class="m-0 text-body font-semibold text-foreground">{{ title }}</h3>
      </slot>
      <div v-if="Boolean($slots['action'])" class="flex shrink-0 items-center gap-space-2">
        <slot name="action" />
      </div>
    </header>
    <div :class="cn('flex flex-col gap-space-4 p-space-4', props.contentClass)">
      <slot />
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar'
import {
  getPersonAvatarMonogram,
  getPersonAvatarTone,
  normalizePersonAvatarName,
  type PersonAvatarTone,
} from '@/utils/personAvatar'

const props = withDefaults(defineProps<{
  name?: string | null | undefined
  avatarUrl?: string | null | undefined
  seed?: string | number | null | undefined
  size?: 'xs' | 'sm' | 'base'
  tone?: 'auto' | PersonAvatarTone
  showName?: boolean
  emptyText?: string
}>(), {
  name: undefined,
  avatarUrl: undefined,
  seed: undefined,
  size: 'xs',
  tone: 'neutral',
  showName: true,
  emptyText: '-',
})

const displayName = computed<string>(() => normalizePersonAvatarName(props.name))
const monogram = computed<string>(() => getPersonAvatarMonogram(displayName.value))
const hasPerson = computed<boolean>(() => displayName.value !== '' && monogram.value !== '')
const resolvedAvatarUrl = computed<string>(() => (props.avatarUrl ?? '').trim())
const resolvedTone = computed<PersonAvatarTone>(() => {
  if (!hasPerson.value) return 'neutral'
  if (props.tone !== 'auto') return props.tone
  const effectiveSeed = props.seed !== null && props.seed !== undefined && String(props.seed).trim() !== ''
    ? props.seed
    : displayName.value
  return getPersonAvatarTone(effectiveSeed)
})
</script>

<template>
  <span v-if="!hasPerson" class="text-muted-foreground">{{ emptyText }}</span>
  <span v-else class="inline-flex min-w-0 max-w-full items-center gap-[var(--control-gap-md)]">
    <Avatar
      :size="size"
      shape="circle"
      :data-tone="resolvedTone"
      class="person-avatar-circle shrink-0 font-semibold leading-none select-none"
      :class="resolvedTone !== 'neutral' && 'tone-surface'"
      aria-hidden="true"
    >
      <AvatarImage v-if="resolvedAvatarUrl" :src="resolvedAvatarUrl" :alt="displayName" />
      <AvatarFallback
        class="person-avatar-fallback bg-transparent text-inherit font-semibold"
        :class="size === 'xs' ? 'person-avatar-fallback--xs' : 'text-[var(--font-size-caption)]'"
      >
        {{ monogram }}
      </AvatarFallback>
    </Avatar>
    <span v-if="showName" class="truncate">{{ displayName }}</span>
  </span>
</template>

<style scoped>
.person-avatar-circle {
  background-color: color-mix(in srgb, hsl(var(--foreground)) 7%, hsl(var(--muted)));
  color: hsl(var(--foreground));
  box-shadow: inset 0 0 0 1px var(--hairline);
}

.person-avatar-circle[data-tone]:not([data-tone='neutral']) {
  background-color: color-mix(in srgb, hsl(var(--tone)) var(--status-bg-mix), transparent);
  color: color-mix(in srgb, hsl(var(--tone)) var(--status-fg-mix), hsl(var(--foreground)));
  box-shadow: inset 0 0 0 1px color-mix(in srgb, hsl(var(--tone)) var(--status-border-mix), transparent);
}

.person-avatar-fallback--xs {
  font-size: calc(var(--font-size-caption) * 0.83);
  letter-spacing: -0.02em;
}
</style>

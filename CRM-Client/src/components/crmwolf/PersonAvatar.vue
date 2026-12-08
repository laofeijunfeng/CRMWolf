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
  showName?: boolean
  emptyText?: string
}>(), {
  name: undefined,
  avatarUrl: undefined,
  seed: undefined,
  size: 'xs',
  showName: true,
  emptyText: '-',
})

const displayName = computed<string>(() => normalizePersonAvatarName(props.name))
const monogram = computed<string>(() => getPersonAvatarMonogram(displayName.value))
const hasPerson = computed<boolean>(() => displayName.value !== '' && monogram.value !== '')
const resolvedAvatarUrl = computed<string>(() => (props.avatarUrl ?? '').trim())
const tone = computed<PersonAvatarTone>(() => {
  if (!hasPerson.value) return 'neutral'
  const effectiveSeed = props.seed !== null && props.seed !== undefined && String(props.seed).trim() !== ''
    ? props.seed
    : displayName.value
  return getPersonAvatarTone(effectiveSeed)
})
</script>

<template>
  <span v-if="!hasPerson" class="text-muted-foreground">{{ emptyText }}</span>
  <span v-else class="inline-flex min-w-0 max-w-full items-center gap-1.5">
    <Avatar
      :size="size"
      shape="circle"
      :data-tone="tone"
      class="person-avatar-circle tone-surface shrink-0 font-semibold leading-none select-none"
      aria-hidden="true"
    >
      <AvatarImage v-if="resolvedAvatarUrl" :src="resolvedAvatarUrl" :alt="displayName" />
      <AvatarFallback class="bg-transparent text-inherit text-[var(--font-size-caption)] font-semibold">
        {{ monogram }}
      </AvatarFallback>
    </Avatar>
    <span v-if="showName" class="truncate">{{ displayName }}</span>
  </span>
</template>

<style scoped>
.person-avatar-circle {
  background-color: color-mix(in srgb, hsl(var(--tone)) var(--status-bg-mix), transparent);
  color: color-mix(in srgb, hsl(var(--tone)) var(--status-fg-mix), hsl(var(--foreground)));
}
</style>

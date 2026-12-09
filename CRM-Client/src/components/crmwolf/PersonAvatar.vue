<script setup lang="ts">
import { computed } from 'vue'
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar'
import {
  getPersonAvatarMonogram,
  getPersonAvatarTone,
  normalizePersonAvatarName,
  type PersonAvatarTone,
} from '@/utils/personAvatar'

export interface PersonAvatarCompanion {
  name?: string | null | undefined
  avatarUrl?: string | null | undefined
  avatar_url?: string | null | undefined
  seed?: string | number | null | undefined
  id?: string | number | null | undefined
}

type PersonAvatarCompanionInput = PersonAvatarCompanion | string | null | undefined

interface ResolvedCompanion {
  name: string
  monogram: string
  avatarUrl: string
  tone: PersonAvatarTone
}

const props = withDefaults(defineProps<{
  name?: string | null | undefined
  avatarUrl?: string | null | undefined
  seed?: string | number | null | undefined
  companions?: readonly PersonAvatarCompanionInput[] | null | undefined
  size?: 'xs' | 'sm' | 'base'
  tone?: 'auto' | PersonAvatarTone
  showName?: boolean
  emptyText?: string
}>(), {
  name: undefined,
  avatarUrl: undefined,
  seed: undefined,
  companions: undefined,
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

const resolvedCompanions = computed<ResolvedCompanion[]>(() => {
  if (!hasPerson.value || props.companions === null || props.companions === undefined || props.companions.length === 0) return []
  const seen = new Set<string>([displayName.value])
  const list: ResolvedCompanion[] = []
  for (const item of props.companions) {
    if (item === null || item === undefined) continue
    const rawName = typeof item === 'string' ? item : item.name
    const normalized = normalizePersonAvatarName(rawName)
    if (normalized === '' || seen.has(normalized)) continue
    const itemMonogram = getPersonAvatarMonogram(normalized)
    if (itemMonogram === '') continue
    seen.add(normalized)
    const rawUrl = typeof item === 'string' ? '' : (item.avatarUrl ?? item.avatar_url ?? '').trim()
    const rawSeed = typeof item === 'string' ? normalized : (item.seed ?? item.id ?? normalized)
    const itemTone: PersonAvatarTone = props.tone === 'auto' ? getPersonAvatarTone(rawSeed) : props.tone
    list.push({
      name: normalized,
      monogram: itemMonogram,
      avatarUrl: rawUrl,
      tone: itemTone,
    })
  }
  return list
})

const secondAvatar = computed<ResolvedCompanion | null>(() => resolvedCompanions.value[0] ?? null)
const extraCount = computed<number>(() => resolvedCompanions.value.length)
const fullTooltip = computed<string | undefined>(() => {
  if (!hasPerson.value || extraCount.value === 0) return undefined
  return [displayName.value, ...resolvedCompanions.value.map((item) => item.name)].join('、')
})
</script>

<template>
  <span v-if="!hasPerson" class="text-muted-foreground">{{ emptyText }}</span>
  <span
    v-else
    class="inline-flex min-w-0 max-w-full items-center gap-[var(--control-gap-md)]"
    :title="fullTooltip"
  >
    <span class="person-avatar-stack inline-flex shrink-0 items-center" aria-hidden="true">
      <Avatar
        :size="size"
        shape="circle"
        :data-tone="resolvedTone"
        class="person-avatar-circle shrink-0 font-medium leading-none select-none"
        :class="resolvedTone !== 'neutral' && 'tone-surface'"
      >
        <AvatarImage v-if="resolvedAvatarUrl" :src="resolvedAvatarUrl" :alt="displayName" />
        <AvatarFallback
          class="person-avatar-fallback bg-transparent text-inherit font-medium"
          :class="size === 'xs' ? 'person-avatar-fallback--xs' : 'text-[var(--font-size-caption)]'"
        >
          {{ monogram }}
        </AvatarFallback>
      </Avatar>
      <Avatar
        v-if="secondAvatar"
        :size="size"
        shape="circle"
        :data-tone="secondAvatar.tone"
        class="person-avatar-circle person-avatar-circle--stacked shrink-0 font-medium leading-none select-none"
        :class="secondAvatar.tone !== 'neutral' && 'tone-surface'"
      >
        <AvatarImage v-if="secondAvatar.avatarUrl" :src="secondAvatar.avatarUrl" :alt="secondAvatar.name" />
        <AvatarFallback
          class="person-avatar-fallback bg-transparent text-inherit font-medium"
          :class="size === 'xs' ? 'person-avatar-fallback--xs' : 'text-[var(--font-size-caption)]'"
        >
          {{ secondAvatar.monogram }}
        </AvatarFallback>
      </Avatar>
    </span>
    <span v-if="showName" class="inline-flex min-w-0 items-baseline gap-[var(--control-gap-sm)]">
      <span class="truncate font-normal text-foreground">{{ displayName }}</span>
      <span
        v-if="extraCount > 0"
        class="shrink-0 font-normal tabular-nums text-foreground"
      >
        +{{ extraCount }}
      </span>
    </span>
  </span>
</template>

<style scoped>
.person-avatar-circle {
  background-color: color-mix(in srgb, hsl(var(--foreground)) 6%, hsl(var(--muted)));
  color: hsl(var(--foreground));
}

.person-avatar-circle--stacked {
  margin-left: -4px;
  position: relative;
  z-index: 1;
  background-color: color-mix(in srgb, hsl(var(--foreground)) 13%, hsl(var(--muted)));
}

.person-avatar-circle[data-tone]:not([data-tone='neutral']) {
  background-color: color-mix(in srgb, hsl(var(--tone)) var(--status-bg-mix), transparent);
  color: color-mix(in srgb, hsl(var(--tone)) var(--status-fg-mix), hsl(var(--foreground)));
  box-shadow: inset 0 0 0 1px color-mix(in srgb, hsl(var(--tone)) var(--status-border-mix), transparent);
}

.person-avatar-fallback--xs {
  font-size: var(--font-size-caption);
  letter-spacing: -0.02em;
}
</style>

<template>
  <div ref="sentinelRef" class="mobile-infinite-sentinel" aria-live="polite">
    <template v-if="loading">
      <div class="mobile-infinite-skeleton" aria-hidden="true">
        <div class="mobile-infinite-skeleton__row">
          <div class="mobile-infinite-skeleton__avatar" />
          <div class="mobile-infinite-skeleton__lines">
            <div class="mobile-infinite-skeleton__line mobile-infinite-skeleton__line--title" />
            <div class="mobile-infinite-skeleton__line mobile-infinite-skeleton__line--sub" />
          </div>
        </div>
      </div>
      <div class="mobile-infinite-caption">
        <Loader2 class="mobile-infinite-spinner" aria-hidden="true" />
        <span>正在加载下一页（{{ pageSize }}条）...</span>
      </div>
    </template>

    <template v-else-if="hasMore && !disabled">
      <Button
        type="button"
        variant="outline"
        size="sm"
        class="mobile-infinite-fallback"
        data-testid="mobile-infinite-load-more"
        @click="triggerIfEligible"
      >
        加载更多
      </Button>
    </template>

    <template v-else-if="!hasMore && total > 0">
      <div class="mobile-infinite-caption mobile-infinite-caption--done">
        {{ hideTotal ? '已加载全部' : `已展示全部 ${total} 条` }}
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Loader2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'

const props = withDefaults(
  defineProps<{
    hasMore: boolean
    loading: boolean
    total: number
    pageSize?: number
    disabled?: boolean
    hideTotal?: boolean
  }>(),
  {
    pageSize: 20,
    disabled: false,
    hideTotal: false,
  }
)

const emit = defineEmits<{
  'load-more': []
}>()

const sentinelRef = ref<HTMLElement | null>(null)
let observer: IntersectionObserver | null = null
let scrollRoot: HTMLElement | null = null

const SCROLLABLE_OVERFLOW_RE = /(auto|scroll|overlay)/
const ROOT_MARGIN_BOTTOM_PX = 200

const findScrollRoot = (el: HTMLElement): HTMLElement | null => {
  let parent = el.parentElement
  while (parent && parent !== document.body && parent !== document.documentElement) {
    const style = window.getComputedStyle(parent)
    if (SCROLLABLE_OVERFLOW_RE.test(style.overflowY)) {
      return parent
    }
    parent = parent.parentElement
  }
  return null
}

const isSentinelInRange = (): boolean => {
  const el = sentinelRef.value
  if (!el) return false
  const rect = el.getBoundingClientRect()
  if (scrollRoot) {
    const rootRect = scrollRoot.getBoundingClientRect()
    return rect.top <= rootRect.bottom + ROOT_MARGIN_BOTTOM_PX && rect.bottom >= rootRect.top
  }
  const viewportHeight = window.innerHeight || document.documentElement.clientHeight
  return rect.top <= viewportHeight + ROOT_MARGIN_BOTTOM_PX && rect.bottom >= 0
}

const triggerIfEligible = (): void => {
  if (props.disabled || props.loading || !props.hasMore) return
  emit('load-more')
}

const setupObserver = (): void => {
  if (observer) {
    observer.disconnect()
    observer = null
  }
  scrollRoot = null
  if (props.disabled || typeof IntersectionObserver === 'undefined' || !sentinelRef.value) {
    return
  }
  scrollRoot = findScrollRoot(sentinelRef.value)
  observer = new IntersectionObserver(
    entries => {
      if (entries.some(entry => entry.isIntersecting)) {
        triggerIfEligible()
      }
    },
    {
      root: scrollRoot,
      rootMargin: `0px 0px ${ROOT_MARGIN_BOTTOM_PX}px 0px`,
      threshold: 0.01,
    }
  )
  observer.observe(sentinelRef.value)
}

watch(
  () => [props.disabled, props.hasMore],
  () => {
    setupObserver()
  }
)

watch(
  () => props.loading,
  async (loading, prevLoading) => {
    if (prevLoading && !loading && props.hasMore && !props.disabled) {
      await nextTick()
      if (isSentinelInRange()) {
        triggerIfEligible()
      }
    }
  }
)

onMounted(() => {
  setupObserver()
})

onBeforeUnmount(() => {
  if (observer) {
    observer.disconnect()
    observer = null
  }
  scrollRoot = null
})
</script>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.mobile-infinite-sentinel {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: $space-3;
  padding: $space-3 0 $space-4;
  min-height: 24px;
}

.mobile-infinite-skeleton {
  width: 100%;
  padding: $space-4;
  border-radius: var(--mobile-card-radius, var(--radius-lg));
  background: hsl(var(--card));
  box-shadow: var(--mobile-card-shadow, var(--shadow-1));
}

.mobile-infinite-skeleton__row {
  display: flex;
  align-items: center;
  gap: $space-3;
}

.mobile-infinite-skeleton__avatar {
  width: var(--mobile-avatar-size, 34px);
  height: var(--mobile-avatar-size, 34px);
  border-radius: var(--radius-lg);
  background: hsl(var(--muted));
  animation: pulse 1.6s ease-in-out infinite;
  flex-shrink: 0;
}

.mobile-infinite-skeleton__lines {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: $space-2;
}

.mobile-infinite-skeleton__line {
  height: 12px;
  border-radius: var(--radius-sm);
  background: hsl(var(--muted));
  animation: pulse 1.6s ease-in-out infinite;

  &--title {
    width: 58%;
  }

  &--sub {
    width: 38%;
  }
}

.mobile-infinite-caption {
  display: inline-flex;
  align-items: center;
  gap: $space-2;
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;

  &--done {
    opacity: 0.78;
  }
}

.mobile-infinite-fallback {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: var(--touch-target);
  padding: 0 $space-4;
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-pill);
  background: transparent;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-weight: 500;
  cursor: pointer;
  transition: background-color var(--duration-base) var(--ease-standard),
    color var(--duration-base) var(--ease-standard);
  -webkit-tap-highlight-color: transparent;

  &:active {
    background: hsl(var(--muted));
    color: hsl(var(--foreground));
  }

  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: 2px;
  }
}

.mobile-infinite-spinner {
  width: var(--icon-xs);
  height: var(--icon-xs);
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

@keyframes pulse {
  0%,
  100% {
    opacity: 0.55;
  }
  50% {
    opacity: 1;
  }
}
</style>

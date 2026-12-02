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

    <template v-else-if="!hasMore && total > 0">
      <div class="mobile-infinite-caption mobile-infinite-caption--done">
        已展示全部 {{ total }} 条
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Loader2 } from 'lucide-vue-next'

const props = withDefaults(
  defineProps<{
    hasMore: boolean
    loading: boolean
    total: number
    pageSize?: number
    disabled?: boolean
  }>(),
  {
    pageSize: 20,
    disabled: false,
  }
)

const emit = defineEmits<{
  'load-more': []
}>()

const sentinelRef = ref<HTMLElement | null>(null)
let observer: IntersectionObserver | null = null

const triggerIfEligible = (): void => {
  if (props.disabled || props.loading || !props.hasMore) return
  emit('load-more')
}

const setupObserver = (): void => {
  if (observer) {
    observer.disconnect()
    observer = null
  }
  if (props.disabled || typeof IntersectionObserver === 'undefined' || !sentinelRef.value) {
    return
  }
  observer = new IntersectionObserver(
    entries => {
      if (entries.some(entry => entry.isIntersecting)) {
        triggerIfEligible()
      }
    },
    {
      root: null,
      rootMargin: '0px 0px 200px 0px',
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

onMounted(() => {
  setupObserver()
})

onBeforeUnmount(() => {
  if (observer) {
    observer.disconnect()
    observer = null
  }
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

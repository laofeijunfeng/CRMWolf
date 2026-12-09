<template>
  <div class="detail-sheet-mobile-bar">
    <Button
      type="button"
      variant="ghost"
      size="icon"
      class="detail-sheet-mobile-bar__back"
      :aria-label="backLabel"
      @click="emit('back')"
    >
      <ChevronLeft class="detail-sheet-mobile-bar__icon" aria-hidden="true" />
    </Button>
    <h2 class="detail-sheet-mobile-bar__title">{{ title }}</h2>
    <div v-if="$slots['right']" class="detail-sheet-mobile-bar__right">
      <slot name="right" />
    </div>
    <span v-else class="detail-sheet-mobile-bar__spacer" aria-hidden="true" />
  </div>
</template>

<script setup lang="ts">
import { ChevronLeft } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'

withDefaults(
  defineProps<{
    title: string
    backLabel?: string
  }>(),
  {
    backLabel: '返回',
  }
)

const emit = defineEmits<{
  back: []
}>()
</script>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.detail-sheet-mobile-bar {
  display: none;
}

@media (max-width: $bp-sm - 1) {
  .detail-sheet-mobile-bar {
    position: sticky;
    top: 0;
    z-index: 20;
    display: flex;
    align-items: center;
    gap: 10px;
    min-height: 52px;
    padding: 6px 16px;
    background: var(--surface-glass);
    backdrop-filter: blur(var(--surface-glass-blur));
    -webkit-backdrop-filter: blur(var(--surface-glass-blur));
    flex-shrink: 0;
  }

  .detail-sheet-mobile-bar__back {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 38px;
    height: 38px;
    min-width: 38px;
    min-height: 38px;
    padding: 0;
    border-radius: var(--radius-pill);
    border: 1px solid var(--hairline);
    background: hsl(var(--card));
    color: hsl(var(--foreground));
    box-shadow: var(--shadow-1);
    flex-shrink: 0;
    cursor: pointer;

    &::after {
      content: '';
      position: absolute;
      inset: -3px;
    }

    &:active {
      transform: scale(var(--press-scale));
    }

    &:focus-visible {
      outline: 2px solid hsl(var(--ring) / 0.5);
      outline-offset: 2px;
    }
  }

  .detail-sheet-mobile-bar__icon {
    width: 18px;
    height: 18px;
    stroke-width: 2;
  }

  .detail-sheet-mobile-bar__title {
    flex: 1;
    min-width: 0;
    margin: 0;
    text-align: center;
    font-size: var(--font-size-title);
    line-height: 1.3;
    font-weight: 600;
    color: hsl(var(--foreground));
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .detail-sheet-mobile-bar__right {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    justify-content: flex-end;
    min-width: 38px;
    flex-shrink: 0;
  }

  .detail-sheet-mobile-bar__spacer {
    width: 38px;
    height: 38px;
    flex-shrink: 0;
  }
}
</style>

<script setup lang="ts">
import { computed, ref, useSlots } from 'vue'
import DetailContextHeader from '@/components/crmwolf/DetailContextHeader.vue'
import type { DetailContextNode } from '@/types/detailContext'

interface Props {
  nodes: readonly DetailContextNode[]
  canGoBack: boolean
  showHeader?: boolean
}

const props = withDefaults(defineProps<Props>(), { showHeader: true })
const headerRef = ref<{ focusBackButton: () => void } | null>(null)
const slots = useSlots()

function focusBackButton(): void {
  headerRef.value?.focusBackButton()
}

defineExpose({ focusBackButton })

/**
 * 目录 / 焦点两个具名插槽（DealJourneyDetailHost）：单栏栈里依次排成一列；
 * 没给具名插槽时沿用默认插槽。
 */
const hasPanes = computed<boolean>(() => slots['directory'] !== undefined || slots['focus'] !== undefined)

const emit = defineEmits<{
  back: []
  close: []
  navigate: [index: number]
}>()
</script>

<template>
  <div class="detail-context-host" data-testid="detail-context-host">
    <DetailContextHeader
      v-if="props.showHeader"
      ref="headerRef"
      :nodes="props.nodes"
      :can-go-back="props.canGoBack"
      @back="emit('back')"
      @close="emit('close')"
      @navigate="emit('navigate', $event)"
    >
      <template v-if="$slots['mobile-right']" #mobile-right>
        <slot name="mobile-right" />
      </template>
    </DetailContextHeader>
    <div class="detail-context-host__body">
      <template v-if="hasPanes">
        <slot name="directory" />
        <slot name="focus" />
      </template>
      <slot v-else />
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.detail-context-host {
  display: flex;
  flex: 1;
  min-height: 0;
  flex-direction: column;
  overflow: hidden;
  background: hsl(var(--card));
}

.detail-context-host__body {
  display: flex;
  flex: 1;
  min-height: 0;
  flex-direction: column;
}

@media (max-width: $bp-sm - 1) {
  .detail-context-host {
    background: hsl(var(--background));
  }
}
</style>

<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'

interface Props {
  /** 是否处于刷新中 */
  active: boolean
  /** 延迟显示阈值（ms），避免快请求闪烁（遵循 motion-performance.md 300ms 预算） */
  delay?: number
  /** 供读屏播报的状态文案 */
  label?: string
}

const props = withDefaults(defineProps<Props>(), {
  delay: 280,
  label: '正在刷新…',
})

const visible = ref(false)
let delayTimer: ReturnType<typeof setTimeout> | null = null

const clearDelayTimer = (): void => {
  if (delayTimer !== null) {
    clearTimeout(delayTimer)
    delayTimer = null
  }
}

watch(
  () => props.active,
  (isActive) => {
    clearDelayTimer()
    if (!isActive) {
      visible.value = false
      return
    }
    if (props.delay <= 0) {
      visible.value = true
      return
    }
    delayTimer = setTimeout(() => {
      delayTimer = null
      if (props.active) {
        visible.value = true
      }
    }, props.delay)
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  clearDelayTimer()
})
</script>

<template>
  <!-- 不在刷新时整个锚点不渲染：0 高的元素在有 gap 的 flex 列里会白占一个间距 -->
  <div v-if="visible" class="refresh-progress-anchor" aria-hidden="true">
    <div class="refresh-progress-track">
      <div class="refresh-progress-bar" />
    </div>
  </div>
  <span v-if="active" class="sr-only" role="status" aria-live="polite">
    {{ label }}
  </span>
</template>

<style scoped lang="scss">
.refresh-progress-anchor {
  position: sticky;
  top: 0;
  left: 0;
  right: 0;
  height: 0;
  z-index: 30;
  pointer-events: none;
  overflow: visible;
}

.refresh-progress-track {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 2px;
  overflow: hidden;
  background: color-mix(in srgb, hsl(var(--brand)) 14%, transparent);
}

.refresh-progress-bar {
  width: 40%;
  height: 100%;
  border-radius: 9999px;
  background: hsl(var(--brand));
  animation: refresh-progress-slide 1.2s ease-in-out infinite;
  will-change: transform;
}

@keyframes refresh-progress-slide {
  0% {
    transform: translateX(-100%);
  }
  100% {
    transform: translateX(350%);
  }
}
</style>

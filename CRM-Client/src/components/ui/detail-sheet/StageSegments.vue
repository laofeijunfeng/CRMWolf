<script setup lang="ts">
/**
 * StageSegments - 采购阶段色块条（电脑端的业务旅程与商机详情）
 *
 * 横向等宽色块：走过的灰底带勾、当前蓝底白字、没到的浅灰；每段写「阶段名 赢率」。
 * 放不下时按最小宽度换行。能推进的那一段是按钮（发 select）。审批进度仍用 ProgressDots。
 */
import { Check } from 'lucide-vue-next'
import type { StageSegment } from './stageSegments'

interface Props {
  steps: StageSegment[]
  /** 无障碍名称，如「采购阶段进度」 */
  label?: string | undefined
  class?: string | undefined
}

withDefaults(defineProps<Props>(), {
  label: undefined,
  class: undefined,
})

const emit = defineEmits<{
  select: [index: number]
}>()
</script>

<template>
  <ol :class="['segs', $props.class]" :aria-label="label">
    <li v-for="(step, index) in steps" :key="step.key ?? index" class="segs__item">
      <component
        :is="step.clickable === true ? 'button' : 'span'"
        :type="step.clickable === true ? 'button' : undefined"
        class="seg"
        :class="`seg--${step.state}`"
        :aria-current="step.state === 'current' ? 'step' : undefined"
        @click="step.clickable === true && emit('select', index)"
      >
        <Check v-if="step.state === 'done'" class="seg__check" aria-hidden="true" />
        <span class="seg__label">{{ step.percent ? `${step.label} ${step.percent}` : step.label }}</span>
      </component>
    </li>
  </ol>
</template>

<style scoped lang="scss">
.segs {
  display: grid;
  /* 112px 刚好放得下「勾 + 四字阶段名 + 赢率」，八个阶段在单栏抽屉里仍是一行；再多就换行 */
  grid-template-columns: repeat(auto-fit, minmax(112px, 1fr));
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.segs__item {
  min-width: 0;
}

.seg {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  width: 100%;
  height: 100%;
  min-height: var(--control-h-md);
  padding: 4px 6px;
  border: 0;
  border-radius: var(--radius-md);
  background: var(--surface-inset);
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-control-sm);
  line-height: var(--line-height-body);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  text-align: center;
}

.seg__label {
  min-width: 0;
  overflow-wrap: anywhere;
}

.seg__check {
  width: var(--icon-xs);
  height: var(--icon-xs);
  flex: none;
}

.seg--done {
  background: hsl(var(--muted));
  color: hsl(var(--foreground));
}

.seg--current {
  background: hsl(var(--brand));
  color: hsl(var(--brand-foreground));
  font-weight: 600;
}

button.seg {
  cursor: pointer;
  transition: background-color var(--duration-base) var(--ease-standard), color var(--duration-base) var(--ease-standard);

  &:hover {
    background: var(--wash-selected);
    color: hsl(var(--foreground));
  }
}
</style>

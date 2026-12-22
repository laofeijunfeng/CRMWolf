<script setup lang="ts">
/**
 * ProgressDots - 流程轨：全系统唯一的「流程」原件
 *
 * 横向一行：10px 圆点 + 名称 + 2px 连接线（放不下换行）。走过的实心前景色、连线也是前景色；
 * 当前 = 品牌色 + 3px 光晕、名称 600；没到 = 空心描边；驳回 = 红。
 * 采购阶段（OpportunityStageStepper 嵌入形态）和审批进度（所有单据抽屉、业务旅程、回款计划、审批中心、手机卡）
 * 画的都是它——阶段可点时步骤是按钮（发 select），审批只读。
 */
import type { ProgressDotStep } from './progressDots'

interface Props {
  steps: ProgressDotStep[]
  /** 无障碍名称，如「采购阶段进度」「审批进度」 */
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

/** 第一个没走到的步骤：它前面的连线都算走过 */
const doneUpTo = (steps: ProgressDotStep[]): number => {
  const index = steps.findIndex(step => step.state === 'current' || step.state === 'todo' || step.state === undefined)
  return index === -1 ? steps.length : index
}

const stateClass = (step: ProgressDotStep): Record<string, boolean> => ({
  'step--done': step.state === 'done',
  'step--now': step.state === 'current',
  'step--rejected': step.state === 'rejected',
})
</script>

<template>
  <div :class="['steps', $props.class]" role="list" :aria-label="label">
    <template v-for="(step, index) in steps" :key="step.key ?? index">
      <!-- 可点的步骤（采购阶段的下一步）：整步是一个按钮 -->
      <span
        v-if="step.clickable === true"
        class="step step--button"
        :class="stateClass(step)"
        role="listitem"
        :aria-current="step.state === 'current' ? 'step' : undefined"
      >
        <button type="button" class="step__hit" @click="emit('select', index)">
          <i aria-hidden="true" />
          <span class="step__label">{{ step.label }}</span>
        </button>
      </span>
      <span
        v-else
        class="step"
        :class="stateClass(step)"
        role="listitem"
        :aria-current="step.state === 'current' ? 'step' : undefined"
      >
        <i aria-hidden="true" />
        <span class="step__label">{{ step.label }}</span>
      </span>
      <span
        v-if="index < steps.length - 1"
        class="step__bar"
        :class="{ 'is-done': index < doneUpTo(steps) }"
        aria-hidden="true"
      />
    </template>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.steps {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
  padding: 4px 0;
}

.step {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  font-weight: 400;
  color: hsl(var(--muted-foreground));
  white-space: nowrap;

  i {
    flex: none;
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: hsl(var(--card));
    box-shadow: inset 0 0 0 1px hsl(var(--muted-foreground));
  }
}

.step--done i {
  background: hsl(var(--foreground));
  box-shadow: none;
}

.step--now {
  color: hsl(var(--foreground));
  font-weight: 600;

  i {
    background: hsl(var(--brand));
    box-shadow: 0 0 0 3px hsl(var(--brand) / 0.18);
  }
}

.step--rejected {
  color: hsl(var(--status-danger));

  i {
    background: hsl(var(--status-danger));
    box-shadow: none;
  }
}

// 可点的步骤：按钮铺满整步、不带自己的外观；悬停 / 聚焦名称变深
.step--button {
  .step__hit {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 0;
    border: 0;
    background: transparent;
    color: inherit;
    font: inherit;
    cursor: pointer;
  }

  &:hover .step__label,
  &:focus-within .step__label {
    color: hsl(var(--foreground));
  }

  &:focus-within {
    outline: 2px solid hsl(var(--ring));
    outline-offset: 2px;
    border-radius: var(--radius-sm);
  }
}

.step__bar {
  flex: 1 1 0;
  min-width: 16px;
  height: 2px;
  background: hsl(var(--border));

  &.is-done {
    background: hsl(var(--foreground));
  }
}
</style>

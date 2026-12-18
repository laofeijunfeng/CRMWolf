<script setup lang="ts">
/**
 * ProgressDots - 只读进度点（审批节点横向摘要）
 *
 * 8px 圆点 + 节点名 + 发丝连接线；done=success，current=brand（外圈 3px 光晕），
 * todo=描边空点，rejected=danger。仅供只读场景，可操作竖向步骤保留 ApprovalProcessGeneric 默认形态。
 */
import type { ProgressDotStep } from './progressDots'

interface Props {
  steps: ProgressDotStep[]
  class?: string | undefined
}

withDefaults(defineProps<Props>(), {
  class: undefined,
})
</script>

<template>
  <div :class="['steps', $props.class]" role="list">
    <template v-for="(step, index) in steps" :key="step.key ?? index">
      <span
        class="step"
        :class="{
          'step--done': step.state === 'done',
          'step--now': step.state === 'current',
          'step--rejected': step.state === 'rejected',
        }"
        role="listitem"
        :aria-current="step.state === 'current' ? 'step' : undefined"
      >
        <i aria-hidden="true" />
        <span>{{ step.label }}</span>
      </span>
      <span v-if="index < steps.length - 1" class="step__bar" aria-hidden="true" />
    </template>
  </div>
</template>

<style scoped lang="scss">
.steps {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  padding: 8px 0 6px;
}

.step {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: var(--font-size-caption);
  line-height: 16px;
  color: hsl(var(--muted-foreground));
  white-space: nowrap;

  i {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    flex: none;
    background: var(--wash-hover);
    box-shadow: inset 0 0 0 1px hsl(var(--border));
  }
}

.step--done i {
  background: color-mix(in srgb, hsl(var(--foreground)) 58%, transparent);
  box-shadow: none;
}

.step--now {
  color: hsl(var(--foreground));
  font-weight: 500;

  i {
    background: hsl(var(--brand));
    box-shadow: 0 0 0 3px color-mix(in srgb, hsl(var(--brand)) 15%, transparent);
  }
}

.step--rejected {
  color: hsl(var(--status-danger));

  i {
    background: hsl(var(--status-danger));
    box-shadow: none;
  }
}

.step__bar {
  flex: 1 1 0;
  min-width: 16px;
  height: 1px;
  margin: 0 12px;
  background: var(--hairline);
}
</style>

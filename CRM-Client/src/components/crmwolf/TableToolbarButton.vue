<script setup lang="ts">
import type { HTMLAttributes } from 'vue'
import { Button } from '@/components/ui/button'
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '@/components/ui/tooltip'

defineOptions({
  inheritAttrs: false,
})

const props = withDefaults(defineProps<{
  active?: boolean
  count?: number
  iconOnly?: boolean | undefined
  tooltip?: string | undefined
  class?: HTMLAttributes['class']
}>(), {
  active: false,
  count: 0,
  iconOnly: false,
  tooltip: undefined,
  class: undefined,
})
</script>

<template>
  <Tooltip v-if="props.tooltip">
      <TooltipTrigger as-child>
        <Button
          v-bind="$attrs"
          type="button"
          variant="ghost"
          size="sm"
          :class="[
            'table-toolbar-button',
            {
              'table-toolbar-button-active': active,
              'table-toolbar-button--icon': iconOnly,
            },
            props.class,
          ]"
        >
          <slot />
          <span
            v-if="iconOnly && (active || props.count > 0)"
            class="table-toolbar-button-dot"
            aria-hidden="true"
          />
          <span v-else-if="!iconOnly && props.count > 0" class="table-toolbar-button-count">
            {{ props.count }}
          </span>
        </Button>
      </TooltipTrigger>
      <TooltipContent>{{ props.tooltip }}</TooltipContent>
    </Tooltip>

  <Button
    v-else
    v-bind="$attrs"
    type="button"
    variant="ghost"
    size="sm"
    :class="[
      'table-toolbar-button',
      {
        'table-toolbar-button-active': active,
        'table-toolbar-button--icon': iconOnly,
      },
      props.class,
    ]"
  >
    <slot />
    <span
      v-if="iconOnly && (active || props.count > 0)"
      class="table-toolbar-button-dot"
      aria-hidden="true"
    />
    <span v-else-if="!iconOnly && props.count > 0" class="table-toolbar-button-count">
      {{ props.count }}
    </span>
  </Button>
</template>

<style scoped lang="scss">
.table-toolbar-button {
  position: relative;
  height: 32px;
  min-width: auto;
  padding: 0 12px;
  gap: 5px;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-pill);
  background: var(--surface-glass);
  backdrop-filter: blur(var(--surface-glass-blur));
  -webkit-backdrop-filter: blur(var(--surface-glass-blur));
  font-size: var(--font-size-body);
  box-shadow: var(--shadow-1);
  transition: background-color var(--duration-base) var(--ease-standard), color var(--duration-base) var(--ease-standard), border-color var(--duration-base) var(--ease-standard), box-shadow var(--duration-base) var(--ease-standard);

  &:hover {
    background: hsl(var(--card));
    color: hsl(var(--foreground));
    box-shadow: var(--shadow-2);
  }
}

.table-toolbar-button-active {
  background: hsl(var(--brand) / 0.1);
  border-color: hsl(var(--brand) / 0.2);
  color: hsl(var(--brand));

  &:hover {
    background: hsl(var(--brand) / 0.15);
    color: hsl(var(--brand));
  }
}

.table-toolbar-button--icon {
  width: 32px;
  height: 32px;
  padding: 0;
  gap: 0;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-pill);
  background: var(--surface-glass);
  backdrop-filter: blur(var(--surface-glass-blur));
  color: hsl(var(--muted-foreground));
  box-shadow: var(--shadow-1);
  transition: background-color var(--duration-base) var(--ease-standard), color var(--duration-base) var(--ease-standard), border-color var(--duration-base) var(--ease-standard), box-shadow var(--duration-base) var(--ease-standard);

  &:hover {
    background: hsl(var(--card));
    color: hsl(var(--foreground));
    box-shadow: var(--shadow-2);
  }

  &.table-toolbar-button-active {
    background: hsl(var(--brand) / 0.1);
    border-color: hsl(var(--brand) / 0.2);
    color: hsl(var(--brand));

    &:hover {
      background: hsl(var(--brand) / 0.15);
      color: hsl(var(--brand));
    }
  }
}

.table-toolbar-button-dot {
  position: absolute;
  top: 4px;
  right: 4px;
  width: 6px;
  height: 6px;
  border-radius: 999px;
  background: hsl(var(--brand));
  box-shadow: 0 0 0 1.5px hsl(var(--card));
  pointer-events: none;
}

.table-toolbar-button-count {
  min-width: 16px;
  height: 16px;
  padding: 0 5px;
  border-radius: 999px;
  background: hsl(var(--brand));
  color: hsl(var(--primary-foreground));
  font-size: var(--font-size-caption);
  line-height: 16px;
  text-align: center;
}
</style>

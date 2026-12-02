<script setup lang="ts">
import type { HTMLAttributes } from 'vue'
import { Button } from '@/components/ui/button'
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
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
  <TooltipProvider v-if="props.tooltip" :delay-duration="250">
    <Tooltip>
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
  </TooltipProvider>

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
  height: 30px;
  min-width: auto;
  padding: 0 8px;
  gap: 5px;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-body);

  &:hover {
    background: var(--wash-hover);
    color: hsl(var(--foreground));
  }
}

.table-toolbar-button-active {
  background: var(--wash-hover);
  color: hsl(var(--brand));

  &:hover {
    background: var(--wash-selected);
    color: hsl(var(--brand));
  }
}

.table-toolbar-button--icon {
  width: 32px;
  height: 32px;
  padding: 0;
  gap: 0;
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-md);
  background: hsl(var(--card));
  color: hsl(var(--muted-foreground));
  box-shadow: var(--shadow-1);
  transition: background-color 150ms ease, color 150ms ease, border-color 150ms ease;

  &:hover {
    background: var(--wash-hover);
    color: hsl(var(--foreground));
    border-color: hsl(var(--border));
  }

  &.table-toolbar-button-active {
    background: hsl(var(--card));
    color: hsl(var(--foreground));

    &:hover {
      background: var(--wash-hover);
      color: hsl(var(--foreground));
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

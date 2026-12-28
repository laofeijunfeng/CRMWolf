<script setup lang="ts">
/**
 * DetailInfoCell - 信息条单格
 *
 * 标签 12/16 muted + 值 16/24 600 tabular + 次行 12/16 muted（可带 88×4 进度条）。
 * 值/次行支持插槽（`#value-<key>` / `#sub-<key>`），tone 经 data-tone 由 base.css 提供。
 */
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import type { DetailInfoItem } from './detailInfo'

interface Props {
  item: DetailInfoItem
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  class: undefined,
})

const displayValue = (item: DetailInfoItem): string | number =>
  item.value !== undefined && item.value !== null && item.value !== '' ? item.value : '-'

const hasSub = (item: DetailInfoItem): boolean =>
  (item.sub !== undefined && item.sub !== null && item.sub !== '') || item.progress !== undefined
</script>

<template>
  <div :class="cn('strip__cell', props.item.classes, props.class)" :data-testid="props.item.cellTestId">
    <span class="strip__k">{{ props.item.label }}</span>
    <Tooltip v-if="props.item.tooltip">
      <TooltipTrigger as-child>
        <span
          class="strip__v"
          :data-tone="props.item.tone"
          :class="props.item.valueClass"
          tabindex="0"
        >
          <slot :name="`value-${props.item.key}`">{{ displayValue(props.item) }}</slot>
        </span>
      </TooltipTrigger>
      <TooltipContent>{{ props.item.tooltip }}</TooltipContent>
    </Tooltip>
    <span
      v-else
      class="strip__v"
      :data-tone="props.item.tone"
      :class="props.item.valueClass"
    >
      <slot :name="`value-${props.item.key}`">{{ displayValue(props.item) }}</slot>
    </span>
    <span
      v-if="hasSub(props.item) || $slots[`sub-${props.item.key}`]"
      class="strip__s"
      :data-tone="props.item.subTone"
      :class="props.item.subClass"
    >
      <span v-if="props.item.progress !== undefined" class="bar" aria-hidden="true">
        <i :style="{ width: `${props.item.progress}%` }" />
      </span>
      <slot :name="`sub-${props.item.key}`">{{ props.item.sub }}</slot>
    </span>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.strip__cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  padding: 0 20px;
  color: hsl(var(--foreground));

  &:first-child {
    padding-left: 0;
  }

  & + & {
    border-left: 1px solid var(--hairline);
  }
}

.strip__k {
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
}

.strip__v {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: var(--font-size-body-strong);
  line-height: var(--line-height-body-strong);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.strip__s {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

// data-tone 由 base.css 提供 --tone；这里提升特异度，压过默认色
.strip__v[data-tone],
.strip__s[data-tone] {
  color: color-mix(in srgb, hsl(var(--tone)) var(--status-fg-mix), hsl(var(--foreground)));
}

.bar {
  position: relative;
  flex: none;
  width: 88px;
  height: 4px;
  border-radius: var(--radius-pill);
  background: var(--wash-hover);
  overflow: hidden;

  i {
    position: absolute;
    top: 0;
    bottom: 0;
    left: 0;
    border-radius: var(--radius-pill);
    background: color-mix(in srgb, hsl(var(--foreground)) 16%, transparent);
  }
}

// 两列模式（窄视口，或 DetailInfoStrip 容器查询收列）：每行第一格不留左内边距与竖线。
@mixin strip-cell-two-column-reset {
  .strip__cell {
    padding: 0 16px;

    &:nth-child(odd) {
      padding-left: 0;
      border-left: none;
    }
  }
}

@media (max-width: $bp-sm - 1) {
  @include strip-cell-two-column-reset;
}

@container (max-width: 679px) {
  @include strip-cell-two-column-reset;
}
</style>

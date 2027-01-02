<script setup lang="ts">
/**
 * DetailInfoCell - 摘要托盘里的一格
 *
 * 标签 12/16 muted + 值 16/24 600 tabular + 次行 12/16 muted；长值换行，不截断。
 * 值/次行支持插槽（`#value-<key>` / `#sub-<key>`），tone 经 data-tone 由 base.css 提供。
 */
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import type { DetailInfoItem, DetailInfoTone } from './detailInfo'

interface Props {
  item: DetailInfoItem
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  class: undefined,
})

const displayValue = (item: DetailInfoItem): string | number =>
  item.value !== undefined && item.value !== null && item.value !== '' ? item.value : '-'

/** neutral 就是默认字色，不走 data-tone 的灰 */
const toneOf = (tone: DetailInfoTone | undefined): DetailInfoTone | undefined => (tone === 'neutral' ? undefined : tone)

const hasSub = (item: DetailInfoItem): boolean =>
  item.sub !== undefined && item.sub !== null && item.sub !== ''
</script>

<template>
  <div :class="cn('strip__cell', props.item.classes, props.class)" :data-testid="props.item.cellTestId">
    <span class="strip__k">{{ props.item.label }}</span>
    <Tooltip v-if="props.item.tooltip">
      <TooltipTrigger as-child>
        <span
          class="strip__v"
          :data-tone="toneOf(props.item.tone)"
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
      :data-tone="toneOf(props.item.tone)"
      :class="props.item.valueClass"
    >
      <slot :name="`value-${props.item.key}`">{{ displayValue(props.item) }}</slot>
    </span>
    <span
      v-if="hasSub(props.item) || $slots[`sub-${props.item.key}`]"
      class="strip__s"
      :data-tone="toneOf(props.item.subTone)"
      :class="props.item.subClass"
    >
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
  color: hsl(var(--foreground));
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
}

.strip__s {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
}

// data-tone 由 base.css 提供 --tone；这里提升特异度，压过默认色
.strip__v[data-tone],
.strip__s[data-tone] {
  color: color-mix(in srgb, hsl(var(--tone)) var(--status-fg-mix), hsl(var(--foreground)));
}

// 桌面：托盘里的格子四边同一内边距，格间竖线；收成两列时从第二行起画横线
@media (min-width: $bp-sm) {
  .strip__cell {
    padding: $space-3 $space-4;

    & + & {
      border-left: 1px solid var(--hairline);
    }
  }

  .strip__v,
  .strip__s {
    flex-wrap: wrap;
    overflow-wrap: anywhere;
  }

  @container (max-width: 679px) {
    .strip__cell:nth-child(odd) {
      border-left: 0;
    }

    .strip__cell:nth-child(n + 3) {
      border-top: 1px solid var(--hairline);
    }
  }
}

// < 768px：旧信息条的两列——每行第一格不留左内边距与竖线
@media (max-width: $bp-sm - 1) {
  .strip__cell {
    padding: 0 $space-4;

    & + & {
      border-left: 1px solid var(--hairline);
    }

    &:nth-child(odd) {
      padding-left: 0;
      border-left: none;
    }
  }

  .strip__v,
  .strip__s {
    white-space: nowrap;
  }
}
</style>

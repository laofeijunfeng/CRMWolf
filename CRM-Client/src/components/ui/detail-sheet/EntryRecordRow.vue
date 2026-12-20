<script setup lang="ts">
/**
 * EntryRecordRow - 入口行原地展开块里的记录行（v3 方案 A，图 87–89）
 *
 * 40px 一行：左边 20px 小图标片 + 名称（14/500，截断），中间留白，
 * 右边靠右的灰字「编号 · 金额」+ 状态文字（按语义色，不用徽标）+ 16px 箭头。
 * 与入口行同宽同列、同底色：不套框、不缩进、行间不画线（发丝线只在展开块顶部，由 EntryRow 画）。
 * 悬停整行浅底；当前记录（右栏正打开的那条）`--wash-selected`；行尾操作 `#actions` 悬停 / 聚焦才出现，出现时顶替灰字与状态。
 *
 * 本组件只负责一行；整行点击 / Enter / Space 发 `open`。Esc 由宿主处理（先收起展开块）。
 */
import type { Component } from 'vue'
import { ChevronRight } from 'lucide-vue-next'
import type { StatusTone } from '@/utils/statusPresentation'
import { cn } from '@/lib/utils'

interface Props {
  icon?: Component | undefined
  label: string
  /** 右侧灰字「编号 · 金额」 */
  meta?: string | null | undefined
  status?: string | null | undefined
  tone?: StatusTone | undefined
  /** 右栏正打开的那条 */
  highlighted?: boolean | undefined
  ariaLabel?: string | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  icon: undefined,
  meta: undefined,
  status: undefined,
  tone: undefined,
  highlighted: false,
  ariaLabel: undefined,
  class: undefined,
})

const emit = defineEmits<{
  open: []
}>()

// 行里的按钮（#actions）自己处理点击，不冒泡成「打开」
const isNestedControl = (event: Event): boolean => {
  const target = event.target
  const current = event.currentTarget
  if (!(target instanceof HTMLElement) || !(current instanceof HTMLElement)) return false
  const nested = target.closest('button, a, [role="button"]')
  return nested !== null && nested !== current
}

const handleKeydown = (event: KeyboardEvent): void => {
  if (isNestedControl(event)) return
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault()
    emit('open')
  }
}
</script>

<template>
  <div
    :class="cn('erecord', { 'is-highlighted': props.highlighted, 'has-actions': !!$slots['actions'] }, props.class)"
    role="button"
    tabindex="0"
    :aria-label="props.ariaLabel ?? [props.label, props.meta, props.status].filter(Boolean).join('，')"
    :aria-current="props.highlighted ? 'true' : undefined"
    @click="!isNestedControl($event) && emit('open')"
    @keydown="handleKeydown"
  >
    <span class="erecord__icon" aria-hidden="true">
      <component :is="props.icon" v-if="props.icon" />
    </span>
    <span class="erecord__name">{{ props.label }}</span>
    <span class="erecord__facts">
      <span v-if="props.meta" class="erecord__meta">{{ props.meta }}</span>
      <span v-if="props.status" class="erecord__status" :data-tone="props.tone">{{ props.status }}</span>
    </span>
    <span v-if="$slots['actions']" class="erecord__acts" @keydown.esc.stop>
      <slot name="actions" />
    </span>
    <ChevronRight class="erecord__chev" aria-hidden="true" />
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.erecord {
  display: grid;
  grid-template-columns: var(--entry-record-icon) minmax(0, max-content) minmax(0, 1fr) auto 16px;
  align-items: center;
  gap: 8px;
  min-height: var(--entry-record-h);
  padding: 0 8px;
  position: relative;
  border-radius: var(--radius-md);
  cursor: pointer;
  transition: background-color var(--duration-base) var(--ease-standard);

  &:hover {
    background: var(--wash-hover);
  }

  &.is-highlighted {
    background: var(--wash-selected);
  }

  &:focus-visible {
    outline: 2px solid hsl(var(--brand));
    outline-offset: -2px;
  }

  // 行尾操作：悬停 / 聚焦才出现，绝对定位盖在灰字与状态的位置上（出现时它们隐藏）
  .erecord__acts {
    position: absolute;
    right: 24px;
    top: 50%;
    translate: 0 -50%;
    display: none;
    align-items: center;
    gap: 2px;
  }

  &.has-actions:hover .erecord__facts,
  &.has-actions:focus-within .erecord__facts {
    visibility: hidden;
  }

  &.has-actions:hover .erecord__acts,
  &.has-actions:focus-within .erecord__acts {
    display: inline-flex;
  }
}

.erecord__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--entry-record-icon);
  height: var(--entry-record-icon);
  flex: none;
  border-radius: var(--radius-sm);
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));

  svg {
    width: 12px;
    height: 12px;
  }
}

.erecord__name {
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 500;
  color: hsl(var(--foreground));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

// 右侧「编号 · 金额」+ 状态文字：固定落在第 4 列、靠右，箭头固定在第 5 列（与入口行的箭头同一列）
.erecord__facts {
  grid-column: 4;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
  min-width: 0;
  white-space: nowrap;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 400;
}

.erecord__meta {
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
}

.erecord__status {
  color: hsl(var(--status-neutral));

  &[data-tone='success'] {
    color: color-mix(in srgb, hsl(var(--status-success)) var(--status-fg-mix), hsl(var(--foreground)));
  }

  &[data-tone='warning'] {
    color: color-mix(in srgb, hsl(var(--status-warning)) var(--status-fg-mix), hsl(var(--foreground)));
  }

  &[data-tone='danger'] {
    color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  }

  &[data-tone='info'] {
    color: color-mix(in srgb, hsl(var(--status-info)) var(--status-fg-mix), hsl(var(--foreground)));
  }
}

.erecord__chev {
  grid-column: 5;
  width: var(--icon-sm);
  height: var(--icon-sm);
  color: hsl(var(--muted-foreground));
  flex: none;
}
</style>

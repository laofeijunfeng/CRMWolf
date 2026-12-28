<script setup lang="ts">
/**
 * EntityRow - 通用实体行（名称 + 副标题/标签 + 金额 + 状态 + 操作）
 *
 * interactive 时整行可点（role=button / Enter / Space），名称带 `detail-entity-link`
 * 供嵌套实体跳转；金额、状态、操作走插槽透传（ui 层不依赖 crmwolf）。
 */
interface Props {
  name: string
  sub?: string | null | undefined
  interactive?: boolean | undefined
  /** interactive 行的无障碍名称；缺省时读屏读名称文本 */
  ariaLabel?: string | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  sub: undefined,
  interactive: false,
  ariaLabel: undefined,
  class: undefined,
})

const emit = defineEmits<{
  click: []
}>()

const isNestedInteractive = (target: EventTarget | null, currentTarget: EventTarget | null): boolean => {
  if (!(target instanceof HTMLElement) || !(currentTarget instanceof HTMLElement)) return false
  if (target === currentTarget) return false
  const nested = target.closest('button, a, input, select, textarea, [role="button"], [role="link"]')
  return nested !== null && nested !== currentTarget
}

const handleClick = (event: MouseEvent): void => {
  if (isNestedInteractive(event.target, event.currentTarget)) return
  emit('click')
}

// 只在「整行自身」响应 Enter / Space；行内按钮与链接的键盘激活不能被 .prevent 吞掉。
const handleKeydown = (event: KeyboardEvent): void => {
  if (isNestedInteractive(event.target, event.currentTarget)) return
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault()
    emit('click')
  }
}
</script>

<template>
  <div
    :class="['entity-row', interactive && 'entity-row--interactive', props.class]"
    :role="interactive ? 'button' : undefined"
    :tabindex="interactive ? 0 : undefined"
    :aria-label="ariaLabel"
    @click="interactive && handleClick($event)"
    @keydown="interactive && handleKeydown($event)"
  >
    <slot name="icon" />
    <slot name="avatar" />
    <div class="entity-row__main">
      <slot name="name">
        <span class="entity-row__name" :class="{ 'detail-entity-link': interactive }">{{ name }}</span>
      </slot>
      <span v-if="sub" class="entity-row__sub">{{ sub }}</span>
    </div>
    <slot name="badges" />
    <slot name="amount" />
    <slot name="meta" />
    <div v-if="$slots['actions']" class="entity-row__acts">
      <slot name="actions" />
    </div>
  </div>
</template>

<style scoped lang="scss">
.entity-row {
  // 用 flex 而不是固定列数的 grid：未使用的插槽（图标 / 金额 / 状态 / 操作）不会留下空轨道与多余间距。
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 40px;
  padding: 2px 8px;
  border-radius: var(--radius-md);
  transition: background-color var(--duration-base) var(--ease-standard);

  &:hover {
    background: var(--wash-hover);
  }

  &:focus-visible {
    outline: 2px solid color-mix(in srgb, hsl(var(--ring)) 50%, transparent);
    outline-offset: 2px;
  }
}

.entity-row--interactive {
  cursor: pointer;
}

.entity-row__main {
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.entity-row__name {
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.detail-entity-link {
  display: inline-flex;
  width: 100%;
  min-width: 0;
  max-width: 100%;
  height: auto;
  min-height: 20px;
  white-space: normal;
  overflow-wrap: anywhere;
  justify-content: flex-start;
  text-align: left;
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;

  &:hover {
    color: hsl(var(--brand));
  }
}

.entity-row__sub {
  font-size: var(--font-size-caption);
  line-height: 16px;
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.entity-row__acts {
  display: flex;
  align-items: center;
  gap: 2px;
  flex: none;
  margin-right: -6px;

  :deep(button),
  :deep(a) {
    width: 28px;
    height: 28px;
    border: 0;
    border-radius: var(--radius-md);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    padding: 0;
    background: transparent;
    color: hsl(var(--muted-foreground));
    opacity: 0;
    cursor: pointer;
    transition:
      background-color var(--duration-base) var(--ease-standard),
      color var(--duration-base) var(--ease-standard),
      opacity var(--duration-base) var(--ease-standard);

    &:hover,
    &:focus-visible {
      background: var(--wash-hover);
      color: hsl(var(--foreground));
    }

    &:focus-visible {
      outline: 2px solid hsl(var(--ring) / 0.5);
      outline-offset: 2px;
    }

    &:disabled {
      cursor: not-allowed;
      pointer-events: none;
    }
  }
}

.entity-row:hover .entity-row__acts :deep(button),
.entity-row:hover .entity-row__acts :deep(a),
.entity-row:focus-within .entity-row__acts :deep(button),
.entity-row:focus-within .entity-row__acts :deep(a) {
  opacity: 1;
}

.entity-row:hover .entity-row__acts :deep(button:disabled),
.entity-row:focus-within .entity-row__acts :deep(button:disabled) {
  opacity: var(--disabled-opacity);
}

@media (hover: none) {
  .entity-row__acts :deep(button),
  .entity-row__acts :deep(a) {
    opacity: 1;
  }

  .entity-row__acts :deep(button:disabled) {
    opacity: var(--disabled-opacity);
  }
}

@media (hover: none) {
  .entity-row {
    &:hover {
      background: transparent;
    }
  }
}
</style>

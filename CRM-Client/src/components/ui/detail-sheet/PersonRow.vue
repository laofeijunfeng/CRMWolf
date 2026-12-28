<script setup lang="ts">
/**
 * PersonRow - 人员行（36px 级）
 *
 * 圆形首字头像 28px（--wash-hover 底、brand 色）+ 姓名 14/20 500 + 角色/职位 12/16 muted，
 * 中段可放标签，右段放电话/邮箱（复制走插槽传入 CopyableText），行尾操作悬停或聚焦显现。
 */
interface Props {
  name?: string | undefined
  meta?: string | null | undefined
  initial?: string | undefined
  class?: string | undefined
}

withDefaults(defineProps<Props>(), {
  name: undefined,
  meta: undefined,
  initial: undefined,
  class: undefined,
})
</script>

<template>
  <div :class="['person-row', $props.class]">
    <slot name="avatar">
      <span v-if="initial" class="person-row__ava" aria-hidden="true">{{ initial }}</span>
    </slot>
    <div v-if="name !== undefined || $slots['main']" class="person-row__main">
      <slot name="main">
        <span class="person-row__name">{{ name }}</span>
        <span v-if="meta" class="person-row__meta">{{ meta }}</span>
      </slot>
    </div>
    <slot name="badge" />
    <div v-if="$slots['trailing']" class="person-row__trailing">
      <slot name="trailing" />
    </div>
    <div v-if="$slots['actions']" class="person-row__acts">
      <slot name="actions" />
    </div>
  </div>
</template>

<style scoped lang="scss">
.person-row {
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

}

.person-row__ava {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  flex: none;
  border-radius: 50%;
  background: var(--wash-hover);
  color: hsl(var(--brand));
  font-size: var(--font-size-caption);
  line-height: 16px;
  font-weight: 600;
}

.person-row__main {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1 1 auto;
}

.person-row__name {
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.person-row__meta {
  font-size: var(--font-size-caption);
  line-height: 16px;
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.person-row__trailing {
  margin-left: auto;
  flex: none;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  white-space: nowrap;
}

.person-row__acts {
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

.person-row:hover .person-row__acts :deep(button),
.person-row:hover .person-row__acts :deep(a),
.person-row:focus-within .person-row__acts :deep(button),
.person-row:focus-within .person-row__acts :deep(a) {
  opacity: 1;
}

.person-row:hover .person-row__acts :deep(button:disabled),
.person-row:focus-within .person-row__acts :deep(button:disabled) {
  opacity: var(--disabled-opacity);
}

@media (hover: none) {
  .person-row {
    &:hover {
      background: transparent;
    }
  }

  .person-row__acts :deep(button),
  .person-row__acts :deep(a) {
    opacity: 1;
  }

  .person-row__acts :deep(button:disabled) {
    opacity: var(--disabled-opacity);
  }
}
</style>

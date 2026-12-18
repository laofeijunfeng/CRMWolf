<script setup lang="ts">
/**
 * TitleCard - 纸面抽屉里唯一的浅底抬头卡
 *
 * 用于开票抬头这类「名称 + 标记 + 多字段」块：--surface-inset 底、radius-lg、16px 20px，
 * 无边框无阴影。字段行由宿主以 InfoRow 等组装，footer 槽给迷你分隔行。
 */
import type { Component } from 'vue'

interface Props {
  /** 抬头名称；不传时只用 #header 槽 */
  name?: string | undefined
  /** 右上角标记文案（如「企业 · 默认」） */
  flag?: string | null | undefined
  flagIcon?: Component | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  name: undefined,
  flag: undefined,
  flagIcon: undefined,
  class: undefined,
})
</script>

<template>
  <div :class="['title-card', props.class]">
    <slot name="header">
      <div v-if="name !== undefined || flag" class="title-card__name">
        <b>{{ name }}</b>
        <span v-if="flag" class="title-card__flag">
          <component :is="flagIcon" v-if="flagIcon" aria-hidden="true" />
          <span>{{ flag }}</span>
        </span>
      </div>
    </slot>
    <slot />
    <div v-if="$slots['footer']" class="title-card__footer">
      <slot name="footer" />
    </div>
  </div>
</template>

<style scoped lang="scss">
.title-card {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
  padding: 16px 20px;
  border-radius: var(--radius-lg);
  background: var(--surface-inset);
}

.title-card__name {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  min-width: 0;

  b {
    min-width: 0;
    font-size: var(--font-size-body-strong);
    line-height: var(--line-height-body-strong);
    font-weight: 600;
    overflow-wrap: anywhere;
  }
}

.title-card__flag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: none;
  font-size: var(--font-size-caption);
  line-height: 16px;
  color: hsl(var(--muted-foreground));
  white-space: nowrap;

  :deep(svg) {
    width: 12px;
    height: 12px;
  }
}

.title-card__footer {
  margin-top: 6px;
  padding-top: 8px;
  border-top: 1px solid var(--hairline);
}
</style>

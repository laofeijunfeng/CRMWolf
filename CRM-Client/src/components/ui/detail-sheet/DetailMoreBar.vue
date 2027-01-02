<script setup lang="ts">
/**
 * DetailMoreBar - 卡片底部的「展开其余 N 条 / 收起」
 *
 * 通栏一行，贴着卡片底边；集合面板、跟进记录、重开记录共用同一条。只在电脑端出现（手机全量展示）。
 */
import { ChevronDown } from 'lucide-vue-next'

interface Props {
  expanded: boolean
  /** 收起时藏了几条 */
  hidden: number
  /** 量词 + 名称，如「位联系人」「期回款计划」 */
  unit?: string | undefined
  /** 补一句藏起来的是什么，如「（第 1 次 · 已被下一次红冲）」 */
  note?: string | undefined
}

withDefaults(defineProps<Props>(), {
  unit: '条',
  note: '',
})

const emit = defineEmits<{
  'update:expanded': [value: boolean]
}>()
</script>

<template>
  <button
    type="button"
    class="more-bar"
    :aria-expanded="expanded"
    data-testid="detail-more-bar"
    @click="emit('update:expanded', !expanded)"
  >
    <span>{{ expanded ? '收起' : `展开其余 ${hidden} ${unit}${note}` }}</span>
    <ChevronDown class="more-bar__icon" :class="{ 'is-open': expanded }" aria-hidden="true" />
  </button>
</template>

<style scoped lang="scss">
.more-bar {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  width: 100%;
  min-height: var(--control-h-lg);
  padding: 6px 16px;
  border: 0;
  border-top: 1px solid var(--hairline);
  background: var(--surface-inset);
  color: color-mix(in srgb, hsl(var(--brand)) var(--status-fg-mix), hsl(var(--foreground)));
  font-size: var(--font-size-control-sm);
  line-height: var(--line-height-body);
  font-weight: 500;
  cursor: pointer;
  transition: background-color var(--duration-base) var(--ease-standard);

  &:hover {
    background: hsl(var(--muted));
  }

  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: -2px;
  }
}

.more-bar__icon {
  width: var(--icon-xs);
  height: var(--icon-xs);
  flex: none;
  transition: transform var(--duration-base) var(--ease-standard);

  &.is-open {
    transform: rotate(180deg);
  }
}
</style>

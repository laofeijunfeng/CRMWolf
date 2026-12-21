<script setup lang="ts">
/**
 * DetailRecordMeta - 记录信息行（档案里的「谁、什么时候」）
 *
 * 字段表底下的一行小字：`record-meta__who` 包着头像 + 姓名（前景色，主信息），
 * 其后是「创建 · 时间」「最后修改 时间」这类灰字（次信息）；分段之间用 `record-meta__sep` 的「·」。
 * 整行是抽屉的最后一级；12px 一行放得下所有时间，不再有截断。
 */
interface Props {
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  class: undefined,
})
</script>

<template>
  <div :class="['record-meta', props.class]" role="group" aria-label="记录信息">
    <slot />
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.record-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  column-gap: 6px;
  row-gap: 4px;
  margin-top: $space-3;
  padding-top: $space-3;
  border-top: 1px solid var(--hairline);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
}

// 姓名：前景色 500，是这一行的主信息
.record-meta :slotted(.record-meta__who) span {
  font-weight: 500;
  color: hsl(var(--foreground));
}

.record-meta :slotted(.record-meta__sep) {
  margin: 0 4px;
  color: hsl(var(--muted-foreground) / 0.55);
}
</style>

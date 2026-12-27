<script setup lang="ts">
/**
 * DetailRecordMeta - 记录信息行（档案里的「谁、什么时候」）
 *
 * 字段表底下的一行小字：`record-meta__who` 包着头像 + 姓名（前景色，主信息），
 * 其后是「创建 · 时间」「最后修改 时间」这类灰字（次信息）；分段之间用 `record-meta__sep` 的「·」。
 * 整行是抽屉的最后一级；12px 一行放得下所有时间，不再有截断。
 * 默认紧贴上一个分组（分组自带 12px 下内边距，发丝线到上一段内容正好 12px）；紧跟字段表时传 `offset`。
 */
interface Props {
  class?: string | undefined
  /** 上面紧挨着的是字段表而不是分组（分组自带 12px 下内边距）时，补上同样的 12px，让发丝线到上一段内容始终是 12px */
  offset?: boolean | undefined
}

const props = withDefaults(defineProps<Props>(), {
  class: undefined,
  offset: false,
})
</script>

<template>
  <div :class="['record-meta', { 'record-meta--offset': props.offset }, props.class]" role="group" aria-label="记录信息">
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
  padding-top: $space-3;
  border-top: 1px solid var(--hairline);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
}

// 紧跟字段表时补 12px；跟在分组后面时分组已有 12px 下内边距，不再加
.record-meta--offset {
  margin-top: $space-3;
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

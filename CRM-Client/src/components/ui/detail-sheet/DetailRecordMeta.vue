<script setup lang="ts">
/**
 * DetailRecordMeta - 记录信息行（「谁创建、什么时候、最后谁改」）
 *
 * 一行小字，是抽屉正文的最后一级：`record-meta__who` 包着头像 + 姓名（前景色，主信息），
 * 其后是「创建 · 时间」「最后修改 时间」这类灰字（次信息）；分段之间用 `record-meta__sep` 的「·」。
 * 桌面直接落在画布上（最后一张白卡下面，不画线、不进卡）；< 768px 顶上一条发丝线与上一段分开。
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
  padding: 0 $space-1;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
}

@media (max-width: $bp-sm - 1) {
  .record-meta {
    padding: $space-3 0 0;
    border-top: 1px solid var(--hairline);
  }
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

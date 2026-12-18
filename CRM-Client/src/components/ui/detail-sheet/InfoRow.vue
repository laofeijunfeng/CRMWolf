<script setup lang="ts">
/**
 * InfoRow - 信息行（标签 + 值，可换行）
 *
 * 12/16 muted，column-gap 4px、row-gap 2px、flex-wrap。tax 变体值 14/20 且垂直居中；
 * mini 变体带上发丝线（抬头卡底部、配置文件块）。
 */
interface Props {
  label: string
  tax?: boolean | undefined
  mini?: boolean | undefined
  class?: string | undefined
}

withDefaults(defineProps<Props>(), {
  tax: false,
  mini: false,
  class: undefined,
})
</script>

<template>
  <div :class="['info-row', tax && 'info-row--tax', mini && 'info-row--mini', $props.class]">
    <span class="info-row__k">{{ label }}</span>
    <span class="info-row__v">
      <slot />
    </span>
  </div>
</template>

<style scoped lang="scss">
.info-row {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  column-gap: 4px;
  row-gap: 2px;
  min-width: 0;
  font-size: var(--font-size-caption);
  line-height: 16px;
  color: hsl(var(--muted-foreground));
}

.info-row__k {
  flex: none;
}

.info-row__v {
  min-width: 0;
  overflow-wrap: anywhere;
}

.info-row--tax {
  align-items: center;
  column-gap: 8px;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
}

.info-row--mini {
  margin-top: 6px;
  padding-top: 8px;
  border-top: 1px solid var(--hairline);
}
</style>

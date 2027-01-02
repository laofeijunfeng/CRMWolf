<script setup lang="ts">
/**
 * DetailInfoStrip - 详情抽屉的摘要托盘（4 格关键信息）
 *
 * 桌面：浅灰圆角托盘，格子等宽一行（几项就几列，审批中心有 3 格的单据）；
 * 容器 < 680px（并排的半宽栏、窄抽屉）收成两列。格间发丝线由 DetailInfoCell 提供。
 * < 768px：沿用旧信息条——无托盘、两列、底部一条发丝线。
 */
import { cn } from '@/lib/utils'
import DetailInfoCell from './DetailInfoCell.vue'
import type { DetailInfoItem } from './detailInfo'

interface Props {
  items: DetailInfoItem[]
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  class: undefined,
})
</script>

<template>
  <div :class="cn('strip', props.class)">
    <div class="strip__grid">
      <DetailInfoCell v-for="item in items" :key="item.key" :item="item">
        <template v-if="$slots[`value-${item.key}`]" #[`value-${item.key}`]>
          <slot :name="`value-${item.key}`" />
        </template>
        <template v-if="$slots[`sub-${item.key}`]" #[`sub-${item.key}`]>
          <slot :name="`sub-${item.key}`" />
        </template>
      </DetailInfoCell>
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.strip {
  container-type: inline-size;
}

.strip__grid {
  display: grid;
}

@media (min-width: $bp-sm) {
  .strip__grid {
    grid-auto-flow: column;
    grid-auto-columns: minmax(0, 1fr);
    overflow: hidden;
    background: var(--surface-inset);
    border: 1px solid var(--hairline);
    border-radius: var(--radius-lg);
  }

  @container (max-width: 679px) {
    .strip__grid {
      grid-auto-flow: row;
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }
}

@media (max-width: $bp-sm - 1) {
  .strip {
    padding: 4px 0 16px;
    border-bottom: 1px solid var(--hairline);
  }

  .strip__grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    row-gap: 12px;
  }
}
</style>

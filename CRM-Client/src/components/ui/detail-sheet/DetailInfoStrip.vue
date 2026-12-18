<script setup lang="ts">
/**
 * DetailInfoStrip - 纸面抽屉信息条
 *
 * 一行四等分格：标签 12/16 muted + 值 16/24 600 tabular + 次行 12/16 muted（可带 88×4 进度条）。
 * 格间发丝线由 DetailInfoCell 的相邻 border-left 提供，首格无左内边距。
 * 容器 < 680px 或视口 < 768px 时两列。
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
  padding: 4px 0 16px;
  border-bottom: 1px solid var(--hairline);
}

.strip__grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
}

// 桌面（v2）：宿主主体自带 16px 分段间距，信息条到下一组合计 24px（设计稿：摘要 → 字段网格 24px）
@media (min-width: $bp-sm) {
  .strip {
    padding-bottom: 8px;
  }
}

@container (max-width: 679px) {
  .strip__grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    row-gap: 12px;
  }
}

@media (max-width: $bp-sm - 1) {
  .strip__grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    row-gap: 12px;
  }
}
</style>

<script setup lang="ts">
/**
 * DetailColumns - 纸面抽屉两等栏布局
 *
 * 两列等宽、列间距 40px；组之间靠发丝线分隔，列内不设 gap。
 * 按容器宽度收成单列（容器 < 720px 或视口 < 1024px），所以嵌在审批中心等窄面板里也不会挤成两条细栏。
 */
import { cn } from '@/lib/utils'

interface Props {
  /** 单列（窄容器 / 窄视口）时右栏排到左栏之前，用于沿用移动端原有的卡片顺序 */
  asideFirstOnNarrow?: boolean | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  asideFirstOnNarrow: false,
  class: undefined,
})
</script>

<template>
  <div :class="cn('cols2', asideFirstOnNarrow && 'cols2--aside-first', props.class)">
    <div class="cols2__grid">
      <div v-if="$slots['main']" class="cols2__col">
        <slot name="main" />
      </div>
      <div v-if="$slots['aside']" class="cols2__col">
        <slot name="aside" />
      </div>
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.cols2 {
  container-type: inline-size;
  min-width: 0;
}

.cols2__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  column-gap: 40px;
  align-items: start;
}

.cols2__col {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

@container (max-width: 719px) {
  .cols2__grid {
    grid-template-columns: minmax(0, 1fr);
    row-gap: 4px;
  }

  .cols2--aside-first .cols2__col:last-child {
    order: -1;
  }
}

@media (max-width: $bp-md - 1) {
  .cols2__grid {
    grid-template-columns: minmax(0, 1fr);
    row-gap: 4px;
  }

  .cols2--aside-first .cols2__col:last-child {
    order: -1;
  }
}
</style>

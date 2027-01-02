<script setup lang="ts">
/**
 * DetailSheetHead - 详情抽屉桌面顶栏（纯白主区）
 *
 * 自上而下：DetailHero（头像片 / 名称 / 徽标 / 事实行 / 至多一个 KPI）→ 摘要托盘（DetailInfoStrip）；
 * 有页签的抽屉（客户详情）把页签条放进 #tabs：通栏、顶上一条发丝线、贴着顶栏底边。
 * 正文在下面的 DetailSheetCanvas（轻灰画布）里，顶栏与画布靠底色和这条底线分开。
 * 移动端（<768px）整块隐藏，由 MobileDetailBar + 移动 hero 承担。
 */
</script>

<template>
  <header class="sheet-head" :class="{ 'sheet-head--tabs': $slots['tabs'] }">
    <slot />
    <div v-if="$slots['tabs']" class="sheet-head__tabs">
      <slot name="tabs" />
    </div>
  </header>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.sheet-head {
  // 右侧 64px 为外壳自带的「×」预留；有关闭行的抽屉由 DetailSheetContent 收回到 $space-6
  --sheet-head-end: 64px;

  display: flex;
  flex-direction: column;
  gap: 14px;
  flex: none;
  background: hsl(var(--card));
  border-bottom: 1px solid var(--hairline);
  padding: 18px var(--sheet-head-end) 18px $space-6;
}

.sheet-head--tabs {
  padding-bottom: 0;
}

.sheet-head__tabs {
  margin: 4px calc(-1 * var(--sheet-head-end)) 0 (-$space-6);
  padding: 0 $space-6;
  border-top: 1px solid var(--hairline);
}

@media (max-width: $bp-sm - 1) {
  .sheet-head {
    display: none;
  }
}
</style>

<script setup lang="ts">
/**
 * DetailSheetHead - 纸面抽屉桌面顶栏
 *
 * 抽屉本体即唯一白卡，顶栏不再叠卡：头像 + 名称 + 徽标 + 事实行 +（至多一个）KPI。
 * 移动端（<768px）整块隐藏，由 MobileDetailBar + 移动 hero 承担。
 */
</script>

<template>
  <header class="sheet-head">
    <slot />
  </header>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.sheet-head {
  display: flex;
  flex-direction: column;
  gap: 12px;
  flex: none;
  background: hsl(var(--card));
  border-bottom: 1px solid var(--hairline);
  // 右侧 64px 为关闭按钮预留
  padding: 24px 64px 12px 24px;
}

@media (max-width: $bp-sm - 1) {
  .sheet-head {
    display: none;
  }
}
</style>

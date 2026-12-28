<template>
  <!-- UI/UX Pro Max §8: Toast notification container (global position) -->
  <Toast position="bottom-center" :duration="4000" />
  <!-- UI/UX Pro Max §8: Confirm dialog container (global) -->
  <ConfirmDialog />
  <RenameDialog />
  <SaveViewDialog />
  <TooltipProvider :delay-duration="250">
    <router-view />
  </TooltipProvider>
</template>

<script setup lang="ts">
/**
 * App Root Component
 * Global providers and containers
 *
 * UI/UX Pro Max compliance:
 * - Toast container at root level - §8 toast-accessibility
 * - z-index: 1000 (highest) - §5 z-index-management
 */
import { ConfirmDialog, RenameDialog } from '@/components/crmwolf'
import SaveViewDialog from '@/components/crmwolf/SaveViewDialog.vue'
import { Toast } from '@/components/ui/toast'
import { TooltipProvider } from '@/components/ui/tooltip'
</script>

<style>
/* ==================== Global Base Styles ==================== */

* {
  margin: 0;
  padding: 0;
  box-sizing: border-box;
}

body {
  /* 基础字体栈（功能性，不在关键位置覆盖） */
  font-family: -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
  background: hsl(var(--sidebar-background));
  color: hsl(var(--foreground));
}

#app {
  width: 100%;
  min-height: 100vh;
}
</style>

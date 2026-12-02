<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import MobileDesktopOnlyGuard from '@/components/crmwolf/MobileDesktopOnlyGuard.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'

interface Props {
  ariaLabel: string
  description?: string
}

const props = withDefaults(defineProps<Props>(), {
  description: '',
})

const route = useRoute()
const isMobile = useMobileViewport()
const isDesktopOnlyGated = computed(() => isMobile.value && Boolean(route.meta['settingsKey']))
</script>

<template>
  <main class="settings-content" :class="{ 'settings-content--gated': isDesktopOnlyGated }" :aria-label="ariaLabel">
    <MobileDesktopOnlyGuard v-if="isDesktopOnlyGated" :title="ariaLabel" />
    <template v-else>
      <p v-if="props.description.length > 0" class="settings-content__description">{{ props.description }}</p>
      <slot />
    </template>
  </main>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.settings-content {
  min-height: 100%;
  padding: var(--page-padding);
  background: hsl(var(--background));
  display: flex;
  flex-direction: column;
  gap: $space-4;
}

.settings-content__description {
  margin: 0;
  font-size: var(--font-size-body);
  color: hsl(var(--muted-foreground));
}

:deep(.settings-form-grid) {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: $space-4;
}

:deep(.settings-form-grid-full) {
  grid-column: 1 / -1;
}

:deep(.settings-form-actions) {
  display: flex;
  justify-content: flex-end;
  gap: $space-2;
  background: hsl(var(--card));
  border-radius: var(--radius-lg);
  padding: $space-4;
  box-shadow: var(--shadow-1);
}

:deep(.settings-dl) {
  display: grid;
  grid-template-columns: 120px minmax(0, 1fr) 120px minmax(0, 1fr);
  gap: $space-3 $space-6;
  margin: 0;
  font-size: var(--font-size-body);
}

:deep(.settings-dl dt) {
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-body);
}

:deep(.settings-dl dd) {
  margin: 0;
  overflow-wrap: anywhere;
  word-break: break-word;
}

:deep(.settings-setting-row) {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: $space-4;
  padding: $space-3 0;
  border-top: 1px solid hsl(var(--border));
}

:deep(.settings-setting-row:first-child) {
  border-top: 0;
  padding-top: 0;
}

@media (max-width: $bp-sm - 1) {
  .settings-content {
    padding: var(--page-padding);
    background: transparent;
  }

  .settings-content--gated {
    justify-content: center;
    align-items: center;
    min-height: calc(100dvh - var(--header-height) - var(--mobile-dock-clearance, 96px));
  }

  :deep(.settings-form-grid),
  :deep(.settings-dl) {
    grid-template-columns: 1fr;
  }

  :deep(.settings-setting-row) {
    flex-direction: column;
    align-items: stretch;
  }
}
</style>

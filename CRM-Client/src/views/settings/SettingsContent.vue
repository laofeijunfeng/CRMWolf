<script setup lang="ts">
interface Props {
  ariaLabel: string
}

defineProps<Props>()
</script>

<template>
  <section class="settings-content relative" :aria-label="ariaLabel">
    <slot />
  </section>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.settings-content {
  min-height: 100%;
  padding: var(--page-padding);
  background: transparent;
  display: flex;
  flex-direction: column;
  gap: $space-4;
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
  border: 1px solid var(--hairline);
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
  border-top: 1px solid var(--hairline);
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

  :deep(.settings-form-grid) {
    grid-template-columns: 1fr;
  }

  :deep(.settings-dl) {
    grid-template-columns: 1fr;
  }

  :deep(.settings-setting-row) {
    flex-direction: column;
    align-items: stretch;
  }
}
</style>

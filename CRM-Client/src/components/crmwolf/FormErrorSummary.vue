<script setup lang="ts">
import { nextTick } from 'vue'
import { Button } from '@/components/ui/button'

export interface FormErrorSummaryItem {
  field: string
  label: string
  message: string
  targetId?: string
}

interface Props {
  items: FormErrorSummaryItem[]
  title?: string
}

const props = withDefaults(defineProps<Props>(), {
  title: '请先修正以下字段：'
})

async function focusField(item: FormErrorSummaryItem): Promise<void> {
  if (item.targetId === undefined || typeof document === 'undefined') return

  await nextTick()
  const target = document.getElementById(item.targetId)
  if (!(target instanceof HTMLElement)) return

  target.scrollIntoView?.({ behavior: 'smooth', block: 'center' })
  target.focus({ preventScroll: true })
}
</script>

<template>
  <section
    v-if="props.items.length > 0"
    class="form-error-summary"
    role="alert"
    aria-live="assertive"
    aria-atomic="true"
  >
    <h3 class="form-error-summary__title">{{ props.title }}</h3>
    <ul class="form-error-summary__list">
      <li v-for="item in props.items" :key="item.field" class="form-error-summary__item">
        <Button
          v-if="item.targetId"
          type="button"
          variant="link"
          class="form-error-summary__link h-auto min-h-touch-target justify-start whitespace-normal p-0 font-normal"
          @click="focusField(item)"
        >
          {{ item.label }}：{{ item.message }}
        </Button>
        <span v-else>{{ item.label }}：{{ item.message }}</span>
      </li>
    </ul>
  </section>
</template>

<style scoped lang="scss">
.form-error-summary {
  margin-bottom: 1rem;
  padding: 0.75rem 1rem;
  border: 1px solid hsl(var(--status-danger) / 0.3);
  border-radius: 0.375rem;
  background: hsl(var(--status-danger) / 0.05);
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  font-size: var(--font-size-body);
}

.form-error-summary__title {
  margin: 0;
  font-weight: 600;
}

.form-error-summary__list {
  display: grid;
  gap: 0.25rem;
  margin: 0.5rem 0 0;
  padding-left: 1.25rem;
}

.form-error-summary__link {
  color: inherit;
  text-align: left;
  text-decoration: underline;
  text-underline-offset: 0.15em;
}

.form-error-summary__link:focus-visible {
  outline: 2px solid currentColor;
  outline-offset: 2px;
}
</style>

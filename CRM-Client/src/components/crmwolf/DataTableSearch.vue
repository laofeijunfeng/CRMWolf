<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Search, X } from 'lucide-vue-next'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from '@/components/ui/input-group'
import TableToolbarButton from './TableToolbarButton.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'

interface Props {
  modelValue: string
  placeholder?: string
  disabled?: boolean
  loading?: boolean
  collapsible?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  placeholder: '搜索',
  disabled: false,
  loading: false,
  collapsible: true,
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
  search: [value: string]
  clear: []
}>()

// DataTableSearch 是基于 shadcn-vue InputGroup 的紧凑工具栏组合。
// modelValue 表示已提交的搜索词；本地 draft 保存未提交输入，避免翻页或筛选提前使用草稿词。
const draft = ref(props.modelValue)
const manuallyExpanded = ref(props.modelValue.trim() !== '')
const formRef = ref<HTMLFormElement | null>(null)
const isMobile = useMobileViewport()
const effectiveCollapsible = computed(() => props.collapsible && !isMobile.value)

const isExpanded = computed(() =>
  !effectiveCollapsible.value || manuallyExpanded.value || draft.value !== '' || props.modelValue.trim() !== ''
)

watch(() => props.modelValue, (value) => {
  draft.value = value
  if (value.trim() !== '') {
    manuallyExpanded.value = true
  }
})

function focusInput(): void {
  void nextTick(() => {
    const input = formRef.value?.querySelector('input')
    input?.focus()
  })
}

function expandAndFocus(): void {
  if (props.disabled) return
  manuallyExpanded.value = true
  focusInput()
}

function handleSubmit(): void {
  const normalized = draft.value.trim()
  draft.value = normalized
  emit('update:modelValue', normalized)
  emit('search', normalized)
}

function handleClear(): void {
  draft.value = ''
  emit('update:modelValue', '')
  emit('clear')
  focusInput()
}

function handleKeydown(event: KeyboardEvent): void {
  if (event.key !== 'Escape') return
  if (draft.value !== props.modelValue) {
    draft.value = props.modelValue
  }
  if (effectiveCollapsible.value && draft.value === '' && props.modelValue.trim() === '') {
    manuallyExpanded.value = false
  }
  const input = formRef.value?.querySelector('input')
  input?.blur()
}

function handleFocusOut(event: FocusEvent): void {
  if (!effectiveCollapsible.value) return
  const nextTarget = event.relatedTarget as Node | null
  if (nextTarget !== null && formRef.value?.contains(nextTarget) === true) return
  if (draft.value.trim() === '' && props.modelValue.trim() === '') {
    draft.value = ''
    manuallyExpanded.value = false
  }
}

function isEditableElement(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  const tagName = target.tagName
  return (
    tagName === 'INPUT'
    || tagName === 'TEXTAREA'
    || tagName === 'SELECT'
    || target.isContentEditable
  )
}

function handleGlobalKeydown(event: KeyboardEvent): void {
  if (!effectiveCollapsible.value || props.disabled) return
  if (event.key !== '/' || event.metaKey || event.ctrlKey || event.altKey) return
  if (isEditableElement(event.target)) return
  event.preventDefault()
  expandAndFocus()
}

onMounted(() => {
  window.addEventListener('keydown', handleGlobalKeydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', handleGlobalKeydown)
})
</script>

<template>
  <div class="data-table-search-shell" :class="{ 'is-expanded': isExpanded }">
    <TableToolbarButton
      v-if="!isExpanded"
      icon-only
      tooltip="搜索 (/)"
      aria-label="搜索"
      data-testid="data-table-search-trigger"
      :disabled="props.disabled"
      @click="expandAndFocus"
    >
      <Search class="h-4 w-4" aria-hidden="true" />
    </TableToolbarButton>

    <form
      v-else
      ref="formRef"
      class="data-table-search"
      role="search"
      @submit.prevent="handleSubmit"
      @focusout="handleFocusOut"
      @keydown="handleKeydown"
    >
      <InputGroup
        class="data-table-search-group h-8 bg-card border-border shadow-1 has-[[data-slot=input-group-control]:focus-visible]:border-brand has-[[data-slot=input-group-control]:focus-visible]:ring-2 has-[[data-slot=input-group-control]:focus-visible]:ring-brand/15 has-[[data-slot=input-group-control]:focus-visible]:ring-offset-0"
      >
        <InputGroupAddon align="inline-start">
          <InputGroupButton
            type="submit"
            variant="ghost"
            size="icon-xs"
            :disabled="props.disabled"
            :loading="props.loading"
            aria-label="搜索"
          >
            <Search
              v-if="!props.loading"
              class="h-4 w-4 text-muted-foreground"
              aria-hidden="true"
            />
          </InputGroupButton>
        </InputGroupAddon>
        <InputGroupInput
          v-model="draft"
          class="data-table-search-input text-body"
          type="search"
          :placeholder="props.placeholder"
          :aria-label="props.placeholder"
          :disabled="props.disabled"
          autocomplete="off"
        />
        <InputGroupAddon v-if="draft !== ''" align="inline-end">
          <InputGroupButton
            type="button"
            variant="ghost"
            size="icon-xs"
            :disabled="props.disabled || props.loading"
            data-testid="data-table-search-clear"
            aria-label="清空搜索"
            @click="handleClear"
          >
            <X class="h-3.5 w-3.5" aria-hidden="true" />
          </InputGroupButton>
        </InputGroupAddon>
      </InputGroup>
    </form>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.data-table-search-shell {
  display: inline-flex;
  align-items: center;
  height: 32px;
  flex: 0 0 auto;
}

.data-table-search {
  width: 256px;
  flex: 0 1 256px;
  animation: data-table-search-expand 140ms ease-out;
  transform-origin: right center;
}

@keyframes data-table-search-expand {
  from {
    width: 32px;
    opacity: 0.7;
  }
  to {
    width: 256px;
    opacity: 1;
  }
}

.data-table-search-input {
  &::-webkit-search-cancel-button {
    display: none;
  }
}

.data-table-search-leading-icon {
  display: none;
}

@media (max-width: $bp-sm - 1) {
  .data-table-search-shell,
  .data-table-search-shell.is-expanded {
    width: 100%;
    height: auto;
    flex: 1 1 100%;
  }

  .data-table-search {
    width: 100%;
    flex: 1 1 100%;
    animation: none;
  }

  .data-table-search :deep([data-slot='input-group']) {
    min-height: var(--touch-target);
    height: var(--touch-target);
    border: none;
    border-radius: var(--mobile-card-radius);
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow);
    padding-inline: $space-1;
  }

  .data-table-search-input {
    font-size: 16px;
  }
}
</style>

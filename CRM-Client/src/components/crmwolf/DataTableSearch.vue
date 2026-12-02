<script setup lang="ts">
import { watch, ref } from 'vue'
import { Search, X } from 'lucide-vue-next'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput
} from '@/components/ui/input-group'

interface Props {
  modelValue: string
  placeholder?: string
  disabled?: boolean
  loading?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  placeholder: '搜索',
  disabled: false,
  loading: false,
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
  search: [value: string]
  clear: []
}>()

// DataTableSearch 是基于 shadcn-vue InputGroup 的紧凑工具栏组合。
// modelValue 表示已提交的搜索词；本地 draft 保存未提交输入，避免翻页或筛选提前使用草稿词。
const draft = ref(props.modelValue)

watch(() => props.modelValue, (value) => {
  draft.value = value
})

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
}
</script>

<template>
  <form class="data-table-search" role="search" @submit.prevent="handleSubmit">
    <InputGroup
      class="h-[30px] has-[[data-slot=input-group-control]:focus-visible]:ring-offset-0"
    >
      <InputGroupAddon align="inline-start" class="data-table-search-leading-icon">
        <Search class="h-4 w-4 text-muted-foreground" aria-hidden="true" />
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
      <InputGroupAddon align="inline-end">
        <InputGroupButton
          v-if="draft !== ''"
          type="button"
          variant="ghost"
          size="icon-xs"
          :disabled="props.disabled || props.loading"
          data-testid="data-table-search-clear"
          aria-label="清空搜索"
          @click="handleClear"
        >
          <X class="h-4 w-4" aria-hidden="true" />
        </InputGroupButton>
        <InputGroupButton
          type="submit"
          variant="ghost"
          size="icon-xs"
          class="data-table-search-submit-btn"
          :class="{ 'is-loading': props.loading }"
          :disabled="props.disabled"
          :loading="props.loading"
          aria-label="搜索"
        >
          <Search
            v-if="!props.loading"
            class="h-4 w-4"
            aria-hidden="true"
          />
        </InputGroupButton>
      </InputGroupAddon>
    </InputGroup>
  </form>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.data-table-search {
  width: 280px;
  flex: 0 1 280px;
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
  .data-table-search {
    width: 100%;
    flex: 1 1 100%;
  }

  .data-table-search :deep([data-slot='input-group']) {
    height: var(--touch-target);
    border: none;
    border-radius: var(--radius-xl);
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow);
    padding-inline: $space-1;
  }

  .data-table-search-leading-icon {
    display: flex;
    padding-left: $space-3;
    padding-right: 0;
  }

  .data-table-search-submit-btn:not(.is-loading) {
    display: none;
  }
}
</style>

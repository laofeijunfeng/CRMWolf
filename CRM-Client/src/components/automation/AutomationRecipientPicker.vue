<script setup lang="ts">
import { computed } from 'vue'
import MultiSelectField from '@/components/crmwolf/MultiSelectField.vue'
import type { AutomationCatalog, AutomationRecipients } from '@/schemas/automation'

interface Props {
  modelValue: string[]
  presetTokens: AutomationCatalog['recipients']
  recipientsData?: AutomationRecipients | null
  id?: string | undefined
  label: string
  placeholder?: string
  helperText?: string
  error?: string
  required?: boolean
  disabled?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  recipientsData: null,
  id: undefined,
  placeholder: '选择角色或成员',
  helperText: '',
  error: '',
  required: false,
  disabled: false,
})
const emit = defineEmits<{
  'update:modelValue': [value: string[]]
}>()

const allOptions = computed(() => {
  const presets = props.presetTokens.map((item) => ({
    value: item.value,
    label: item.label,
  }))
  const roles = (props.recipientsData?.roles ?? []).map((role) => ({
    value: `role:${role.id}`,
    label: `角色：${role.name}`,
  }))
  const users = (props.recipientsData?.users ?? []).map((user) => ({
    value: `user:${user.id}`,
    label: `成员：${user.name}`,
  }))
  return [...presets, ...roles, ...users]
})
</script>

<template>
  <MultiSelectField
    :id="id"
    :model-value="modelValue"
    :options="allOptions"
    :label="label"
    :placeholder="placeholder ?? '选择角色或成员'"
    search-placeholder="搜索角色或团队成员"
    :helper-text="helperText ?? ''"
    :error="error ?? ''"
    :required="required ?? false"
    :disabled="disabled ?? false"
    @update:model-value="(val) => emit('update:modelValue', val)"
  />
</template>

<script setup lang="ts">
import { Ban, CheckCircle2, ShieldAlert } from 'lucide-vue-next'
import { Badge } from '@/components/ui/badge'
import CheckboxField from '@/components/crmwolf/CheckboxField.vue'
import type { AutomationCatalog } from '@/schemas/automation'

interface Props {
  actions: AutomationCatalog['actions']
  modelValue: string[]
  readonly?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  readonly: false,
})

const emit = defineEmits<{
  'update:modelValue': [value: string[]]
}>()

const toggleWrite = (key: string, checked: boolean): void => {
  const next = new Set(props.modelValue)
  if (checked) {
    next.add(key)
  } else {
    next.delete(key)
  }
  emit('update:modelValue', Array.from(next))
}
</script>

<template>
  <div class="grid grid-cols-1 gap-3 lg:grid-cols-3">
    <div class="flex flex-col gap-2.5 rounded-lg border border-border bg-card p-3.5">
      <div class="flex items-center justify-between gap-2">
        <span class="flex items-center gap-1.5 text-sm font-medium text-foreground">
          <CheckCircle2 class="size-4 text-primary" aria-hidden="true" />
          自动执行
        </span>
        <Badge variant="secondary">免逐次确认</Badge>
      </div>
      <p class="text-xs text-muted-foreground">只读查数与飞书提醒卡片会自动完成，不改动 CRM 业务数据。</p>
      <ul class="mt-1 flex flex-col gap-1.5 text-xs text-foreground">
        <li v-for="act in actions.auto" :key="act.key" class="rounded-md bg-muted/40 px-2.5 py-1.5">
          {{ act.label }}
        </li>
      </ul>
    </div>

    <div class="flex flex-col gap-2.5 rounded-lg border border-border bg-card p-3.5">
      <div class="flex items-center justify-between gap-2">
        <span class="flex items-center gap-1.5 text-sm font-medium text-foreground">
          <ShieldAlert class="size-4 text-primary" aria-hidden="true" />
          需要确认后写入
        </span>
        <Badge variant="outline">人确认才落库</Badge>
      </div>
      <p class="text-xs text-muted-foreground">勾选后，运行仅生成待确认草稿卡，确认人核对后才会写入 CRM。</p>
      <div class="mt-1 flex flex-col gap-2">
        <CheckboxField
          v-for="act in actions.confirm"
          :key="act.key"
          :model-value="modelValue.includes(act.key)"
          :label="act.label"
          :helper-text="act.description ?? ''"
          :disabled="readonly ?? false"
          @update:model-value="(val) => toggleWrite(act.key, Boolean(val))"
        />
      </div>
    </div>

    <div class="flex flex-col gap-2.5 rounded-lg border border-border bg-muted/30 p-3.5">
      <div class="flex items-center justify-between gap-2">
        <span class="flex items-center gap-1.5 text-sm font-medium text-muted-foreground">
          <Ban class="size-4" aria-hidden="true" />
          首版不允许
        </span>
        <Badge variant="secondary">受保护边界</Badge>
      </div>
      <p class="text-xs text-muted-foreground">以下高风险变更不会由自动化执行或发起。</p>
      <ul class="mt-1 flex flex-col gap-1.5 text-xs text-muted-foreground">
        <li v-for="act in actions.disallowed" :key="act.key" class="rounded-md border border-dashed border-border px-2.5 py-1.5">
          {{ act.label }}
        </li>
      </ul>
    </div>
  </div>
</template>

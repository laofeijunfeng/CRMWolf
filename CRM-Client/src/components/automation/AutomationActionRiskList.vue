<script setup lang="ts">
import { Ban, CheckCircle2, ShieldAlert } from 'lucide-vue-next'
import { Badge } from '@/components/ui/badge'
import { Card } from '@/components/ui/card'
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
  <div class="grid grid-cols-1 gap-space-3 md:grid-cols-3">
    <Card class="flex flex-col gap-space-2 p-space-4">
      <div class="flex items-center justify-between gap-space-2">
        <span class="flex items-center gap-space-2 text-body font-semibold text-foreground">
          <CheckCircle2 class="size-4 text-tone-success" aria-hidden="true" />
          自动执行
        </span>
        <Badge variant="secondary" class="font-medium">免逐次确认</Badge>
      </div>
      <p class="text-caption text-muted-foreground">只读查数与飞书提醒卡片会自动完成，不改动 CRM 业务数据。</p>
      <ul class="mt-space-1 flex flex-col gap-space-2 text-caption text-foreground">
        <li v-for="act in actions.auto" :key="act.key" class="rounded-md bg-muted/40 px-space-3 py-space-2">
          {{ act.label }}
        </li>
      </ul>
    </Card>

    <Card class="flex flex-col gap-space-2 p-space-4">
      <div class="flex items-center justify-between gap-space-2">
        <span class="flex items-center gap-space-2 text-body font-semibold text-foreground">
          <ShieldAlert class="size-4 text-tone-warning" aria-hidden="true" />
          需要确认后写入
        </span>
        <Badge variant="outline" class="font-medium">人确认才落库</Badge>
      </div>
      <p class="text-caption text-muted-foreground">勾选后，运行仅生成待确认草稿卡，确认人核对后才会写入 CRM。</p>
      <div class="mt-space-1 flex flex-col gap-space-2">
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
    </Card>

    <Card class="flex flex-col gap-space-2 bg-muted/30 p-space-4 shadow-none">
      <div class="flex items-center justify-between gap-space-2">
        <span class="flex items-center gap-space-2 text-body font-semibold text-muted-foreground">
          <Ban class="size-4 text-tone-danger" aria-hidden="true" />
          不支持的变更
        </span>
        <Badge variant="secondary" class="font-medium">受保护边界</Badge>
      </div>
      <p class="text-caption text-muted-foreground">以下高风险变更不会由自动化执行或发起。</p>
      <ul class="mt-space-1 flex flex-col gap-space-2 text-caption text-muted-foreground">
        <li
          v-for="act in actions.forbidden"
          :key="act.key"
          class="rounded-md border border-dashed border-hairline px-space-3 py-space-2"
        >
          {{ act.label }}
        </li>
      </ul>
    </Card>
  </div>
</template>

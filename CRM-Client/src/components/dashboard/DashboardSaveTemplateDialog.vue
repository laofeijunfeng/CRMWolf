<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  CheckboxField,
  FieldHelpTip,
  InputField,
  TextareaField,
} from '@/components/crmwolf'
import { useDialogCloseGuard } from '@/composables/useDialogCloseGuard'
import type { DashboardWidgetConfig } from '@/schemas/dashboard'
import { useDashboardStore } from '@/stores/dashboard'
import { toast } from 'vue-sonner'

interface Props {
  open: boolean
  defaultName: string
  config: DashboardWidgetConfig
  canShareTeamTemplate: boolean
}

const props = defineProps<Props>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  saved: []
}>()

const dashboardStore = useDashboardStore()

const name = ref('')
const description = ref('')
const shareToTeam = ref(false)
const initialName = ref('')
const nameError = ref('')
const saving = ref(false)

const isDirty = computed<boolean>(
  () =>
    name.value !== initialName.value ||
    description.value !== '' ||
    shareToTeam.value !== false,
)

const closeGuard = useDialogCloseGuard({
  isDirty,
  submitting: saving,
  emitOpen: (open) => emit('update:open', open),
})

watch(name, () => {
  if (nameError.value !== '' && name.value.trim() !== '') {
    nameError.value = ''
  }
})

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      closeGuard.reset()
      const resolvedName = props.defaultName.trim() !== '' ? props.defaultName : '我的自定义图表'
      initialName.value = resolvedName
      name.value = resolvedName
      description.value = ''
      shareToTeam.value = false
      nameError.value = ''
    } else {
      closeGuard.handleParentClose()
    }
  },
  { immediate: true },
)

async function handleSave(): Promise<void> {
  const trimmed = name.value.trim()
  if (trimmed === '') {
    nameError.value = '请输入模板名称'
    return
  }
  saving.value = true
  try {
    await dashboardStore.createTemplate({
      name: trimmed,
      description: description.value.trim() === '' ? null : description.value.trim(),
      share_to_team: props.canShareTeamTemplate ? shareToTeam.value : false,
      config: props.config,
    })
    toast.success(shareToTeam.value ? '已保存到团队模板库' : '已保存到我的模板')
    emit('saved')
    closeGuard.approveClose()
    emit('update:open', false)
  } catch {
    toast.error('保存模板失败，请稍后重试')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Dialog :open="open" @update:open="closeGuard.handleOpenChange">
    <DialogContent size="sm">
      <DialogHeader data-testid="dashboard-save-template-dialog">
        <DialogTitle>另存为图表模板</DialogTitle>
        <DialogDescription>保存后可在「添加图表」模板库中一键复用到其他看板</DialogDescription>
      </DialogHeader>

      <div class="flex flex-col gap-space-4 py-space-2">
        <InputField
          id="tpl-name-input"
          :model-value="name"
          label="模板名称"
          placeholder="如：按产品月度签约额趋势"
          :error="nameError"
          required
          maxlength="120"
          @update:model-value="name = String($event)"
        />

        <TextareaField
          id="tpl-desc-input"
          :model-value="description"
          label="简短说明（可选）"
          placeholder="一句话说明分析对象和口径"
          maxlength="255"
          :rows="2"
          @update:model-value="description = String($event ?? '')"
        />

        <!-- Q1=A: strictly hidden for regular members without team_owner / sales_director role -->
        <CheckboxField
          v-if="canShareTeamTemplate"
          id="tpl-share-team"
          v-model="shareToTeam"
          label="共享为团队模板"
          data-testid="share-team-template-row"
        >
          <template #label-action>
            <FieldHelpTip label="团队模板说明">
              开启后全团队成员均可在「团队模板」中使用
            </FieldHelpTip>
          </template>
        </CheckboxField>
      </div>

      <DialogFooter>
        <Button type="button" variant="outline" @click="closeGuard.requestClose()">取消</Button>
        <Button type="button" :loading="saving" :disabled="saving" @click="handleSave">
          保存模板
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

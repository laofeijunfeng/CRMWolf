<script setup lang="ts">
import { ref, watch } from 'vue'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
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
const saving = ref(false)

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      name.value = props.defaultName.trim() !== '' ? props.defaultName : '我的自定义图表'
      description.value = ''
      shareToTeam.value = false
    }
  },
)

async function handleSave(): Promise<void> {
  const trimmed = name.value.trim()
  if (trimmed === '') {
    toast.warning('请输入模板名称')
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
    emit('update:open', false)
  } catch {
    toast.error('保存模板失败，请稍后重试')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Dialog :open="open" @update:open="emit('update:open', $event)">
    <DialogContent size="sm">
      <DialogHeader data-testid="dashboard-save-template-dialog">
        <DialogTitle>另存为图表模板</DialogTitle>
        <DialogDescription>保存后可在「添加图表」模板库中一键复用到其他看板</DialogDescription>
      </DialogHeader>

      <div class="flex flex-col gap-space-4 py-space-2">
        <div class="flex flex-col gap-1.5">
          <Label for="tpl-name-input">模板名称</Label>
          <Input
            id="tpl-name-input"
            v-model="name"
            placeholder="如：按产品月度签约额趋势"
            maxlength="120"
          />
        </div>

        <div class="flex flex-col gap-1.5">
          <Label for="tpl-desc-input">简短说明（可选）</Label>
          <Input
            id="tpl-desc-input"
            v-model="description"
            placeholder="一句话说明分析对象和口径"
            maxlength="255"
          />
        </div>

        <!-- Q1=A: strictly hidden for regular members without team_owner / sales_director role -->
        <div
          v-if="canShareTeamTemplate"
          class="flex items-center justify-between gap-space-3 rounded-lg border border-hairline bg-surface-inset px-space-3 py-space-3"
          data-testid="share-team-template-row"
        >
          <div>
            <p class="m-0 text-body font-medium text-foreground">共享为团队模板</p>
            <p class="m-0 text-caption text-muted-foreground">开启后全团队成员均可在「团队模板」中使用</p>
          </div>
          <Switch :model-value="shareToTeam" @update:model-value="shareToTeam = Boolean($event)" />
        </div>
      </div>

      <DialogFooter>
        <Button type="button" variant="outline" @click="emit('update:open', false)">取消</Button>
        <Button type="button" :disabled="saving" @click="handleSave">
          {{ saving ? '保存中…' : '保存模板' }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

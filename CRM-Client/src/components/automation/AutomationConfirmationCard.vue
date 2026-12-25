<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, Clock, ExternalLink, FileText, Pencil, ShieldAlert, X } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { RouterLink } from 'vue-router'
import automationApi from '@/api/automation'
import { Button } from '@/components/ui/button'
import InputField from '@/components/crmwolf/InputField.vue'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import TextareaField from '@/components/crmwolf/TextareaField.vue'
import { confirmDialog } from '@/utils/confirmDialog'
import { handleApiError } from '@/utils/errorHandler'
import type { AutomationConfirmation } from '@/schemas/automation'

interface Props {
  card: AutomationConfirmation
}

const props = defineProps<Props>()

const emit = defineEmits<{
  updated: [card: AutomationConfirmation]
}>()

const editing = ref(false)
const busy = ref(false)
const formDraft = ref<Record<string, string>>({})

const PAYLOAD_FIELD_LABELS: Record<string, string> = {
  title: '标题',
  content: '跟进内容',
  source_content: '跟进内容',
  due_at: '截止日期',
  description: '任务说明',
  next_action: '下一步计划',
  next_follow_time: '下次跟进时间',
  wechat_id: '微信号',
  email: '邮箱',
  position: '职位',
  department: '部门',
  remark: '补充备注',
  remark_append: '补充备注',
}

const syncDraftFromCard = (): void => {
  const next: Record<string, string> = {}
  for (const [k, v] of Object.entries(props.card.payload ?? {})) {
    next[k] = v === null || v === undefined ? '' : String(v)
  }
  if (props.card.write_key === 'follow_up_task') {
    if (!('title' in next)) next['title'] = ''
    if (!('due_at' in next)) next['due_at'] = ''
    if (!('description' in next)) next['description'] = ''
  } else if (props.card.write_key === 'customer_activity') {
    if (!('title' in next)) next['title'] = ''
    if (!('content' in next)) next['content'] = next['source_content'] ?? ''
    if (!('next_action' in next)) next['next_action'] = ''
  } else if (props.card.write_key === 'contact_supplement') {
    if (!('wechat_id' in next)) next['wechat_id'] = ''
    if (!('email' in next)) next['email'] = ''
    if (!('remark_append' in next)) next['remark_append'] = next['remark'] ?? ''
  }
  formDraft.value = next
}

watch(() => props.card, syncDraftFromCard, { immediate: true })

const isPending = computed(() => props.card.status === 'PENDING')
const canAct = computed(() => isPending.value && props.card.can_confirm !== false)

const targetLink = computed(() => {
  if (props.card.target_type === 'customer' && props.card.target_public_id !== null && props.card.target_public_id !== undefined && props.card.target_public_id !== '') {
    return `/customers?id=${props.card.target_public_id}`
  }
  return null
})

const displayEntries = computed(() =>
  Object.entries(props.card.payload ?? {})
    .filter(([, val]) => val !== null && val !== undefined && String(val).trim() !== '')
    .map(([key, val]) => ({
      key,
      label: PAYLOAD_FIELD_LABELS[key] ?? key,
      value: String(val),
    })),
)

const editableKeys = computed(() => Object.keys(formDraft.value))

const formatTime = (iso: string | null | undefined): string => {
  if (iso === null || iso === undefined || iso === '') return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  const h = String(date.getHours()).padStart(2, '0')
  const min = String(date.getMinutes()).padStart(2, '0')
  return `${date.getFullYear()}-${m}-${d} ${h}:${min}`
}

const handleSaveEdit = async (): Promise<void> => {
  busy.value = true
  try {
    const cleaned: Record<string, unknown> = {}
    for (const [k, v] of Object.entries(formDraft.value)) {
      if (v.trim() !== '') cleaned[k] = v.trim()
    }
    const updated = await automationApi.editConfirmation(props.card.public_id, props.card.version, cleaned)
    editing.value = false
    emit('updated', updated)
    toast.success('已保存待写入草稿修改')
  } catch (err) {
    handleApiError(err, '保存修改失败')
  } finally {
    busy.value = false
  }
}

const handleConfirm = async (): Promise<void> => {
  busy.value = true
  try {
    const updated = await automationApi.confirmCard(props.card.public_id)
    editing.value = false
    emit('updated', updated)
    toast.success('已确认并写入 CRM')
  } catch (err) {
    handleApiError(err, '确认写入失败')
  } finally {
    busy.value = false
  }
}

const handleCancel = async (): Promise<void> => {
  const confirmed = await confirmDialog('取消后本次草稿不会写入 CRM，确认取消吗？', '取消写入确认', {
    confirmText: '确认取消',
    cancelText: '再想想',
    variant: 'destructive',
  })
  if (!confirmed) return
  busy.value = true
  try {
    const updated = await automationApi.cancelCard(props.card.public_id)
    editing.value = false
    emit('updated', updated)
    toast.success('已取消本次写入')
  } catch (err) {
    handleApiError(err, '取消失败')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="flex flex-col gap-4 rounded-xl border border-border bg-card p-5 shadow-xs">
    <div class="flex flex-wrap items-start justify-between gap-2">
      <div>
        <div class="flex items-center gap-2">
          <h3 class="text-sm font-semibold text-foreground">{{ card.action_label }}</h3>
          <StatusBadge type="automationConfirmation" :status="card.status" size="small" />
        </div>
        <p class="mt-1 flex items-center gap-1.5 text-xs text-muted-foreground">
          <span>目标对象：</span>
          <RouterLink
            v-if="targetLink"
            :to="targetLink"
            class="inline-flex items-center gap-1 font-medium text-primary hover:underline"
          >
            {{ card.target_name }}
            <ExternalLink class="size-3" aria-hidden="true" />
          </RouterLink>
          <span v-else class="font-medium text-foreground">{{ card.target_name }}</span>
        </p>
      </div>
      <div class="flex items-center gap-1 text-xs text-muted-foreground">
        <Clock class="size-3.5" aria-hidden="true" />
        <span>截止确认：{{ formatTime(card.expires_at) }}</span>
      </div>
    </div>

    <div
      v-if="card.status === 'PENDING' && card.can_confirm === false"
      class="flex items-start gap-2 rounded-lg border border-border bg-muted/50 px-3.5 py-2.5 text-xs text-muted-foreground"
    >
      <ShieldAlert class="mt-0.5 size-4 shrink-0 text-foreground" aria-hidden="true" />
      <span>{{ card.denial_reason || '你没有目标对象的写入权限，当前卡片保持待确认状态，未写入 CRM。' }}</span>
    </div>

    <div
      v-if="card.status === 'EXPIRED'"
      class="rounded-lg border border-dashed border-border bg-muted/40 px-3.5 py-2.5 text-xs text-muted-foreground"
    >
      该确认卡已超过 7 天有效期，已自动失效且未写入 CRM。如需继续跟进，可重新运行自动化。
    </div>

    <div
      v-if="card.status === 'CONFIRMED' && card.receipt"
      class="rounded-lg border border-border bg-muted/30 px-3.5 py-2.5 text-xs text-foreground"
    >
      <div class="font-medium">{{ String(card.receipt['summary'] ?? '已成功写入 CRM') }}</div>
      <div v-if="card.confirmed_by" class="mt-1 text-muted-foreground">
        由 {{ card.confirmed_by.name }} 于 {{ formatTime(card.confirmed_at) }} 确认写入
      </div>
    </div>

    <div
      v-if="card.status === 'FAILED' && card.error_message"
      class="rounded-lg border border-destructive/40 bg-destructive/5 px-3.5 py-2.5 text-xs text-destructive"
    >
      {{ card.error_message }}
    </div>

    <div v-if="editing" class="flex flex-col gap-3 rounded-lg border border-border bg-muted/20 p-3.5">
      <div class="text-xs font-medium text-foreground">修改待写入内容</div>
      <template v-for="fieldKey in editableKeys" :key="fieldKey">
        <TextareaField
          v-if="fieldKey === 'content' || fieldKey === 'source_content' || fieldKey === 'description' || fieldKey === 'remark' || fieldKey === 'remark_append'"
          :model-value="formDraft[fieldKey] ?? ''"
          :label="PAYLOAD_FIELD_LABELS[fieldKey] ?? fieldKey"
          :disabled="busy"
          @update:model-value="(val) => { formDraft[fieldKey] = String(val ?? '') }"
        />
        <InputField
          v-else
          :model-value="formDraft[fieldKey] ?? ''"
          :label="PAYLOAD_FIELD_LABELS[fieldKey] ?? fieldKey"
          :disabled="busy"
          @update:model-value="(val) => { formDraft[fieldKey] = String(val) }"
        />
      </template>
      <div class="flex justify-end gap-2">
        <Button type="button" variant="outline" size="sm" :disabled="busy" @click="editing = false; syncDraftFromCard()">
          取消修改
        </Button>
        <Button type="button" size="sm" :disabled="busy" @click="handleSaveEdit">
          保存修改
        </Button>
      </div>
    </div>

    <dl v-else class="grid grid-cols-1 gap-2 rounded-lg bg-muted/30 p-3.5 text-xs">
      <div v-for="entry in displayEntries" :key="entry.key" class="grid grid-cols-[88px_1fr] gap-2">
        <dt class="text-muted-foreground">{{ entry.label }}</dt>
        <dd class="whitespace-pre-wrap break-words text-foreground">{{ entry.value }}</dd>
      </div>
    </dl>

    <div v-if="card.evidence.length > 0" class="flex flex-col gap-1.5">
      <div class="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
        <FileText class="size-3.5" aria-hidden="true" />
        <span>依据来源（只读工具查证）</span>
      </div>
      <ul class="flex flex-col gap-1.5">
        <li
          v-for="(item, idx) in card.evidence"
          :key="idx"
          class="rounded-md border border-border/60 bg-background px-3 py-2 text-xs"
        >
          <div class="font-medium text-foreground">{{ item.title || item.record_id || '业务记录' }}</div>
          <p v-if="item.detail" class="mt-0.5 text-muted-foreground">{{ item.detail }}</p>
        </li>
      </ul>
    </div>

    <div v-if="card.confirmer_users.length > 0" class="text-xs text-muted-foreground">
      指定确认人：{{ card.confirmer_users.map((u) => u.name).join('、') }}
    </div>

    <div v-if="isPending" class="flex flex-wrap items-center justify-end gap-2 border-t border-border pt-3">
      <Button
        type="button"
        variant="ghost"
        size="sm"
        :disabled="busy || !canAct"
        @click="handleCancel"
      >
        <X class="mr-1 size-3.5" aria-hidden="true" />
        取消
      </Button>
      <Button
        type="button"
        variant="outline"
        size="sm"
        :disabled="busy || !canAct || editing"
        @click="editing = true"
      >
        <Pencil class="mr-1 size-3.5" aria-hidden="true" />
        修改内容
      </Button>
      <Button
        type="button"
        size="sm"
        :disabled="busy || !canAct || editing"
        @click="handleConfirm"
      >
        <Check class="mr-1 size-3.5" aria-hidden="true" />
        确认写入
      </Button>
    </div>
  </section>
</template>

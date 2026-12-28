<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { AlertTriangle, Check, CheckCircle2, Clock, ExternalLink, FileText, Pencil, ShieldAlert, X } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { RouterLink } from 'vue-router'
import automationApi from '@/api/automation'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import DateField from '@/components/crmwolf/DateField.vue'
import InputField from '@/components/crmwolf/InputField.vue'
import PersonAvatar from '@/components/crmwolf/PersonAvatar.vue'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import TextareaField from '@/components/crmwolf/TextareaField.vue'
import { confirmDialog } from '@/utils/confirmDialog'
import { handleApiError } from '@/utils/errorHandler'
import { formatLocalDate } from '@/utils/format'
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
const activeAction = ref<'save' | 'confirm' | 'cancel' | null>(null)
const formDraft = ref<Record<string, string>>({})

const DATE_FIELD_KEYS = new Set(['due_at', 'next_follow_time'])
const TEXTAREA_FIELD_KEYS = new Set(['content', 'source_content', 'description', 'remark', 'remark_append'])

const parseDraftDate = (raw: string | undefined): Date | null => {
  if (raw === undefined || raw.trim() === '') return null
  const trimmed = raw.trim()
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed)
  if (match) {
    const local = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]))
    if (!Number.isNaN(local.getTime())) return local
  }
  const parsed = new Date(trimmed)
  return Number.isNaN(parsed.getTime()) ? null : parsed
}

const applyDraftDate = (fieldKey: string, val: Date | null): void => {
  if (val === null) {
    formDraft.value[fieldKey] = ''
    return
  }
  const datePart = formatLocalDate(val)
  const existing = (formDraft.value[fieldKey] ?? '').trim()
  if (/(?:Z|[+-]\d{2}:?\d{2})$/i.test(existing)) {
    const prev = new Date(existing)
    if (!Number.isNaN(prev.getTime())) {
      const combined = new Date(
        val.getFullYear(),
        val.getMonth(),
        val.getDate(),
        prev.getHours(),
        prev.getMinutes(),
        prev.getSeconds(),
        prev.getMilliseconds(),
      )
      formDraft.value[fieldKey] = combined.toISOString()
      return
    }
  }
  const naiveSuffix = /^\d{4}-\d{2}-\d{2}([T\s]\d{2}:\d{2}(?::\d{2})?)$/.exec(existing)?.[1]
  formDraft.value[fieldKey] = naiveSuffix !== undefined && naiveSuffix !== '' ? `${datePart}${naiveSuffix}` : datePart
}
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
  activeAction.value = 'save'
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
    activeAction.value = null
  }
}

const handleConfirm = async (): Promise<void> => {
  busy.value = true
  activeAction.value = 'confirm'
  try {
    const updated = await automationApi.confirmCard(props.card.public_id)
    editing.value = false
    emit('updated', updated)
    toast.success('已确认并写入 CRM')
  } catch (err) {
    handleApiError(err, '确认写入失败')
  } finally {
    busy.value = false
    activeAction.value = null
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
  activeAction.value = 'cancel'
  try {
    const updated = await automationApi.cancelCard(props.card.public_id)
    editing.value = false
    emit('updated', updated)
    toast.success('已取消本次写入')
  } catch (err) {
    handleApiError(err, '取消失败')
  } finally {
    busy.value = false
    activeAction.value = null
  }
}
</script>

<template>
  <Card class="flex flex-col gap-space-4 p-space-4">
    <div class="flex flex-wrap items-start justify-between gap-space-2">
      <div>
        <div class="flex items-center gap-space-2">
          <h3 class="text-body-strong text-foreground">{{ card.action_label }}</h3>
          <StatusBadge type="automationConfirmation" :status="card.status" size="small" />
        </div>
        <p class="mt-space-1 flex items-center gap-space-1 text-caption text-muted-foreground">
          <span>目标对象：</span>
          <RouterLink
            v-if="targetLink"
            :to="targetLink"
            class="inline-flex items-center gap-space-1 font-medium text-brand hover:underline"
          >
            {{ card.target_name }}
            <ExternalLink class="size-3" aria-hidden="true" />
          </RouterLink>
          <span v-else class="font-medium text-foreground">{{ card.target_name }}</span>
        </p>
      </div>
      <div class="flex items-center gap-space-1 text-caption tabular-nums text-muted-foreground">
        <Clock class="size-3.5" aria-hidden="true" />
        <span>截止确认：{{ formatTime(card.expires_at) }}</span>
      </div>
    </div>

    <Alert v-if="card.status === 'PENDING' && card.can_confirm === false" variant="warning">
      <ShieldAlert class="size-4" aria-hidden="true" />
      <AlertDescription>
        {{ card.denial_reason || '你没有目标对象的写入权限，当前卡片保持待确认状态，未写入 CRM。' }}
      </AlertDescription>
    </Alert>

    <Alert v-if="card.status === 'EXPIRED'" variant="warning">
      <Clock class="size-4" aria-hidden="true" />
      <AlertDescription>
        该确认卡已超过 7 天有效期，已自动失效且未写入 CRM。如需继续跟进，可重新运行自动化。
      </AlertDescription>
    </Alert>

    <Alert v-if="card.status === 'CONFIRMED' && card.receipt" variant="success">
      <CheckCircle2 class="size-4" aria-hidden="true" />
      <AlertTitle>{{ String(card.receipt['summary'] ?? '已成功写入 CRM') }}</AlertTitle>
      <AlertDescription v-if="card.confirmed_by" class="mt-space-1 flex flex-wrap items-center gap-space-1">
        <span>由</span>
        <PersonAvatar size="xs" :name="card.confirmed_by.name" :seed="card.confirmed_by.id" />
        <span class="tabular-nums">于 {{ formatTime(card.confirmed_at) }} 确认写入</span>
      </AlertDescription>
    </Alert>

    <Alert v-if="card.status === 'FAILED' && card.error_message" variant="destructive">
      <AlertTriangle class="size-4" aria-hidden="true" />
      <AlertDescription>{{ card.error_message }}</AlertDescription>
    </Alert>

    <div v-if="editing" class="flex flex-col gap-space-3 rounded-lg border border-hairline bg-muted/20 p-space-4">
      <div class="text-caption font-medium text-foreground">修改待写入内容</div>
      <template v-for="fieldKey in editableKeys" :key="fieldKey">
        <DateField
          v-if="DATE_FIELD_KEYS.has(fieldKey)"
          :model-value="parseDraftDate(formDraft[fieldKey])"
          :label="PAYLOAD_FIELD_LABELS[fieldKey] ?? fieldKey"
          placeholder="选择日期"
          :disabled="busy"
          @update:model-value="(val) => applyDraftDate(fieldKey, val)"
        />
        <TextareaField
          v-else-if="TEXTAREA_FIELD_KEYS.has(fieldKey)"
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
      <div class="flex justify-end gap-space-2 pt-space-1">
        <Button
          type="button"
          variant="outline"
          size="sm"
          :disabled="busy"
          @click="editing = false; syncDraftFromCard()"
        >
          取消修改
        </Button>
        <Button
          type="button"
          size="sm"
          :loading="activeAction === 'save'"
          :disabled="busy"
          @click="handleSaveEdit"
        >
          保存修改
        </Button>
      </div>
    </div>

    <dl v-else class="grid grid-cols-1 gap-space-2 rounded-lg bg-muted/30 p-space-3 text-caption">
      <div
        v-for="entry in displayEntries"
        :key="entry.key"
        class="flex flex-col gap-space-1 sm:flex-row sm:gap-space-3"
      >
        <dt class="text-muted-foreground sm:w-24 sm:shrink-0">{{ entry.label }}</dt>
        <dd class="min-w-0 flex-1 whitespace-pre-wrap break-words text-foreground">{{ entry.value }}</dd>
      </div>
    </dl>

    <div v-if="card.evidence.length > 0" class="flex flex-col gap-space-2">
      <div class="flex items-center gap-space-1 text-caption font-medium text-muted-foreground">
        <FileText class="size-3.5" aria-hidden="true" />
        <span>依据来源（只读工具查证）</span>
      </div>
      <ul class="flex flex-col gap-space-2">
        <li
          v-for="(item, idx) in card.evidence"
          :key="idx"
          class="rounded-md border border-hairline bg-background px-space-3 py-space-2 text-caption"
        >
          <div class="font-medium text-foreground">{{ item.title || item.record_id || '业务记录' }}</div>
          <p v-if="item.detail" class="mt-space-1 text-muted-foreground">{{ item.detail }}</p>
        </li>
      </ul>
    </div>

    <div
      v-if="card.confirmer_users.length > 0"
      class="flex flex-wrap items-center gap-space-2 text-caption text-muted-foreground"
    >
      <span>指定确认人：</span>
      <span class="inline-flex flex-wrap items-center gap-space-2">
        <PersonAvatar
          v-for="user in card.confirmer_users"
          :key="user.id"
          size="xs"
          :name="user.name"
          :seed="user.id"
        />
      </span>
    </div>

    <div
      v-if="isPending && !editing"
      class="flex flex-wrap items-center justify-end gap-space-2 border-t border-hairline pt-space-3"
    >
      <Button
        type="button"
        variant="ghost"
        size="sm"
        :loading="activeAction === 'cancel'"
        :disabled="busy || !canAct"
        @click="handleCancel"
      >
        <X class="size-3.5" aria-hidden="true" />
        取消
      </Button>
      <Button
        type="button"
        variant="outline"
        size="sm"
        :disabled="busy || !canAct"
        @click="editing = true"
      >
        <Pencil class="size-3.5" aria-hidden="true" />
        修改内容
      </Button>
      <Button
        type="button"
        size="sm"
        :loading="activeAction === 'confirm'"
        :disabled="busy || !canAct"
        @click="handleConfirm"
      >
        <Check class="size-3.5" aria-hidden="true" />
        确认写入
      </Button>
    </div>
  </Card>
</template>

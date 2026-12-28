<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { assistantSettingsApi } from '@/api/assistantSettings'
import type { SavedQuestionView } from '@/schemas/assistantSettings'
import { assistantApiErrorDetail } from '@/components/sales-assistant/assistantApiError'
import { InputField, TextareaField } from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle
} from '@/components/ui/dialog'
import { confirmDiscardChanges } from '@/utils/confirmDialog'

const props = defineProps<{
  open: boolean
  initialContent: string
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  saved: [question: SavedQuestionView]
}>()

const TITLE_MAX_LENGTH = 60
const CONTENT_MAX_LENGTH = 2000
const TITLE_PREVIEW_LENGTH = 12
const TITLE_FIELD_ID = 'saved-question-title'
const CONTENT_FIELD_ID = 'saved-question-content'
const SERVER_ERROR_ID = 'saved-question-error'
const SAVE_FAILED_MESSAGE = '保存失败，请稍后重试'

/** 标题默认取内容的前 12 个字；按字符而不是 UTF-16 码元截断，避免切开表情。 */
const previewTitleOf = (content: string): string => Array.from(content.trim()).slice(0, TITLE_PREVIEW_LENGTH).join('')

const title = ref('')
const content = ref('')
const clientRequestId = ref('')
const saving = ref(false)
const closeGuardPending = ref(false)
const titleError = ref('')
const contentError = ref('')
const serverError = ref('')

const trimmedTitle = computed(() => title.value.trim())
const trimmedContent = computed(() => content.value.trim())

const hasFormChanges = computed(() => (
  title.value !== previewTitleOf(props.initialContent) || content.value !== props.initialContent
))

const reset = (): void => {
  title.value = previewTitleOf(props.initialContent)
  content.value = props.initialContent
  clientRequestId.value = crypto.randomUUID()
  titleError.value = ''
  contentError.value = ''
  serverError.value = ''
}

const handleDialogOpenChange = async (open: boolean): Promise<void> => {
  if (open) return
  if (saving.value || closeGuardPending.value) return
  if (!hasFormChanges.value) {
    emit('update:open', false)
    return
  }
  closeGuardPending.value = true
  try {
    if (await confirmDiscardChanges('close')) emit('update:open', false)
  } finally {
    closeGuardPending.value = false
  }
}

const save = async (): Promise<void> => {
  if (saving.value) return
  serverError.value = ''
  titleError.value = trimmedTitle.value === '' ? '请填写标题' : ''
  contentError.value = trimmedContent.value === '' ? '请填写内容' : ''
  if (titleError.value !== '' || contentError.value !== '') {
    document.getElementById(titleError.value !== '' ? TITLE_FIELD_ID : CONTENT_FIELD_ID)?.focus()
    return
  }
  saving.value = true
  try {
    const question = await assistantSettingsApi.createSavedQuestion({
      title: trimmedTitle.value,
      content: trimmedContent.value,
      client_request_id: clientRequestId.value
    })
    emit('saved', question)
    emit('update:open', false)
  } catch (error) {
    serverError.value = assistantApiErrorDetail(error, SAVE_FAILED_MESSAGE)
    // The alert is created in this tick: wait for the DOM before moving focus to it.
    await nextTick()
    document.getElementById(SERVER_ERROR_ID)?.focus()
  } finally {
    saving.value = false
  }
}

// 打开时或宿主换了一段提问时，用这段提问重新预填。
watch([(): boolean => props.open, (): string => props.initialContent], ([open]): void => {
  if (open) reset()
}, { immediate: true })
</script>

<template>
  <Dialog :open="open" @update:open="handleDialogOpenChange">
    <DialogContent size="md">
      <DialogHeader>
        <DialogTitle>把这次提问存为问法</DialogTitle>
        <DialogDescription class="text-caption text-muted-foreground">
          保存后可以在输入框的「/」菜单里直接选用。
        </DialogDescription>
      </DialogHeader>

      <form class="grid gap-space-4" novalidate @submit.prevent="save">
        <InputField
          :id="TITLE_FIELD_ID"
          :model-value="title"
          label="标题"
          placeholder="给这次提问起个名字"
          :maxlength="TITLE_MAX_LENGTH"
          :error="titleError"
          required
          @update:model-value="title = String($event)"
        />
        <TextareaField
          :id="CONTENT_FIELD_ID"
          :model-value="content"
          label="内容"
          :rows="6"
          :maxlength="CONTENT_MAX_LENGTH"
          :error="contentError"
          required
          @update:model-value="content = $event === undefined ? '' : String($event)"
        />
        <p
          v-if="serverError"
          :id="SERVER_ERROR_ID"
          class="m-0 text-caption font-medium text-tone-danger"
          role="alert"
          tabindex="-1"
        >{{ serverError }}</p>

        <DialogFooter>
          <Button type="button" variant="outline" class="max-[767px]:min-h-touch-target" :disabled="saving" @click="handleDialogOpenChange(false)">取消</Button>
          <Button type="submit" class="max-[767px]:min-h-touch-target" :loading="saving">保存</Button>
        </DialogFooter>
      </form>
    </DialogContent>
  </Dialog>
</template>

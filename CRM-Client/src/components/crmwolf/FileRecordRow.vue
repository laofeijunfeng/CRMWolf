<script setup lang="ts">
/**
 * FileRecordRow - 详情抽屉里的一份附件（电脑端，1 行 = 1 个文件）
 *
 * 文件图标 + 名称 + 说明，行尾「预览 / 下载」常显，不靠悬停。能预览的格式才有「预览」：
 * 文件还在取时按钮先占位，取不到就只留下载；`onDemand` 是点「预览」才去取的文件（审批附件）。
 * `blocked` 是已作废的文件：名称变灰，按钮置灰写「不能下载」。
 */
import { computed } from 'vue'
import { Download, Eye } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { DetailRecordRow, type DetailTone } from '@/components/ui/detail-sheet'
import type { FileAttachmentItem } from '@/types/fileAttachment'
import { getFileIcon, getFilePreviewKind } from './filePreview'

interface Props {
  file: FileAttachmentItem
  /** 第二行说明；缺省用 file.description */
  note?: string | undefined
  tone?: DetailTone | undefined
  /** 下载是这一行的主要动作（浅蓝）；并列的次要文件传 false，和预览一样描边 */
  primary?: boolean
  blocked?: boolean
  onDemand?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  note: undefined,
  tone: 'brand',
  primary: true,
  blocked: false,
  onDemand: false,
})

const emit = defineEmits<{
  preview: [file: FileAttachmentItem]
  download: [file: FileAttachmentItem]
}>()

const preparing = computed<boolean>(() => props.file.status === 'processing')
const previewable = computed<boolean>(() => (
  !props.blocked
    && getFilePreviewKind(props.file) !== 'unsupported'
    && (props.onDemand || preparing.value || (props.file.url ?? '') !== '')
))
const noteText = computed<string>(() => props.note ?? props.file.description ?? '')
const errorText = computed<string>(() => (props.file.status === 'error' ? props.file.errorMessage ?? '' : ''))
</script>

<template>
  <DetailRecordRow :name="props.file.name" :icon="getFileIcon(props.file)" :tone="props.blocked ? 'neutral' : props.tone" :muted="props.blocked">
    <template v-if="$slots['badges']" #badges>
      <slot name="badges" />
    </template>
    <template v-if="noteText !== '' || errorText !== ''" #sub>
      <span v-if="noteText !== ''" :class="{ 'text-tone-success': props.file.descriptionTone === 'success' }">{{ noteText }}</span>
      <span v-if="errorText !== ''" class="text-tone-warning">{{ errorText }}</span>
    </template>
    <template #actions>
      <Button
        v-if="previewable"
        type="button"
        variant="outline"
        size="sm"
        class="bg-card"
        :aria-label="`预览${props.file.name}`"
        :loading="preparing"
        @click="emit('preview', props.file)"
      >
        <Eye aria-hidden="true" />
        预览
      </Button>
      <Button v-if="props.blocked" type="button" variant="outline" size="sm" class="bg-card" disabled>
        <Download aria-hidden="true" />
        不能下载
      </Button>
      <Button
        v-else
        type="button"
        :variant="props.primary ? 'soft' : 'outline'"
        size="sm"
        :class="{ 'bg-card': !props.primary }"
        :aria-label="`下载${props.file.name}`"
        @click="emit('download', props.file)"
      >
        <Download aria-hidden="true" />
        下载
      </Button>
    </template>
  </DetailRecordRow>
</template>

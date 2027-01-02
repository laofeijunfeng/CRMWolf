<script setup lang="ts">
/**
 * InvoiceRecordEntry - 发票详情「重开记录 / 冲红记录」里的一条（电脑端）
 *
 * 标题行（第几次 · 状态、金额、日期、行尾动作）→ 字段（#fields）→ 发票文件 → 默认插槽（重开审批进度）。
 */
import type { Component } from 'vue'
import { Badge } from '@/components/ui/badge'
import { DetailRecordRow, DetailRowList, type DetailTone } from '@/components/ui/detail-sheet'
import FileRecordRow from '@/components/crmwolf/FileRecordRow.vue'
import type { FileAttachmentItem } from '@/types/fileAttachment'
import type { InvoiceRecordFile } from './invoiceRecordFile'

interface Props {
  title: string
  icon: Component
  tone: DetailTone
  amount?: string | undefined
  date: string
  files: InvoiceRecordFile[]
}

withDefaults(defineProps<Props>(), {
  amount: undefined,
})

const emit = defineEmits<{
  preview: [file: FileAttachmentItem]
  download: [file: FileAttachmentItem]
}>()
</script>

<template>
  <article class="flex min-w-0 flex-col gap-space-3 border-t border-hairline px-space-4 py-space-3 first:border-t-0">
    <DetailRecordRow :name="title" :icon="icon" :tone="tone" :amount="amount">
      <template v-if="$slots['badges']" #badges>
        <slot name="badges" />
      </template>
      <template #actions>
        <span class="text-control-sm text-muted-foreground tabular-nums">{{ date }}</span>
        <slot name="action" />
      </template>
    </DetailRecordRow>

    <div class="overflow-hidden rounded-md border border-hairline bg-surface-inset">
      <slot name="fields" />
    </div>

    <div v-if="files.length > 0" class="overflow-hidden rounded-md border border-hairline">
      <DetailRowList :items="files" :collapse="false">
        <template #itemMain="{ item }">
          <FileRecordRow
            :file="item.file"
            :tone="item.tone"
            :primary="item.current"
            @preview="emit('preview', $event)"
            @download="emit('download', $event)"
          >
            <template v-if="item.current" #badges>
              <Badge variant="status" data-tone="success">当前有效</Badge>
            </template>
          </FileRecordRow>
        </template>
      </DetailRowList>
    </div>

    <div v-if="$slots['default']" class="rounded-md border border-hairline bg-surface-inset px-space-4 pb-space-3">
      <slot />
    </div>
  </article>
</template>

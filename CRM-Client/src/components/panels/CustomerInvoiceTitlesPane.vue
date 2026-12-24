<script setup lang="ts">
/**
 * CustomerInvoiceTitlesPane - 客户开票信息的纸面清单（客户信息右栏，和联系人同一套表结构）
 *
 * 列：抬头（名称 + 企业 / 个人 · 默认）/ 税号（可复制）/ 开户行 · 账号（可复制）/ 地址 · 电话 / 操作。
 * 行尾：复制全部开票信息 / 设为默认 / 编辑 / 删除，悬停或聚焦才出现；抬头右上角的「＋」由宿主画。
 */
import { Copy, Pencil, Star, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { PaperList, type PaperColumn } from '@/components/ui/detail-sheet'
import CopyableText from '@/components/crmwolf/CopyableText.vue'
import { copyToClipboard } from '@/utils/clipboard'
import { formatInvoiceTitleCopy } from '@/utils/approvalInvoiceBilling'
import type { InvoiceTitleResponse } from '@/api/invoice'

interface Props {
  titles: InvoiceTitleResponse[]
  canEditTitle?: boolean
  canDeleteTitle?: boolean
  canSetDefaultTitle?: boolean
}

withDefaults(defineProps<Props>(), {
  canEditTitle: false,
  canDeleteTitle: false,
  canSetDefaultTitle: false,
})

const emit = defineEmits<{
  edit: [title: InvoiceTitleResponse]
  delete: [titleId: number]
  'set-default': [titleId: number]
}>()

const columns: PaperColumn[] = [
  // 税号定宽（统一社会信用代码 18 位），不换行；其余列分剩下的
  { key: 'title', label: '抬头', width: 'minmax(0, 1fr)' },
  { key: 'tax', label: '税号', width: '160px' },
  { key: 'bank', label: '开户行 · 账号', width: 'minmax(0, 1.1fr)' },
  { key: 'addr', label: '地址 · 电话', width: 'minmax(0, 1.1fr)' },
  { key: 'acts', label: '操作', width: '120px' },
]

const typeLabel = (title: InvoiceTitleResponse): string => (title.title_type === 'COMPANY' ? '企业' : '个人')

const copyAll = (title: InvoiceTitleResponse): void => {
  void copyToClipboard(formatInvoiceTitleCopy(title), '全部开票信息')
}
</script>

<template>
  <PaperList :columns="columns" :items="titles" empty-text="还没有开票信息" data-testid="customer-invoice-titles-paper">
    <template #row="{ item }">
      <span class="plist__stack">
        <span class="plist__name">{{ item.title }}</span>
        <span class="plist__chips">
          <span class="plist__chip">{{ typeLabel(item) }}</span>
          <span v-if="item.is_default" class="plist__chip">默认</span>
        </span>
      </span>
      <span v-if="item.taxpayer_id" class="plist__clip"><CopyableText :value="item.taxpayer_id" label="税号" /></span>
      <span v-else class="plist__sub">-</span>
      <span class="plist__stack">
        <span class="plist__text">{{ item.bank_name ?? '-' }}</span>
        <span v-if="item.bank_account" class="plist__clip"><CopyableText :value="item.bank_account" label="银行账号" /></span>
      </span>
      <span class="plist__stack">
        <span v-if="item.phone" class="plist__clip"><CopyableText :value="item.phone" label="电话" :mono="false" /></span>
        <span v-if="item.address || !item.phone" class="plist__sub">{{ item.address ?? '-' }}</span>
      </span>
      <span class="plist__acts">
        <Button variant="ghost" size="icon-sm" :aria-label="`复制 ${item.title} 的全部开票信息`" @click="copyAll(item)">
          <Copy class="w-4 h-4" aria-hidden="true" />
        </Button>
        <Button
          v-if="canSetDefaultTitle && !item.is_default"
          variant="ghost"
          size="icon-sm"
          :aria-label="`将 ${item.title} 设为默认发票抬头`"
          @click="emit('set-default', item.id)"
        >
          <Star class="w-4 h-4" aria-hidden="true" />
        </Button>
        <Button v-if="canEditTitle" variant="ghost" size="icon-sm" :aria-label="`编辑发票抬头 ${item.title}`" @click="emit('edit', item)">
          <Pencil class="w-4 h-4" aria-hidden="true" />
        </Button>
        <Button v-if="canDeleteTitle" variant="ghost" size="icon-sm" :aria-label="`删除发票抬头 ${item.title}`" @click="emit('delete', item.id)">
          <Trash2 class="w-4 h-4" aria-hidden="true" />
        </Button>
      </span>
    </template>
  </PaperList>
</template>

<script setup lang="ts">
/**
 * CustomerRelationsPane - 客户关联客户的纸面清单（客户信息右栏，和联系人同一套表结构）
 *
 * 列：客户（可点进去）/ 关系（方向）/ 授权 · 城市（最紧急的一条 + 产品数 + 到期）/ 操作；
 * 备注写在客户格次行；行尾 编辑 / 删除 悬停或聚焦才出现。
 */
import { Pencil, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { PaperList, type PaperColumn } from '@/components/ui/detail-sheet'
import { CUSTOMER_RELATION_DIRECTION_META } from '@/utils/customerRelation'
import { relatedCustomerLicenseMeta } from '@/utils/licenseStatus'
import type { CustomerRelationResponse } from '@/api/customer'

interface Props {
  relations: CustomerRelationResponse[]
  canEdit?: boolean
  canDelete?: boolean
  canNavigate?: boolean
}

withDefaults(defineProps<Props>(), {
  canEdit: false,
  canDelete: false,
  canNavigate: false,
})

const emit = defineEmits<{
  edit: [relation: CustomerRelationResponse]
  delete: [relation: CustomerRelationResponse]
  'view-customer': [customerId: string]
}>()

const columns: PaperColumn[] = [
  { key: 'name', label: '客户', width: 'minmax(0, 1.3fr)' },
  { key: 'relation', label: '关系', width: 'minmax(0, 0.7fr)' },
  { key: 'license', label: '授权 · 城市', width: 'minmax(0, 2fr)' },
  { key: 'acts', label: '操作', width: '86px' },
]

const nameOf = (item: CustomerRelationResponse): string => item.related_customer.account_name
const relationLabel = (item: CustomerRelationResponse): string => CUSTOMER_RELATION_DIRECTION_META[item.direction]?.label ?? item.direction
</script>

<template>
  <PaperList :columns="columns" :items="relations" empty-text="还没有关联客户" data-testid="customer-relations-paper">
    <template #row="{ item }">
      <span class="plist__stack">
        <button
          v-if="canNavigate"
          type="button"
          class="plist__name"
          :aria-label="`查看客户 ${nameOf(item)}`"
          @click="emit('view-customer', item.related_customer.id)"
        >
          {{ nameOf(item) }}
        </button>
        <span v-else class="plist__name">{{ nameOf(item) }}</span>
        <span v-if="item.remark" class="plist__sub">备注：{{ item.remark }}</span>
      </span>
      <span class="plist__chips">
        <span class="plist__chip">{{ relationLabel(item) }}</span>
      </span>
      <span class="plist__text">{{ relatedCustomerLicenseMeta(item.related_customer) }}</span>
      <span v-if="canEdit || canDelete" class="plist__acts">
        <Button v-if="canEdit" variant="ghost" size="icon-sm" :aria-label="`编辑关联 ${nameOf(item)}`" @click="emit('edit', item)">
          <Pencil class="w-4 h-4" aria-hidden="true" />
        </Button>
        <Button v-if="canDelete" variant="ghost" size="icon-sm" :aria-label="`解除关联 ${nameOf(item)}`" @click="emit('delete', item)">
          <Trash2 class="w-4 h-4" aria-hidden="true" />
        </Button>
      </span>
      <span v-else />
    </template>
  </PaperList>
</template>

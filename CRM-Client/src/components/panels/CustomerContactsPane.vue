<script setup lang="ts">
/**
 * CustomerContactsPane - 客户联系人的纸面清单（v2 右栏，图 73）
 *
 * 列名 姓名 / 联系方式 / 角色 / 操作；行 56px、发丝线分隔（PaperList）；
 * 姓名格 = 28px 首字圆 + 姓名（14/500）+ 职位（12/16）；联系方式两行品牌色虚线（不带图标）；
 * 角色格 = 「主要联系人」「决策者」胶囊；行尾编辑 / 设为主要 / 删除悬停或聚焦才出现。
 * 客户信息右栏的清单都是这一种表结构（PaperList）：团队成员 / 开票信息 / 交易主体 / 部署环境 / 关联客户 / 授权。
 */
import { Pencil, Star, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { PaperList, type PaperColumn } from '@/components/ui/detail-sheet'
import CopyableText from '@/components/crmwolf/CopyableText.vue'
import type { ContactResponse } from '@/api/customer'

interface Props {
  contacts: ContactResponse[]
  canEdit?: boolean
  canDelete?: boolean
  canSetPrimary?: boolean
}

withDefaults(defineProps<Props>(), {
  canEdit: true,
  canDelete: true,
  canSetPrimary: true,
})

const emit = defineEmits<{
  edit: [contact: ContactResponse]
  delete: [contactId: number]
  'set-primary': [contactId: number]
}>()

// 1080 单抽屉 / 702 并排右栏下与设计稿同一组列宽（190 / 224 / 104 + 操作）
const columns: PaperColumn[] = [
  { key: 'name', label: '姓名', width: 'minmax(0, 1.83fr)' },
  { key: 'contact', label: '联系方式', width: 'minmax(0, 2.15fr)' },
  { key: 'role', label: '角色', width: 'minmax(0, 1fr)' },
  { key: 'acts', label: '操作', width: '86px' },
]

const initialOf = (contact: ContactResponse): string => contact.name.charAt(0)
</script>

<template>
  <PaperList :columns="columns" :items="contacts" empty-text="还没有联系人" class="contacts-pane">
    <template #row="{ item }">
      <span class="plist__who">
        <span class="plist__ava" aria-hidden="true">{{ initialOf(item) }}</span>
        <span class="plist__stack">
          <span class="plist__name">{{ item.name }}</span>
          <span v-if="item.position?.trim()" class="plist__sub">{{ item.position }}</span>
        </span>
      </span>
      <span class="contacts-pane__ct">
        <CopyableText v-if="item.mobile" :value="item.mobile" label="联系电话" :mono="false" />
        <CopyableText v-if="item.email" :value="item.email" label="邮箱" :mono="false" />
        <span v-if="!item.mobile && !item.email" class="plist__sub">-</span>
      </span>
      <span class="plist__chips">
        <span v-if="item.is_primary" class="plist__chip">主要联系人</span>
        <span v-if="item.is_decision_maker" class="plist__chip">决策者</span>
      </span>
      <span class="plist__acts">
        <Button
          v-if="canEdit"
          variant="ghost"
          size="icon-sm"
          :aria-label="`编辑联系人 ${item.name}`"
          @click="emit('edit', item)"
        >
          <Pencil class="w-4 h-4" aria-hidden="true" />
        </Button>
        <Button
          v-if="canSetPrimary && !item.is_primary"
          variant="ghost"
          size="icon-sm"
          :aria-label="`将 ${item.name} 设为主要联系人`"
          @click="emit('set-primary', item.id)"
        >
          <Star class="w-4 h-4" aria-hidden="true" />
        </Button>
        <Button
          v-if="canDelete"
          variant="ghost"
          size="icon-sm"
          :aria-label="`删除联系人 ${item.name}`"
          @click="emit('delete', item.id)"
        >
          <Trash2 class="w-4 h-4" aria-hidden="true" />
        </Button>
      </span>
    </template>
  </PaperList>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

// 联系方式：手机 / 邮箱两行（可复制，品牌色虚线，不带图标）
.contacts-pane__ct {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  font-variant-numeric: tabular-nums;
}
</style>

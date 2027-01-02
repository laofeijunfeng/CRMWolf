<script setup lang="ts">
/**
 * ContactsPanel.vue - 客户「联系人」卡片
 *
 * 桌面：一行一位——姓名 + 主要联系人 / 决策者徽标 + 职位，第二行电话、邮箱点一下复制；
 * 设为主要、编辑、删除常显在行尾。移动端（< 768px）沿用分行皮肤与「···」行菜单。
 */
import { Contact, Mail, Pencil, Phone, Plus, Star, Trash2 } from 'lucide-vue-next'
import { Badge } from '@/components/ui/badge'
import { DetailGroup, DetailIconButton, DetailRecordRow, DetailRowList, type DetailGroupState } from '@/components/ui/detail-sheet'
import CopyableText from '@/components/crmwolf/CopyableText.vue'
import MobileMonogram from '@/components/crmwolf/MobileMonogram.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { getPersonAvatarMonogram, getPersonAvatarTone } from '@/utils/personAvatar'
import type { ActionConfig } from '@/components/crmwolf/tableRowActionTypes'
import type { ContactResponse } from '@/api/customer'

interface Props {
  customerId: string
  contacts: ContactResponse[]
  state?: DetailGroupState
  showAdd?: boolean
  canEdit?: boolean
  canDelete?: boolean
  canSetPrimary?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  state: 'ready',
  showAdd: true,
  canEdit: true,
  canDelete: true,
  canSetPrimary: true
})

const emit = defineEmits<{
  'add': []
  'edit': [contact: ContactResponse]
  'delete': [contactId: number]
  'set-primary': [contactId: number]
  'retry': []
}>()

const isMobile = useMobileViewport()

const contactRowActions = (contact: ContactResponse): ActionConfig[] => [
  { id: 'edit', label: '编辑', icon: Pencil, visible: props.canEdit, handler: () => emit('edit', contact) },
  {
    label: '设为主要联系人',
    icon: Star,
    visible: props.canSetPrimary && !contact.is_primary,
    handler: () => emit('set-primary', contact.id)
  },
  {
    id: 'delete',
    label: '删除',
    icon: Trash2,
    destructive: true,
    separator: true,
    visible: props.canDelete,
    handler: () => emit('delete', contact.id)
  }
]
</script>

<template>
  <DetailGroup
    title="联系人"
    :count="contacts.length"
    :icon="Contact"
    tone="info"
    :state="state"
    mobile-card
    empty-text="还没有联系人"
    :action-label="showAdd ? '添加联系人' : undefined"
    :action-icon="Plus"
    @action="emit('add')"
    @retry="emit('retry')"
  >
    <template v-if="$slots['headerExtra']" #headerExtra>
      <slot name="headerExtra" />
    </template>

    <DetailRowList
      :items="contacts"
      empty-text="还没有联系人"
      unit="位联系人"
      :row-actions="contactRowActions"
    >
      <!-- 移动端行首单字头像 -->
      <template v-if="isMobile" #itemAvatar="{ item }">
        <MobileMonogram :name="item.name" />
      </template>

      <template #itemMain="{ item }">
        <DetailRecordRow
          v-if="!isMobile"
          :name="item.name"
          :initial="getPersonAvatarMonogram(item.name)"
          :tone="getPersonAvatarTone(item.name)"
          :note="item.position"
        >
          <template #badges>
            <Badge v-if="item.is_primary" variant="status" data-tone="neutral">主要联系人</Badge>
            <Badge v-if="item.is_decision_maker" variant="status" data-tone="brand">决策者</Badge>
          </template>
          <template v-if="item.mobile || item.email" #sub>
            <CopyableText v-if="item.mobile" variant="chip" :icon="Phone" :value="item.mobile" label="联系电话" />
            <CopyableText v-if="item.email" variant="chip" :icon="Mail" :value="item.email" label="邮箱" />
          </template>
          <template v-if="canEdit || canDelete || (canSetPrimary && !item.is_primary)" #actions>
            <DetailIconButton
              v-if="canSetPrimary && !item.is_primary"
              :icon="Star"
              :label="`将 ${item.name} 设为主要联系人`"
              tip="设为主要联系人"
              @click="emit('set-primary', item.id)"
            />
            <DetailIconButton v-if="canEdit" :icon="Pencil" :label="`编辑联系人 ${item.name}`" tip="编辑" @click="emit('edit', item)" />
            <DetailIconButton v-if="canDelete" :icon="Trash2" :label="`删除联系人 ${item.name}`" tip="删除" @click="emit('delete', item.id)" />
          </template>
        </DetailRecordRow>
        <span v-else class="font-medium text-foreground truncate">{{ item.name }}</span>
      </template>

      <!-- 移动端沿用分行皮肤：职位 · 手机 · 邮箱 -->
      <template v-if="isMobile" #itemMeta="{ item }">
        <span>{{ item.position || '-' }}</span>
        <span> · {{ item.mobile || '-' }}</span>
        <span v-if="item.email"> · {{ item.email }}</span>
      </template>

      <template v-if="isMobile" #itemBadges="{ item }">
        <Badge v-if="item.is_primary" variant="secondary" class="text-xs px-2 py-0.5">
          <Star class="w-3 h-3 mr-1" aria-hidden="true" />
          主要联系人
        </Badge>
        <Badge v-if="item.is_decision_maker" variant="secondary" class="text-xs px-2 py-0.5">
          决策者
        </Badge>
      </template>
    </DetailRowList>
  </DetailGroup>
</template>

<script setup lang="ts">
/**
 * ContactsPanel.vue - 联系人面板组件
 *
 * 纸面抽屉骨架：DetailGroup（标题 · 计数 + 新建入口）+ DetailRowList + PersonRow。
 * 桌面端电话 / 邮箱用 CopyableText 点击复制；移动端（< 768px）沿用分行皮肤与「···」行菜单。
 * 技术栈：shadcn-vue + base.css 设计令牌
 * 无障碍：所有图标按钮均有 aria-label
 */
import { Pencil, Trash2, Star } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { DetailGroup, DetailRowList, PersonRow } from '@/components/ui/detail-sheet'
import CopyableText from '@/components/crmwolf/CopyableText.vue'
import MobileMonogram from '@/components/crmwolf/MobileMonogram.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { ActionConfig } from '@/components/crmwolf/tableRowActionTypes'
import type { ContactResponse } from '@/api/customer'

interface Props {
  customerId: string
  contacts: ContactResponse[]
  showAdd?: boolean
  canEdit?: boolean
  canDelete?: boolean
  canSetPrimary?: boolean
}

const props = withDefaults(defineProps<Props>(), {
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
}>()

const isMobile = useMobileViewport()

const handleAdd = (): void => {
  emit('add')
}

const handleEdit = (contact: ContactResponse): void => {
  emit('edit', contact)
}

const handleDelete = (contactId: number): void => {
  emit('delete', contactId)
}

const handleSetPrimary = (contactId: number): void => {
  emit('set-primary', contactId)
}

const contactAvatarText = (contact: ContactResponse): string => contact.name

/** 桌面行次行：职位 · 主要联系人 */
const contactMeta = (contact: ContactResponse): string | undefined =>
  [contact.position, contact.is_primary ? '主要联系人' : null].filter(Boolean).join(' · ') || undefined

const contactRowActions = (contact: ContactResponse): ActionConfig[] => [
  { id: 'edit', label: '编辑', icon: Pencil, visible: props.canEdit, handler: () => handleEdit(contact) },
  {
    label: '设为主要联系人',
    icon: Star,
    visible: props.canSetPrimary && !contact.is_primary,
    handler: () => handleSetPrimary(contact.id)
  },
  {
    id: 'delete',
    label: '删除',
    icon: Trash2,
    destructive: true,
    separator: true,
    visible: props.canDelete,
    handler: () => handleDelete(contact.id)
  }
]
</script>

<template>
  <DetailGroup
    title="联系人"
    :count="contacts.length"
    mobile-card
    :action-label="showAdd ? '新建联系人' : undefined"
    @action="handleAdd"
  >
    <template v-if="$slots['headerExtra']" #headerExtra>
      <slot name="headerExtra" />
    </template>

    <DetailRowList
      :items="contacts"
      empty-text="还没有联系人"
      plain-rows
      :row-actions="contactRowActions"
    >
      <!-- 移动端行首单字头像 -->
      <template v-if="isMobile" #itemAvatar="{ item }">
        <MobileMonogram :name="contactAvatarText(item)" />
      </template>

      <template #itemMain="{ item }">
        <PersonRow
          v-if="!isMobile"
          :name="item.name"
          :initial="item.name.charAt(0)"
          :meta="contactMeta(item)"
        >
          <template #badge>
            <Badge v-if="item.is_decision_maker" variant="secondary" class="text-xs">决策者</Badge>
          </template>
          <template v-if="item.mobile || item.email" #trailing>
            <span class="flex flex-col items-end">
              <CopyableText v-if="item.mobile" :value="item.mobile" label="联系电话" :mono="false" />
              <CopyableText v-if="item.email" :value="item.email" label="邮箱" :mono="false" />
            </span>
          </template>
          <template #actions>
            <Button
              v-if="canEdit"
              variant="ghost"
              size="icon"
              class="h-7 w-7"
              :aria-label="`编辑联系人 ${item.name}`"
              @click="handleEdit(item)"
            >
              <Pencil class="w-4 h-4" aria-hidden="true" />
            </Button>
            <Button
              v-if="canSetPrimary && !item.is_primary"
              variant="ghost"
              size="icon"
              class="h-7 w-7"
              :aria-label="`将 ${item.name} 设为主要联系人`"
              @click="handleSetPrimary(item.id)"
            >
              <Star class="w-4 h-4" aria-hidden="true" />
            </Button>
            <Button
              v-if="canDelete"
              variant="ghost"
              size="icon"
              class="h-7 w-7"
              :aria-label="`删除联系人 ${item.name}`"
              @click="handleDelete(item.id)"
            >
              <Trash2 class="w-4 h-4" aria-hidden="true" />
            </Button>
          </template>
        </PersonRow>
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

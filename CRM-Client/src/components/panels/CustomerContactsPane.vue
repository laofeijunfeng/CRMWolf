<script setup lang="ts">
/**
 * CustomerContactsPane - 客户联系人的纸面清单（v2 右栏，图 73）
 *
 * 列名 姓名 / 联系方式 / 角色 / 操作（列名行 36px，12/600），行 56px、发丝线分隔；
 * 姓名格 = 28px 首字圆 + 姓名（14/500）+ 职位（12/16）；联系方式两行品牌色虚线（不带图标）；
 * 角色格 = 「主要联系人」「决策者」胶囊；行尾编辑 / 设为主要 / 删除悬停或聚焦才出现。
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
      <span class="contacts-pane__who">
        <span class="contacts-pane__ava" aria-hidden="true">{{ initialOf(item) }}</span>
        <span class="contacts-pane__nm">
          <span class="contacts-pane__n1">{{ item.name }}</span>
          <span v-if="item.position?.trim()" class="contacts-pane__n2">{{ item.position }}</span>
        </span>
      </span>
      <span class="contacts-pane__ct">
        <CopyableText v-if="item.mobile" :value="item.mobile" label="联系电话" :mono="false" />
        <CopyableText v-if="item.email" :value="item.email" label="邮箱" :mono="false" />
        <span v-if="!item.mobile && !item.email" class="contacts-pane__none">-</span>
      </span>
      <span class="contacts-pane__role">
        <span v-if="item.is_primary" class="contacts-pane__chip">主要联系人</span>
        <span v-if="item.is_decision_maker" class="contacts-pane__chip">决策者</span>
      </span>
      <span class="contacts-pane__acts">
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

// 行：56px、左右各出血 8px 的悬停底、发丝线；悬停底对所有行生效（设计稿 .ptab__row）
.contacts-pane :deep(.plist__row) {
  margin: 0 -8px;
  padding: 0 8px;
  min-height: 56px;
  column-gap: 16px;
  border-bottom: 1px solid var(--hairline);
  border-radius: var(--radius-md);

  &:hover {
    background: var(--wash-hover);
  }
}

// 列名行不加左右内边距，和行内文字同一列起点（设计稿 .ptab__head）
.contacts-pane :deep(.plist__head) {
  padding: 0;
  letter-spacing: 0.01em;
}

.contacts-pane__who {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.contacts-pane__ava {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--wash-hover);
  color: hsl(var(--brand));
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  font-weight: 600;
}

.contacts-pane__nm {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.contacts-pane__n1,
.contacts-pane__n2 {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.contacts-pane__n1 {
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 500;
  color: hsl(var(--foreground));
}

.contacts-pane__n2,
.contacts-pane__none {
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
}

.contacts-pane__ct {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  font-variant-numeric: tabular-nums;
}

.contacts-pane__role {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  min-width: 0;
}

.contacts-pane__chip {
  display: inline-flex;
  align-items: center;
  min-height: 24px;
  padding: 0 8px;
  border-radius: var(--radius-sm);
  background: var(--wash-hover);
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  font-weight: 500;
  white-space: nowrap;
}

.contacts-pane__acts {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: 2px;
  opacity: 0;
  transition: opacity var(--duration-base) var(--ease-standard);
}

// 行内操作：行悬停或内部任一元素聚焦才出现；无悬停设备常显
.contacts-pane :deep(.plist__row):hover .contacts-pane__acts,
.contacts-pane :deep(.plist__row):focus-within .contacts-pane__acts {
  opacity: 1;
}

@media (hover: none) {
  .contacts-pane__acts {
    opacity: 1;
  }
}
</style>

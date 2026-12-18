<script setup lang="ts">
import { computed, ref } from 'vue'
import { getActivePinia } from 'pinia'
import { BookOpen, Copy, History, ListChecks, MoreHorizontal, Pencil, Plus, SlidersHorizontal, Trash2 } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { assistantConversationsApi } from '@/api/assistantConversations'
import { assistantApiErrorDetail, assistantApiErrorStatus } from '@/components/sales-assistant/assistantApiError'
import { usePermissionStore } from '@/stores/permissions'
import { copyToClipboard } from '@/utils/clipboard'
import { confirmDialog } from '@/utils/confirmDialog'
import { renameDialog } from '@/utils/renameDialog'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger
} from '@/components/ui/dropdown-menu'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import AssistantHistoryPopover from './AssistantHistoryPopover.vue'
import AssistantPreferencesDialog from './AssistantPreferencesDialog.vue'
import type { AssistantPendingScope } from './AssistantPendingSummary.vue'

const props = defineProps<{
  conversationId: string
  title: string | null
  /** 会话版本号：重命名用它做乐观并发校验。 */
  version: number
  pendingTotal: number
}>()

const emit = defineEmits<{
  renamed: [title: string]
  deleted: []
  'new-conversation': []
  select: [publicId: string]
  'open-pending': [kind: AssistantPendingScope]
  'preferences-changed': []
}>()

const UNTITLED_LABEL = '新会话'
const TITLE_MAX_LENGTH = 80
const PENDING_BADGE_CAP = 99
const CONVERSATION_ID_LABEL = '对话编号'
const DELETE_MESSAGE = '删除后不可恢复，里面还没处理的草稿会一并作废；已经写进 CRM 的记录不受影响。'
const DELETE_TITLE = '删除这段对话？'
const DELETE_CONFLICT_MESSAGE = '这段对话还有正在处理或待核对的内容，处理后再删除'
const RENAME_FAILED_MESSAGE = '重命名失败，请稍后重试'
const DELETE_FAILED_MESSAGE = '删除会话失败，请稍后重试'

/**
 * 窄屏下顶栏动作只留图标并把热区抬到 44px；桌面恢复 sm 控件尺寸并显示文字。
 * 文案用 sr-only 保留，图标按钮的可读名称始终存在。
 */
const ACTION_CLASS = 'h-touch-target min-w-touch-target px-space-2 sm:h-control-sm sm:min-w-0 sm:px-control-sm'
const ICON_ACTION_CLASS = 'h-touch-target min-w-touch-target sm:h-control-sm sm:w-control-sm sm:min-w-0'

// 与聊天组件一致：没有 Pinia 的宿主里仍然可挂载，权限一律按未授予处理。
const permissionStore = getActivePinia() !== undefined ? usePermissionStore() : null
const historyOpen = ref(false)
const preferencesOpen = ref(false)
const renaming = ref(false)
const deleting = ref(false)

const canManageConventions = computed(() => permissionStore?.hasPermission('assistant:convention:manage:team') ?? false)
const displayTitle = computed(() => {
  const title = props.title?.trim() ?? ''
  return title !== '' ? title : UNTITLED_LABEL
})
const pendingBadge = computed(() => (props.pendingTotal > PENDING_BADGE_CAP ? `${PENDING_BADGE_CAP}+` : String(props.pendingTotal)))

const renameCurrent = async (): Promise<void> => {
  if (renaming.value) return
  const currentTitle = props.title?.trim() ?? ''
  const nextTitle = await renameDialog({
    title: '重命名会话',
    initialName: currentTitle,
    maxLength: TITLE_MAX_LENGTH,
    fieldLabel: '会话名称'
  })
  if (nextTitle === null || nextTitle === currentTitle) return
  renaming.value = true
  try {
    await assistantConversationsApi.renameConversation(props.conversationId, {
      title: nextTitle,
      expected_version: props.version
    })
    emit('renamed', nextTitle)
  } catch (error) {
    toast.error(assistantApiErrorDetail(error, RENAME_FAILED_MESSAGE))
  } finally {
    renaming.value = false
  }
}

const deleteCurrent = async (): Promise<void> => {
  if (deleting.value) return
  const confirmed = await confirmDialog(DELETE_MESSAGE, DELETE_TITLE, {
    confirmText: '删除',
    cancelText: '取消',
    variant: 'destructive'
  })
  if (!confirmed) return
  deleting.value = true
  try {
    await assistantConversationsApi.deleteConversation(props.conversationId)
    emit('deleted')
  } catch (error) {
    const fallback = assistantApiErrorStatus(error) === 409 ? DELETE_CONFLICT_MESSAGE : DELETE_FAILED_MESSAGE
    toast.error(assistantApiErrorDetail(error, fallback))
  } finally {
    deleting.value = false
  }
}
</script>

<template>
  <div class="flex min-w-0 items-center justify-between gap-space-2" data-assistant-top-bar>
    <Tooltip>
      <TooltipTrigger as-child>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          class="h-touch-target min-w-0 justify-start px-space-2 sm:h-control-sm sm:px-control-sm"
          data-assistant-title
          @click="renameCurrent"
        >
          <span class="min-w-0 truncate text-body-strong text-foreground">{{ displayTitle }}</span>
        </Button>
      </TooltipTrigger>
      <TooltipContent>点击重命名</TooltipContent>
    </Tooltip>

    <div class="flex shrink-0 items-center gap-space-1" role="group" aria-label="会话操作">
      <Button
        type="button"
        variant="ghost"
        size="sm"
        :class="ACTION_CLASS"
        aria-label="新建会话"
        @click="emit('new-conversation')"
      >
        <Plus aria-hidden="true" />
        <span class="max-[767px]:sr-only">新建会话</span>
      </Button>

      <AssistantHistoryPopover
        :open="historyOpen"
        :current-id="conversationId"
        @update:open="historyOpen = $event"
        @select="emit('select', $event)"
      >
        <template #trigger>
          <Button type="button" variant="ghost" size="sm" :class="ACTION_CLASS" aria-label="历史会话">
            <History aria-hidden="true" />
            <span class="max-[767px]:sr-only">历史会话</span>
          </Button>
        </template>
      </AssistantHistoryPopover>

      <Button
        v-if="pendingTotal > 0"
        type="button"
        variant="ghost"
        size="sm"
        :class="ACTION_CLASS"
        :aria-label="`待处理 ${pendingTotal} 条`"
        @click="emit('open-pending', 'all')"
      >
        <ListChecks aria-hidden="true" />
        <span class="max-[767px]:sr-only">待处理</span>
        <span class="tabular-nums">{{ pendingBadge }}</span>
      </Button>

      <DropdownMenu>
        <DropdownMenuTrigger as-child>
          <Button type="button" variant="ghost" size="sm" :class="ICON_ACTION_CLASS" aria-label="会话菜单">
            <MoreHorizontal aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuLabel>这个会话</DropdownMenuLabel>
          <DropdownMenuItem @select="renameCurrent">
            <Pencil aria-hidden="true" />
            重命名
          </DropdownMenuItem>
          <DropdownMenuItem @select="void copyToClipboard(conversationId, CONVERSATION_ID_LABEL)">
            <Copy aria-hidden="true" />
            复制对话编号
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem @select="preferencesOpen = true">
            <SlidersHorizontal aria-hidden="true" />
            我的偏好
          </DropdownMenuItem>
          <DropdownMenuItem @select="preferencesOpen = true">
            <BookOpen aria-hidden="true" />
            团队约定
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem class="text-tone-danger" :disabled="deleting" @select="deleteCurrent">
            <Trash2 aria-hidden="true" />
            删除会话
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>

    <AssistantPreferencesDialog
      v-model:open="preferencesOpen"
      :can-manage-conventions="canManageConventions"
      @changed="emit('preferences-changed')"
    />
  </div>
</template>

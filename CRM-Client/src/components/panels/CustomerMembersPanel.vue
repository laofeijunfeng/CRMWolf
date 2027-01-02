<script setup lang="ts">
/**
 * CustomerMembersPanel.vue - 客户「团队成员」卡片与添加 / 编辑弹窗
 *
 * 桌面：一行一位成员——姓名 + 权限徽标，第二行角色、加入日期、备注；编辑、移除常显在行尾。
 * 移动端（< 768px）沿用分行皮肤与「···」行菜单，标题仍是「客户团队成员」。
 */
import { computed, reactive, ref, watch } from 'vue'
import { Pencil, Plus, Trash2, Loader2, Users } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { DetailGroup, DetailIconButton, DetailRecordRow, DetailRowList, type DetailGroupState } from '@/components/ui/detail-sheet'
import { formatLocalDate } from '@/utils/format'
import { getPersonAvatarMonogram, getPersonAvatarTone } from '@/utils/personAvatar'
import MobileMonogram from '@/components/crmwolf/MobileMonogram.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { ActionConfig } from '@/components/crmwolf/tableRowActionTypes'
import customerApi, {
  type CustomerMemberAccessLevel,
  type CustomerMemberCandidate,
  type CustomerMemberResponse,
  type CustomerMemberRole,
} from '@/api/customer'
import {
  customerMemberAccessOptions,
  customerMemberRoleOptions,
  defaultCustomerMemberAccessLevel,
  defaultCustomerMemberRole,
} from '@/constants/customerMembers'
import { handleApiError } from '@/utils/errorHandler'
import { confirmDialog } from '@/utils/confirmDialog'

interface Props {
  customerId: string
  members: CustomerMemberResponse[]
  state?: DetailGroupState
  canManageMembers?: boolean
  /** 只读查看（如审批下钻）：隐藏添加/编辑/移除成员入口 */
  readonly?: boolean
}

const props = withDefaults(defineProps<Props>(), { state: 'ready' })
const emit = defineEmits<{
  refresh: []
  retry: []
}>()

const roleOptions = customerMemberRoleOptions
const accessOptions = customerMemberAccessOptions

const dialogOpen = ref(false)
const submitting = ref(false)
const loadingCandidates = ref(false)
const editingMember = ref<CustomerMemberResponse | null>(null)
const candidates = ref<CustomerMemberCandidate[]>([])

const isMobile = useMobileViewport()

const form = reactive({
  userId: '',
  memberRole: defaultCustomerMemberRole as CustomerMemberRole,
  accessLevel: defaultCustomerMemberAccessLevel as CustomerMemberAccessLevel,
  remark: '',
})

const canManage = computed(() => !props.readonly && (props.canManageMembers === true || props.members.some(item => item.can_manage)))
const availableCandidates = computed(() => candidates.value.filter(item => !item.already_member || item.id === form.userId))

const getRoleLabel = (value: string): string => roleOptions.find(item => item.value === value)?.label ?? value
const getAccessLabel = (value: string): string => accessOptions.find(item => item.value === value)?.label ?? value

const resetForm = (): void => {
  form.userId = ''
  form.memberRole = defaultCustomerMemberRole
  form.accessLevel = defaultCustomerMemberAccessLevel
  form.remark = ''
  editingMember.value = null
}

const loadCandidates = async (): Promise<void> => {
  loadingCandidates.value = true
  try {
    candidates.value = await customerApi.getCustomerMemberCandidates(props.customerId)
  } catch (error) {
    handleApiError(error, '获取客户团队成员候选人')
  } finally {
    loadingCandidates.value = false
  }
}

const openCreateDialog = async (): Promise<void> => {
  resetForm()
  dialogOpen.value = true
  await loadCandidates()
}

const openEditDialog = async (member: CustomerMemberResponse): Promise<void> => {
  editingMember.value = member
  form.userId = member.user_id
  form.memberRole = member.member_role
  form.accessLevel = member.access_level
  form.remark = member.remark ?? ''
  dialogOpen.value = true
  await loadCandidates()
}

const handleSubmit = async (): Promise<void> => {
  if (submitting.value) return
  if (!editingMember.value && form.userId === '') {
    toast.error('请选择团队成员')
    return
  }

  submitting.value = true
  try {
    const payload = {
      member_role: form.memberRole,
      access_level: form.accessLevel,
      remark: form.remark.trim() === '' ? null : form.remark.trim(),
    }
    if (editingMember.value) {
      await customerApi.updateCustomerMember(props.customerId, editingMember.value.id, payload)
      toast.success('客户团队成员已更新')
    } else {
      await customerApi.addCustomerMember(props.customerId, { ...payload, user_id: form.userId })
      toast.success('客户团队成员已添加')
    }
    dialogOpen.value = false
    emit('refresh')
  } catch (error) {
    handleApiError(error, editingMember.value ? '更新客户团队成员' : '添加客户团队成员')
  } finally {
    submitting.value = false
  }
}

const handleRemove = async (member: CustomerMemberResponse): Promise<void> => {
  const confirmed = await confirmDialog(
    `确定移除 ${member.user_info?.name ?? '该成员'} 吗？移除后该成员将无法通过协作关系访问客户。`,
    '移除成员',
    { variant: 'destructive', confirmText: '移除' }
  )
  if (!confirmed) return

  try {
    await customerApi.removeCustomerMember(props.customerId, member.id)
    toast.success('客户团队成员已移除')
    emit('refresh')
  } catch (error) {
    handleApiError(error, '移除客户团队成员')
  }
}

// defineExpose 会被编译到 setup 顶部，必须引用已声明的函数：放在这里保证不在 TDZ 内。
defineExpose({ openCreate: openCreateDialog, openEdit: openEditDialog, removeMember: handleRemove })

watch(
  () => props.customerId,
  () => {
    if (dialogOpen.value) {
      dialogOpen.value = false
    }
  }
)

const memberAvatarText = (member: CustomerMemberResponse): string | undefined => member.user_info?.name

const memberName = (member: CustomerMemberResponse): string => member.user_info?.name ?? '-'

/** 桌面行次行：角色 · 加入日期 · 备注 */
const memberMeta = (member: CustomerMemberResponse): string =>
  [getRoleLabel(member.member_role), formatLocalDate(new Date(member.created_time)), member.remark].filter(Boolean).join(' · ')

const canManageMember = (member: CustomerMemberResponse): boolean => !props.readonly && member.can_manage

const memberRowActions = (member: CustomerMemberResponse): ActionConfig[] => {
  const manageable = canManageMember(member)
  return [
    { id: 'edit', label: '编辑', icon: Pencil, visible: manageable, handler: (): void => { void openEditDialog(member) } },
    {
      id: 'delete',
      label: '移除',
      icon: Trash2,
      destructive: true,
      separator: true,
      visible: manageable,
      handler: (): void => { void handleRemove(member) }
    }
  ]
}
</script>

<template>
  <div class="customer-members-panel">
    <DetailGroup
      :title="isMobile ? '客户团队成员' : '团队成员'"
      :count="members.length"
      :icon="Users"
      :state="state"
      mobile-card
      empty-text="还没有团队成员"
      :action-label="canManage ? '添加成员' : undefined"
      :action-icon="Plus"
      @action="openCreateDialog"
      @retry="emit('retry')"
    >
      <DetailRowList
        :items="members"
        empty-text="还没有协作成员"
        unit="位成员"
        :row-actions="memberRowActions"
      >
        <!-- 移动端行首单字头像 -->
        <template v-if="isMobile" #itemAvatar="{ item }">
          <MobileMonogram :name="memberAvatarText(item)" />
        </template>

        <template #itemMain="{ item }">
          <DetailRecordRow
            v-if="!isMobile"
            :name="memberName(item)"
            :initial="getPersonAvatarMonogram(memberName(item)) || memberName(item).charAt(0)"
            :tone="getPersonAvatarTone(memberName(item))"
            :sub="memberMeta(item)"
          >
            <template #badges>
              <Badge variant="status" :data-tone="item.access_level === 'EDIT' ? 'brand' : 'neutral'">{{ getAccessLabel(item.access_level) }}</Badge>
            </template>
            <template v-if="canManageMember(item)" #actions>
              <DetailIconButton :icon="Pencil" :label="`编辑成员 ${memberName(item)}`" tip="编辑" @click="openEditDialog(item)" />
              <DetailIconButton :icon="Trash2" :label="`移除成员 ${memberName(item)}`" tip="移除" @click="handleRemove(item)" />
            </template>
          </DetailRecordRow>
          <span v-else class="font-medium text-foreground truncate">{{ memberName(item) }}</span>
        </template>

        <!-- 移动端沿用分行皮肤 -->
        <template v-if="isMobile" #itemMeta="{ item }">
          <span>{{ getRoleLabel(item.member_role) }}</span>
          <span v-if="item.remark"> · {{ item.remark }}</span>
        </template>

        <template v-if="isMobile" #itemBadges="{ item }">
          <Badge variant="secondary" class="text-xs">{{ getAccessLabel(item.access_level) }}</Badge>
        </template>
      </DetailRowList>
    </DetailGroup>

    <Dialog v-model:open="dialogOpen">
      <DialogContent class="customer-member-dialog">
        <DialogHeader>
          <DialogTitle>{{ editingMember ? '编辑团队成员' : '添加团队成员' }}</DialogTitle>
        </DialogHeader>

        <form class="customer-member-dialog__form" @submit.prevent="handleSubmit">
          <div class="customer-member-dialog__field">
            <Label for="customer-member-user">成员</Label>
            <Select v-model="form.userId" :disabled="editingMember !== null || loadingCandidates || submitting">
              <SelectTrigger id="customer-member-user">
                <SelectValue :placeholder="loadingCandidates ? '加载中' : '请选择成员'" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem v-for="candidate in availableCandidates" :key="candidate.id" :value="candidate.id">
                  {{ candidate.name }}
                </SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div class="customer-member-dialog__field">
            <Label for="customer-member-role">角色</Label>
            <Select v-model="form.memberRole" :disabled="submitting">
              <SelectTrigger id="customer-member-role">
                <SelectValue placeholder="请选择角色" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem v-for="option in roleOptions" :key="option.value" :value="option.value">
                  {{ option.label }}
                </SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div class="customer-member-dialog__field">
            <Label for="customer-member-access">权限</Label>
            <Select v-model="form.accessLevel" :disabled="submitting">
              <SelectTrigger id="customer-member-access">
                <SelectValue placeholder="请选择权限" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem v-for="option in accessOptions" :key="option.value" :value="option.value">
                  {{ option.label }}
                </SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div class="customer-member-dialog__field">
            <Label for="customer-member-remark">备注</Label>
            <Input id="customer-member-remark" v-model="form.remark" maxlength="500" :disabled="submitting" />
          </div>
        </form>

        <DialogFooter>
          <Button variant="outline" :disabled="submitting" @click="dialogOpen = false">取消</Button>
          <Button :disabled="submitting" @click="handleSubmit">
            <Loader2 v-if="submitting" class="w-4 h-4 mr-1 animate-spin" />
            保存
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

// 根元素只为承载宿主的 v-show：不生成盒子，分组直接参与宿主列的排布（v-show=false 时整棵隐藏，弹窗也跟着藏）
.customer-members-panel {
  display: contents;
}


.customer-member-dialog__form {
  display: grid;
  gap: 14px;
}

.customer-member-dialog__field {
  display: grid;
  gap: 6px;
}
</style>

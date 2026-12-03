<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Field, useForm } from 'vee-validate'
import { toTypedSchema } from '@vee-validate/zod'
import { z } from 'zod'
import { toast } from 'vue-sonner'
import { Plus } from 'lucide-vue-next'
import { InputField, TextareaField } from '@/components/crmwolf'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from '@/components/ui/dialog'
import { Checkbox } from '@/components/ui/checkbox'
import { Badge } from '@/components/ui/badge'
import { Label } from '@/components/ui/label'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import { handleApiError } from '@/utils/errorHandler'
import { confirmDelete } from '@/utils/confirmDialog'

import roleApi from '@/api/role'
import type { RoleResponse, RoleWithPermissions, PermissionResponse } from '@/api/role'
import permissionApi from '@/api/permissions'
import type { PermissionCatalogGroup } from '@/api/permissions'
import { useTeamStore } from '@/stores/team'
import { usePermissionStore } from '@/stores/permissions'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { getSettingsNavigationItem } from '@/settingsNavigation'

import { usePageTitle } from '@/composables/usePageTitle'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { DataTable } from '@/components/crmwolf'
import type { ActionConfig, TableRowActionSet } from '@/components/crmwolf'
import { defineListFields } from '@/components/crmwolf/listFieldCatalog'
import type { ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import { settingsListColumn } from '@/views/settings/settingsListCatalog'
import { toFeedbackError } from '@/types/feedback'
import type { FeedbackError } from '@/types/feedback'
import SettingsContent from '@/views/settings/SettingsContent.vue'

usePageTitle()

const route = useRoute()
const teamStore = useTeamStore()
const permissionStore = usePermissionStore()
const { isOwner, canAccess, permissionsUnavailable, permissionsPending } = useSettingsAccess()
const rolesSettings = getSettingsNavigationItem('roles')
const hasAccess = computed(() => rolesSettings !== undefined && canAccess(rolesSettings))
const retryingPermissions = computed(() => permissionStore.loadState === 'loading')
const teamId = computed(() => teamStore.currentTeam?.id)


const retryPermissions = async (): Promise<void> => {
  await teamStore.retryPermissionSync()
}


const submittedSearch = ref('')
const roles = ref<RoleResponse[]>([])
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)
const listRequestId = ref(0)

const roleDialogOpen = ref(false)
const roleDialogSubmitting = ref(false)
const isEditMode = ref(false)
const selectedRole = ref<RoleResponse | null>(null)

const permissionsDialogOpen = ref(false)
const permissionsDialogSubmitting = ref(false)
const currentRole = ref<RoleWithPermissions | null>(null)
const permissionGroups = ref<PermissionCatalogGroup[]>([])
const selectedPermissionIds = ref<number[]>([])

const syncDialogOpen = ref(false)
const syncDialogSubmitting = ref(false)
const syncRole = ref<RoleResponse | null>(null)
const syncPending = ref<PermissionResponse[]>([])

const roleSchema = toTypedSchema(
  z.object({
    name: z.string()
      .min(1, '请输入角色名称')
      .max(50, '角色名称不能超过50字符'),
    description: z.string()
      .max(200, '描述不能超过200字符')
      .optional()
      .nullable()
  })
)

const { handleSubmit, resetForm } = useForm({
  validationSchema: roleSchema,
  initialValues: {
    name: '',
    description: ''
  }
})

const canManageRoles = computed(() => isOwner.value || permissionStore.hasPermission('role:manage'))
const canManageRolePermissions = computed(() => isOwner.value || permissionStore.hasAnyPermission(['permission:manage', 'role:manage']))
const canSyncTemplates = computed(() => isOwner.value || permissionStore.hasPermission('permission:manage'))

const displayedRoles = computed(() => {
  const query = submittedSearch.value.trim().toLowerCase()
  if (query.length === 0) return roles.value
  return roles.value.filter((role) => role.name.toLowerCase().includes(query))
})

const fields: ListFieldDefinition[] = defineListFields([
  settingsListColumn({ key: 'name', label: '角色', column: { fixed: 'left' } }),
  settingsListColumn({ key: 'template_key', label: '来源', column: true }),
  settingsListColumn({ key: 'member_count', label: '成员数', column: true }),
  settingsListColumn({ key: 'updated_at', label: '更新时间', column: true }),
])

const loadRoles = async (): Promise<void> => {
  if (!hasAccess.value) return
  const requestId = ++listRequestId.value

  loading.value = true
  loadError.value = null
  try {
    const response = await roleApi.getRoles()
    if (requestId !== listRequestId.value) return
    roles.value = response
  } catch (error) {
    if (requestId !== listRequestId.value) return
    loadError.value = toFeedbackError(error, '角色列表')
  } finally {
    if (requestId === listRequestId.value) {
      loading.value = false
    }
  }
}

const showCreateDialog = (): void => {
  isEditMode.value = false
  selectedRole.value = null
  resetForm({
    values: {
      name: '',
      description: ''
    }
  })
  roleDialogOpen.value = true
}

const handleEdit = (record: RoleResponse): void => {
  isEditMode.value = true
  selectedRole.value = record
  resetForm({
    values: {
      name: record.name,
      description: record.description ?? ''
    }
  })
  roleDialogOpen.value = true
}

const onSubmit = handleSubmit(async (formValues) => {
  roleDialogSubmitting.value = true
  try {
    if (isEditMode.value && selectedRole.value) {
      const updateData = {
        name: formValues.name,
        description: formValues.description ?? null
      }
      await roleApi.updateRole(selectedRole.value.id, updateData)
      toast.success('角色更新成功')
    } else {
      const createData = {
        name: formValues.name,
        description: formValues.description ?? null
      }
      await roleApi.createRole(createData)
      toast.success('角色创建成功')
    }

    roleDialogOpen.value = false
    void loadRoles()
  } catch (error) {
    handleApiError(error, isEditMode.value ? '更新角色' : '创建角色')
  } finally {
    roleDialogSubmitting.value = false
  }
})

const handleDelete = async (record: RoleResponse): Promise<void> => {
  if (!(await confirmDelete(`角色"${record.name}"`))) return

  try {
    await roleApi.deleteRole(record.id)
    toast.success('角色删除成功')
    void loadRoles()
  } catch (error) {
    handleApiError(error, '删除角色')
  }
}

const handleOpenTemplateSync = async (record: RoleResponse): Promise<void> => {
  try {
    const sync = await roleApi.getTemplateSync(record.id)
    syncRole.value = record
    syncPending.value = sync.pending
    syncDialogOpen.value = true
  } catch (error) {
    handleApiError(error, '获取模板更新')
  }
}

const handleConfirmTemplateSync = async (): Promise<void> => {
  if (!syncRole.value) return

  syncDialogSubmitting.value = true
  try {
    await roleApi.syncTemplate(syncRole.value.id)
    toast.success('已同步模板权限')
    syncDialogOpen.value = false
    void loadRoles()
  } catch (error) {
    handleApiError(error, '同步模板权限')
  } finally {
    syncDialogSubmitting.value = false
  }
}

const deleteDisabledReason = (role: RoleResponse): string | undefined => {
  if (role.template_key === 'team_owner') return '团队负责人角色不可删除'
  if (role.member_count > 0) return '请先移除该角色的成员'
  return undefined
}

const handleConfigPermissions = async (record: RoleResponse): Promise<void> => {
  try {
    const roleData = await roleApi.getRole(record.id)
    currentRole.value = roleData

    permissionGroups.value = await permissionApi.getCatalog()

    selectedPermissionIds.value = roleData.permissions?.map((p: PermissionResponse) => p.id) ?? []

    permissionsDialogOpen.value = true
  } catch (error) {
    handleApiError(error, '获取角色权限')
  }
}

const isGroupAllSelected = (key: string): boolean => {
  const group = permissionGroups.value.find(g => g.key === key)
  if (!group) return false
  return group.permissions.every(p => selectedPermissionIds.value.includes(p.id))
}

const isGroupIndeterminate = (key: string): boolean => {
  const group = permissionGroups.value.find(g => g.key === key)
  if (!group) return false
  const selectedCount = group.permissions.filter(p => selectedPermissionIds.value.includes(p.id)).length
  return selectedCount > 0 && selectedCount < group.permissions.length
}

const handleGroupSelect = (key: string, checked: boolean): void => {
  const group = permissionGroups.value.find(g => g.key === key)
  if (!group) return

  if (checked) {
    const newIds = group.permissions.map(p => p.id)
    selectedPermissionIds.value = [...new Set([...selectedPermissionIds.value, ...newIds])]
  } else {
    const groupIds = group.permissions.map(p => p.id)
    selectedPermissionIds.value = selectedPermissionIds.value.filter(id => !groupIds.includes(id))
  }
}

const handlePermissionSelect = (permissionId: number, checked: boolean): void => {
  if (checked) {
    selectedPermissionIds.value = [...selectedPermissionIds.value, permissionId]
  } else {
    selectedPermissionIds.value = selectedPermissionIds.value.filter(id => id !== permissionId)
  }
}

const handleSavePermissions = async (): Promise<void> => {
  if (!currentRole.value) return

  permissionsDialogSubmitting.value = true
  try {
    await roleApi.updateRolePermissions(currentRole.value.id, selectedPermissionIds.value)
    toast.success('权限配置保存成功')
    permissionsDialogOpen.value = false
  } catch (error) {
    handleApiError(error, '保存权限配置')
  } finally {
    permissionsDialogSubmitting.value = false
  }
}

const asRoleHandler = (handler: (row: RoleResponse) => void): ActionConfig['handler'] => {
  return (row) => { handler(row as RoleResponse) }
}

const getRowActions = (row: RoleResponse): TableRowActionSet => {
  const deleteReason = deleteDisabledReason(row)
  return {
    primaryActions: [{
      label: '配置权限',
      desktopPrimary: true,
      visible: canManageRolePermissions.value,
      handler: asRoleHandler((role) => { void handleConfigPermissions(role) }),
    }],
    secondaryActions: [
      { id: 'edit', label: '编辑', visible: canManageRoles.value, handler: asRoleHandler(handleEdit) },
      {
        id: 'delete',
        label: '删除',
        destructive: true,
        risk: 'destructive',
        visible: canManageRoles.value,
        disabled: deleteReason !== undefined,
        disabledReason: deleteReason,
        handler: asRoleHandler((role) => { void handleDelete(role) }),
      },
    ],
  }
}

useTopBarRegistration({
  actionDeps: [canManageRoles],
  actions: () => [{
    id: 'create-role',
    label: '新建角色',
    type: 'primary',
    icon: Plus,
    visible: canManageRoles.value,
    handler: showCreateDialog,
  }],
})

const handleSearchApply = (value: string): void => {
  submittedSearch.value = value.trim()
}

const handleSearchClear = (): void => {
  submittedSearch.value = ''
}

function formatDate(dateStr: string): string {
  if (dateStr.length === 0) return '-'
  const date = new Date(dateStr)
  return date.toLocaleDateString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit'
  })
}

watch([hasAccess, teamId], (): void => {
  if (!hasAccess.value) return
  void loadRoles()
}, { immediate: true })




watch(() => route.query['action'], (action) => {
  if (action === 'create' && canManageRoles.value) showCreateDialog()
}, { immediate: true })
</script>

<template>
  <SettingsContent ariaLabel="角色管理" description="配置角色、权限集合和角色成员。短任务继续用对话框。">
    <ErrorState
      v-if="permissionsUnavailable"
      variant="error"
      title="权限信息暂不可用"
      description="暂时无法确认你的团队设置权限。请重试权限同步，避免在权限不明确时继续操作。"
    >
      <template #action>
        <Button :loading="retryingPermissions" @click="retryPermissions">
          重试权限同步
        </Button>
      </template>
    </ErrorState>
    <ErrorState
      v-else-if="permissionsPending"
      variant="error"
      title="正在同步权限"
      description="正在确认你的访问权限，请稍候。"
    />
    <ErrorState
      v-else-if="!hasAccess"
      variant="forbidden"
      title="暂无访问权限"
      description="你没有访问角色管理的权限，请联系团队所有者或管理员。"
    />
    <DataTable
      v-else
      density="compact"

      :fields="fields"
      :data="displayedRoles"
      :loading="loading"
      :load-error="loadError"
      :page="1"
      :page-size="Math.max(displayedRoles.length, 1)"
      :total="displayedRoles.length"
      height-strategy="page"
      scroll-mode="page"
      compact-pagination
      empty-title="暂无角色数据"
      :empty-reason="submittedSearch.trim() !== '' ? 'filtered' : 'not-created'"
      :get-row-actions="getRowActions"
      search-enabled
      :search="submittedSearch"
      search-placeholder="搜索角色名称"
      :search-loading="loading"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
      @retry="loadRoles"
    >
      <template #cell-name="{ row }">
        <div class="font-medium text-foreground">{{ row.name }}</div>
        <div v-if="row.description" class="mt-1 text-sm text-muted-foreground">
          {{ row.description }}
        </div>
      </template>
      <template #cell-template_key="{ row }">
        <div class="flex flex-wrap items-center gap-2">
          <Badge variant="outline">{{ row.template_key ? '岗位模板' : '自定义' }}</Badge>
          <Button
            v-if="row.template_pending_count > 0 && canSyncTemplates"
            type="button"
            variant="link"
            size="sm"
            class="h-auto p-0"
            @click="handleOpenTemplateSync(row)"
          >
            模板有更新 · 同步
          </Button>
        </div>
      </template>
      <template #cell-member_count="{ row }">
        {{ row.member_count }}
      </template>
      <template #cell-updated_at="{ row }">
        {{ formatDate(row.updated_at) }}
      </template>
    </DataTable>
  </SettingsContent>

  <!-- 新建/编辑角色 Dialog (z-[1000]) -->
  <Dialog v-model:open="roleDialogOpen">
    <DialogContent class="z-[1000]">
      <DialogHeader>
        <DialogTitle>{{ isEditMode ? '编辑角色' : '新建角色' }}</DialogTitle>
        <DialogDescription>
          {{ isEditMode ? '修改角色信息' : '创建仅在本团队生效的角色' }}
        </DialogDescription>
      </DialogHeader>

      <form class="space-y-4" @submit="onSubmit">
        <!-- 角色名称 -->
        <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" name="name">
          <InputField
            id="role-name"
            label="角色名称"
            required
            :model-value="value as string"
            placeholder="如：销售总监"
            :error="errorMessage ?? ''"
            @update:model-value="handleChange"
            @blur="handleBlur"
          />
        </Field>

        <!-- 描述 -->
        <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" name="description">
          <TextareaField
            id="role-description"
            label="描述"
            :model-value="value as string"
            placeholder="请输入角色描述"
            :rows="3"
            :error="errorMessage ?? ''"
            @update:model-value="handleChange"
            @blur="handleBlur"
          />
        </Field>

        <DialogFooter class="pt-4 border-t">
          <Button
            type="button"
            variant="outline"
            @click="roleDialogOpen = false"
          >
            取消
          </Button>
          <Button type="submit" :loading="roleDialogSubmitting">
            确定
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  </Dialog>

  <!-- 配置权限 Dialog (z-[1000]) -->
  <Dialog v-model:open="permissionsDialogOpen">
    <DialogContent size="lg" class="max-h-[90vh] overflow-y-auto z-[1000]">
      <DialogHeader>
        <DialogTitle>配置角色权限</DialogTitle>
        <DialogDescription>
          为角色分配系统操作权限
        </DialogDescription>
      </DialogHeader>

      <div v-if="currentRole" class="space-y-4">
        <!-- 角色信息卡片 -->
        <div class="p-4 rounded-lg bg-muted/50 border">
          <div class="flex items-center gap-3">
            <Avatar shape="square" class="h-12 w-12 rounded-lg bg-primary text-lg font-semibold text-primary-foreground">
              <AvatarFallback>{{ currentRole.name?.charAt(0) || '角' }}</AvatarFallback>
            </Avatar>
            <div class="flex-1">
              <div class="font-semibold text-base">{{ currentRole.name }}</div>
              <div class="flex items-center gap-2 mt-1">
                <Badge variant="outline" class="text-xs">
                  {{ currentRole.template_key ? '岗位模板' : '自定义' }}
                </Badge>
                <span v-if="currentRole.description" class="text-muted-foreground text-sm">
                  {{ currentRole.description }}
                </span>
              </div>
              <div class="text-muted-foreground text-sm mt-1">
                已选择 {{ selectedPermissionIds.length }} 项权限
              </div>
            </div>
          </div>
        </div>

        <!-- 权限列表 -->
        <div class="space-y-3">
          <div
            v-for="group in permissionGroups"
            :key="group.key"
            class="p-4 rounded-lg border bg-card"
          >
            <!-- 分组标题 -->
            <div class="flex items-center justify-between pb-3 border-b mb-3">
              <span class="font-semibold">{{ group.name }}</span>
              <div class="flex items-center gap-2">
                <Checkbox
                  :id="`group-${group.key}`"
                  :checked="isGroupAllSelected(group.key)"
                  :indeterminate="isGroupIndeterminate(group.key)"
                  @update:checked="handleGroupSelect(group.key, $event)"
                />
                <Label
                  :for="`group-${group.key}`"
                  class="text-sm text-muted-foreground cursor-pointer"
                >
                  全选
                </Label>
              </div>
            </div>

            <!-- 权限项 -->
            <div class="flex flex-wrap gap-3">
              <div
                v-for="permission in group.permissions"
                :key="permission.id"
                class="flex items-center gap-2"
              >
                <Checkbox
                  :id="`permission-${permission.id}`"
                  :checked="selectedPermissionIds.includes(permission.id)"
                  @update:checked="handlePermissionSelect(permission.id, $event)"
                />
                <Label
                  :for="`permission-${permission.id}`"
                  class="flex items-center gap-2 cursor-pointer"
                >
                  <Badge v-if="permission.kind === 'scope'" variant="outline" class="text-xs">
                    数据范围
                  </Badge>
                  <span class="text-sm">{{ permission.name }}</span>
                  <code class="text-xs text-muted-foreground">{{ permission.code }}</code>
                </Label>
              </div>
            </div>
          </div>
        </div>
      </div>

      <DialogFooter class="pt-4 border-t">
        <Button
          type="button"
          variant="outline"
          @click="permissionsDialogOpen = false"
        >
          取消
        </Button>
        <Button
          type="button"
          :loading="permissionsDialogSubmitting"
          @click="handleSavePermissions"
        >
          保存
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>

  <!-- 同步模板权限 Dialog (z-[1000]) -->
  <Dialog v-model:open="syncDialogOpen">
    <DialogContent class="z-[1000]">
      <DialogHeader>
        <DialogTitle>同步岗位模板</DialogTitle>
        <DialogDescription>
          岗位模板新增了以下权限。同步后将加入「{{ syncRole?.name }}」，已有权限不变。
        </DialogDescription>
      </DialogHeader>

      <ul v-if="syncPending.length > 0" class="space-y-2">
        <li
          v-for="permission in syncPending"
          :key="permission.id"
          class="flex items-center gap-2 text-sm"
        >
          <span>{{ permission.name }}</span>
          <code class="text-xs text-muted-foreground">{{ permission.code }}</code>
        </li>
      </ul>
      <p v-else class="text-sm text-muted-foreground">
        模板权限已全部同步。
      </p>

      <DialogFooter class="pt-4 border-t">
        <Button
          type="button"
          variant="outline"
          @click="syncDialogOpen = false"
        >
          取消
        </Button>
        <Button
          type="button"
          :loading="syncDialogSubmitting"
          :disabled="syncPending.length === 0"
          @click="handleConfirmTemplateSync"
        >
          同步
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

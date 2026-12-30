<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Field, useForm } from 'vee-validate'
import { toTypedSchema } from '@vee-validate/zod'
import { z } from 'zod'
import { toast } from 'vue-sonner'
import { Plus } from 'lucide-vue-next'
import { InputField, StatusBadge, TextareaField } from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from '@/components/ui/dialog'
import { Badge } from '@/components/ui/badge'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import RolePermissionSheet from '@/components/settings/roles/RolePermissionSheet.vue'
import { handleApiError } from '@/utils/errorHandler'
import { confirmDelete, confirmDialog } from '@/utils/confirmDialog'

import roleApi from '@/api/role'
import type { RoleBaseTemplate, RoleResponse } from '@/api/role'
import { useTeamStore } from '@/stores/team'
import type { HeaderAction } from '@/stores/header'
import { usePermissionStore } from '@/stores/permissions'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { getSettingsNavigationItem } from '@/settingsNavigation'

import { usePageTitle } from '@/composables/usePageTitle'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { DataTable, LoadingSkeleton } from '@/components/crmwolf'
import type { ActionConfig, TableRowActionSet } from '@/components/crmwolf'
import { defineListFields } from '@/components/crmwolf/listFieldCatalog'
import type { ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import { settingsListColumn } from '@/views/settings/settingsListCatalog'
import { useSettingsPagination } from '@/views/settings/useSettingsPagination'
import { toFeedbackError } from '@/types/feedback'
import type { FeedbackError } from '@/types/feedback'
import SettingsContent from '@/views/settings/SettingsContent.vue'

usePageTitle()

const route = useRoute()
const router = useRouter()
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

const BASE_TEMPLATE_OPTIONS: readonly { value: RoleBaseTemplate, label: string, description: string }[] = [
  { value: 'sales_director', label: '销售总监', description: '全部业务数据，含审批与经营看板' },
  { value: 'sales', label: '销售', description: '自己负责的线索、客户、商机与合同' },
  { value: 'presales', label: '售前', description: '售前支持与客户跟进，无财务权限' },
  { value: 'delivery', label: '交付·售后', description: '客户交付、授权与续费跟进' },
  { value: 'finance', label: '财务', description: '合同、回款、开票与收款确认' },
  { value: 'exec_readonly', label: '管理层只读', description: '全局查看与经营看板，不可修改' },
  { value: 'blank', label: '空白角色', description: '不含任何权限，从零逐项勾选' },
]

const isBaseTemplate = (value: string | undefined): value is RoleBaseTemplate =>
  BASE_TEMPLATE_OPTIONS.some(option => option.value === value)

type RoleFormMode = 'create' | 'edit' | 'copy'

const ROLE_FORM_COPY: Readonly<Record<RoleFormMode, { title: string, description: string, submit: string, action: string }>> = {
  create: { title: '新建角色', description: '选择一个基础模板，创建后继续配置权限。', submit: '创建并配置权限', action: '创建角色' },
  edit: { title: '编辑信息', description: '修改角色名称与说明，不影响权限。', submit: '保存', action: '更新角色' },
  copy: { title: '复制为新角色', description: '新角色带上原角色的全部权限，不带成员。', submit: '复制并配置权限', action: '复制角色' },
}

const submittedSearch = ref('')
const roles = ref<RoleResponse[]>([])
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)
const listRequestId = ref(0)

const roleDialogOpen = ref(false)
const roleDialogSubmitting = ref(false)
const formMode = ref<RoleFormMode>('create')
const selectedRole = ref<RoleResponse | null>(null)

const sheetOpen = ref(false)
const sheetRoleId = ref<number | null>(null)

const roleSchema = toTypedSchema(
  z.object({
    name: z.string()
      .trim()
      .min(1, '请输入角色名称')
      .max(50, '角色名称不能超过50字符'),
    description: z.string()
      .max(200, '描述不能超过200字符')
      .optional()
      .nullable(),
    base_template: z.string().optional(),
  }).superRefine((values, ctx) => {
    if (formMode.value === 'create' && !isBaseTemplate(values.base_template)) {
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ['base_template'], message: '请选择基础模板' })
    }
  })
)

const { handleSubmit, resetForm } = useForm({
  validationSchema: roleSchema,
  initialValues: { name: '', description: '', base_template: '' },
})

const canManageRoles = computed(() => isOwner.value || permissionStore.hasPermission('role:manage'))
const canEditPermissions = computed(() => isOwner.value || permissionStore.hasPermission('permission:manage'))

const displayedRoles = computed(() => {
  const query = submittedSearch.value.trim().toLowerCase()
  if (query.length === 0) return roles.value
  return roles.value.filter((role) => role.name.toLowerCase().includes(query))
})

const {
  page,
  pageSize,
  total,
  paginatedItems: paginatedRoles,
  handlePageChange,
  handlePageSizeChange,
} = useSettingsPagination(displayedRoles, { resetOn: submittedSearch })

const fields: ListFieldDefinition[] = defineListFields([
  settingsListColumn({ key: 'name', label: '角色名称', column: { fixed: 'left' } }),
  settingsListColumn({ key: 'template_key', label: '类型', column: true }),
  settingsListColumn({ key: 'member_count', label: '成员数', column: true }),
  settingsListColumn({ key: 'description', label: '说明', column: true }),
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

const openRoleSheet = (roleId: number): void => {
  sheetRoleId.value = roleId
  sheetOpen.value = true
}

const openRoleDialog = (mode: RoleFormMode, record: RoleResponse | null): void => {
  formMode.value = mode
  selectedRole.value = record
  resetForm({
    values: {
      name: mode === 'copy' && record ? `${record.name} 副本` : record?.name ?? '',
      description: record?.description ?? '',
      base_template: '',
    },
  })
  roleDialogOpen.value = true
}

const handleCopyFromSheet = (record: RoleResponse): void => {
  sheetOpen.value = false
  openRoleDialog('copy', record)
}

const onSubmit = handleSubmit(async (formValues) => {
  const mode = formMode.value
  const description = formValues.description ?? null
  roleDialogSubmitting.value = true
  try {
    if (mode === 'edit' && selectedRole.value) {
      await roleApi.updateRole(selectedRole.value.id, { name: formValues.name, description })
      toast.success('角色信息已更新')
    } else if (mode === 'copy' && selectedRole.value) {
      const created = await roleApi.copyRole(selectedRole.value.id, { name: formValues.name, description })
      toast.success('角色已复制')
      openRoleSheet(created.id)
    } else if (mode === 'create' && isBaseTemplate(formValues.base_template)) {
      const created = await roleApi.createRole({ name: formValues.name, description, base_template: formValues.base_template })
      toast.success('角色已创建')
      openRoleSheet(created.id)
    }
    roleDialogOpen.value = false
    void loadRoles()
  } catch (error) {
    handleApiError(error, ROLE_FORM_COPY[mode].action)
  } finally {
    roleDialogSubmitting.value = false
  }
})

const handleDelete = async (record: RoleResponse): Promise<void> => {
  if (record.member_count > 0) {
    const goAdjust = await confirmDialog(
      `该角色仍有 ${record.member_count} 名成员，请先在成员管理中为他们调整角色后再删除。`,
      '暂不能删除角色',
      { confirmText: '去调整成员', cancelText: '取消' },
    )
    if (goAdjust) void router.push('/settings/members')
    return
  }
  if (!(await confirmDelete(`角色"${record.name}"`))) return

  try {
    await roleApi.deleteRole(record.id)
    toast.success('角色已删除')
    void loadRoles()
  } catch (error) {
    handleApiError(error, '删除角色')
  }
}

const asRoleHandler = (handler: (row: RoleResponse) => void): ActionConfig['handler'] => {
  return (row) => { handler(row as RoleResponse) }
}

const getRowActions = (row: RoleResponse): TableRowActionSet => {
  const isOwnerRole = row.template_key === 'team_owner'
  return {
    primaryActions: [],
    secondaryActions: [
      { id: 'edit', label: '编辑信息', visible: canManageRoles.value, handler: asRoleHandler(role => { openRoleDialog('edit', role) }) },
      { id: 'copy', label: '复制为新角色', visible: canManageRoles.value, handler: asRoleHandler(role => { openRoleDialog('copy', role) }) },
      {
        id: 'delete',
        label: '删除',
        destructive: true,
        risk: 'destructive',
        visible: canManageRoles.value,
        disabled: isOwnerRole,
        disabledReason: isOwnerRole ? '团队所有者角色不可删除' : undefined,
        handler: asRoleHandler((role) => { void handleDelete(role) }),
      },
    ],
  }
}

useTopBarRegistration({
  actionDeps: [canManageRoles],
  actions: (): HeaderAction[] => [{
    id: 'create-role',
    label: '新建角色',
    type: 'primary',
    icon: Plus,
    visible: canManageRoles.value,
    handler: (): void => { openRoleDialog('create', null) },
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
  if (action === 'create' && canManageRoles.value) openRoleDialog('create', null)
}, { immediate: true })
</script>

<template>
  <SettingsContent ariaLabel="角色管理">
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
    <LoadingSkeleton v-else-if="permissionsPending" type="table" :rows="6" />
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
      :data="paginatedRoles"
      :loading="loading"
      :load-error="loadError"
      :page="page"
      :page-size="pageSize"
      :total="total"
      height="calc(100vh - 65px)"
      height-strategy="fill"
      scroll-mode="contained"
      compact-pagination
      empty-title="暂无角色数据"
      :empty-reason="submittedSearch.trim() !== '' ? 'filtered' : 'not-created'"
      :get-row-actions="getRowActions"
      row-interactive
      search-enabled
      :search="submittedSearch"
      search-placeholder="搜索角色名称"
      :search-loading="loading"
      @update:page="handlePageChange"
      @update:page-size="handlePageSizeChange"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
      @filter-reset="handleSearchClear"
      @retry="loadRoles"
      @row-click="(row: RoleResponse) => openRoleSheet(row.id)"
    >
      <template v-if="canManageRoles" #tableTools>
        <Button
          type="button"
          class="h-control gap-space-1 px-space-4 text-control-sm font-medium shadow-1"
          @click="openRoleDialog('create', null)"
        >
          <Plus class="size-3.5" aria-hidden="true" />
          新建角色
        </Button>
      </template>
      <template #cell-name="{ row }">
        <span class="block min-w-0 max-w-full truncate font-medium text-foreground">{{ row.name }}</span>
      </template>
      <template #cell-template_key="{ row }">
        <StatusBadge
          v-if="row.template_key && row.template_pending_count > 0"
          type="generic"
          status="warning"
          label="模板有更新"
          size="small"
        />
        <Badge v-else-if="row.template_key" variant="secondary">系统模板</Badge>
        <Badge v-else variant="secondary" class="bg-brand/10 text-brand hover:bg-brand/10">自定义</Badge>
      </template>
      <template #cell-member_count="{ row }">
        <span class="tabular-nums">{{ row.member_count }}</span>
      </template>
      <template #cell-description="{ row }">
        <span class="block min-w-0 max-w-full truncate text-muted-foreground">{{ row.description || '-' }}</span>
      </template>
      <template #cell-updated_at="{ row }">
        <span class="tabular-nums">{{ formatDate(row.updated_at) }}</span>
      </template>
      <template #mobile-card="{ row }">
        <div class="flex items-start justify-between gap-2">
          <span class="font-medium text-foreground truncate">{{ row.name }}</span>
          <StatusBadge
            v-if="row.template_key && row.template_pending_count > 0"
            type="generic"
            status="warning"
            label="模板有更新"
            size="small"
            class="shrink-0"
          />
          <Badge v-else-if="row.template_key" variant="secondary" class="shrink-0">系统模板</Badge>
          <Badge v-else variant="secondary" class="shrink-0 bg-brand/10 text-brand hover:bg-brand/10">自定义</Badge>
        </div>
        <div v-if="row.description" class="mt-1 text-body text-muted-foreground line-clamp-2">
          {{ row.description }}
        </div>
        <div class="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-caption text-muted-foreground">
          <span class="tabular-nums">成员数：{{ row.member_count }}</span>
          <span class="tabular-nums">更新时间：{{ formatDate(row.updated_at) }}</span>
        </div>
      </template>
    </DataTable>
  </SettingsContent>

  <RolePermissionSheet
    v-model:open="sheetOpen"
    :role-id="sheetRoleId"
    :can-edit-permissions="canEditPermissions"
    :can-manage-roles="canManageRoles"
    @copy="handleCopyFromSheet"
    @changed="loadRoles"
  />

  <Dialog v-model:open="roleDialogOpen">
    <DialogContent>
      <DialogHeader>
        <DialogTitle>{{ ROLE_FORM_COPY[formMode].title }}</DialogTitle>
        <DialogDescription>{{ ROLE_FORM_COPY[formMode].description }}</DialogDescription>
      </DialogHeader>

      <form class="space-y-4" @submit="onSubmit">
        <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" name="name">
          <InputField
            id="role-name"
            label="角色名称"
            required
            :model-value="value as string"
            placeholder="如：华东区销售"
            :error="errorMessage ?? ''"
            @update:model-value="handleChange"
            @blur="handleBlur"
          />
        </Field>

        <Field v-if="formMode === 'create'" v-slot="{ value, handleChange, errorMessage }" name="base_template">
          <div class="grid gap-2">
            <span id="role-base-template-label" class="text-caption font-medium text-foreground">
              基础模板 <span class="text-tone-danger" aria-hidden="true">*</span>
            </span>
            <div
              id="role-base-template"
              role="radiogroup"
              aria-labelledby="role-base-template-label"
              class="grid gap-2 sm:grid-cols-2"
            >
              <button
                v-for="option in BASE_TEMPLATE_OPTIONS"
                :key="option.value"
                type="button"
                role="radio"
                :aria-checked="value === option.value"
                :data-template-value="option.value"
                class="flex flex-col items-start gap-1 rounded-lg border px-3 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                :class="value === option.value
                  ? 'border-brand bg-brand/10 text-brand'
                  : 'border-border bg-card text-foreground hover:bg-wash-hover'"
                @click="handleChange(option.value)"
              >
                <span class="text-body font-medium">{{ option.label }}</span>
                <span class="text-caption text-muted-foreground">{{ option.description }}</span>
              </button>
            </div>
            <p v-if="errorMessage" class="text-caption text-tone-danger" role="alert">{{ errorMessage }}</p>
            <p v-else class="text-caption text-muted-foreground">新角色从所选模板带入权限，创建后可继续调整。</p>
          </div>
        </Field>

        <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" name="description">
          <TextareaField
            id="role-description"
            label="说明"
            :model-value="value as string"
            placeholder="这个角色负责什么（选填）"
            :rows="3"
            :error="errorMessage ?? ''"
            @update:model-value="handleChange"
            @blur="handleBlur"
          />
        </Field>

        <DialogFooter class="pt-4 border-t">
          <Button type="button" variant="outline" @click="roleDialogOpen = false">
            取消
          </Button>
          <Button type="submit" :loading="roleDialogSubmitting">
            {{ ROLE_FORM_COPY[formMode].submit }}
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  </Dialog>
</template>

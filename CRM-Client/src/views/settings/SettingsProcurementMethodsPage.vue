<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Field, useForm } from 'vee-validate'
import { toTypedSchema } from '@vee-validate/zod'
import { z } from 'zod'
import { toast } from 'vue-sonner'
import { Plus } from 'lucide-vue-next'
import { InputField, TextareaField } from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import ErrorState from '@/components/crmwolf/ErrorState.vue'

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import procurementApi, {
  type ProcurementMethod,
  type ProcurementMethodCreate,
  type ProcurementMethodUpdate,
} from '@/api/procurement'
import { handleApiError } from '@/utils/errorHandler'
import { confirmDelete, confirmDialog } from '@/utils/confirmDialog'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { getSettingsNavigationItem } from '@/settingsNavigation'

import { usePageTitle } from '@/composables/usePageTitle'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { DataTable, LoadingSkeleton, StatusBadge } from '@/components/crmwolf'
import type { ActionConfig, TableRowActionSet } from '@/components/crmwolf'
import { defineListFields } from '@/components/crmwolf/listFieldCatalog'
import type { ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import { settingsListColumn } from '@/views/settings/settingsListCatalog'
import { useSettingsPagination } from '@/views/settings/useSettingsPagination'
import { toFeedbackError } from '@/types/feedback'
import type { FeedbackError } from '@/types/feedback'
import SettingsContent from '@/views/settings/SettingsContent.vue'

type ProcurementMethodRow = ProcurementMethod & {
  stage_templates?: readonly unknown[]
}

usePageTitle()

const route = useRoute()
const router = useRouter()
const teamStore = useTeamStore()
const permissionStore = usePermissionStore()
const { canAccess, permissionsUnavailable, permissionsPending } = useSettingsAccess()
const procurementSettings = getSettingsNavigationItem('procurement')
const hasAccess = computed(() => procurementSettings !== undefined && canAccess(procurementSettings))
const retryingPermissions = computed(() => permissionStore.loadState === 'loading')
const teamId = computed(() => teamStore.currentTeam?.id)


const retryPermissions = async (): Promise<void> => {
  await teamStore.retryPermissionSync()
}


const submittedSearch = ref('')
const methods = ref<ProcurementMethodRow[]>([])
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)
const listRequestId = ref(0)

const dialogOpen = ref(false)
const dialogSubmitting = ref(false)
const isEditMode = ref(false)
const selectedMethod = ref<ProcurementMethodRow | null>(null)

const canManage = computed(() => permissionStore.hasPermission('procurement_method:manage'))

const procurementSchema = toTypedSchema(
  z.object({
    code: z.string()
      .min(1, '请输入编码')
      .max(50, '编码不能超过50字符')
      .regex(/^[A-Z_]+$/, '编码只能包含大写字母和下划线'),
    name: z.string()
      .min(1, '请输入名称')
      .max(50, '名称不能超过50字符'),
    sort_order: z.number()
      .min(0, '排序序号不能小于0')
      .default(0),
    description: z.string()
      .max(200, '描述不能超过200字符')
      .optional()
      .nullable(),
  }),
)

const { handleSubmit, resetForm } = useForm({
  validationSchema: procurementSchema,
  initialValues: {
    code: '',
    name: '',
    sort_order: 0,
    description: '',
  },
})

const displayedMethods = computed(() => {
  const query = submittedSearch.value.trim().toLowerCase()
  const sorted = methods.value.slice().sort((left, right) => left.sort_order - right.sort_order)
  if (query.length === 0) return sorted
  return sorted.filter((method) =>
    method.name.toLowerCase().includes(query) || method.code.toLowerCase().includes(query),
  )
})

const {
  page,
  pageSize,
  total,
  paginatedItems: paginatedMethods,
  handlePageChange,
  handlePageSizeChange,
} = useSettingsPagination(displayedMethods, { resetOn: submittedSearch })

const fields: ListFieldDefinition[] = defineListFields([
  settingsListColumn({ key: 'name', label: '采购方式', column: { fixed: 'left' } }),
  settingsListColumn({ key: 'stage_count', label: '阶段', column: true }),
  settingsListColumn({ key: 'is_active', label: '状态', column: true }),
])

const queryParam = (value: unknown): string => {
  if (typeof value === 'string') return value
  if (Array.isArray(value) && typeof value[0] === 'string') return value[0]
  return ''
}

const loadMethods = async (): Promise<void> => {
  if (!hasAccess.value) return
  const requestId = ++listRequestId.value
  loading.value = true
  loadError.value = null
  try {
    const data = await procurementApi.getProcurementMethods()
    if (requestId !== listRequestId.value) return
    const listed = Array.isArray(data) ? data : []
    const details = await Promise.all(listed.map(async (method) => {
      try {
        const detail = await procurementApi.getProcurementMethod(method.id)
        if (detail === undefined || detail === null) {
          return { ...method, stage_templates: [] }
        }
        return {
          ...detail,
          stage_templates: Array.isArray(detail.stage_templates) ? detail.stage_templates : [],
        }
      } catch {
        return { ...method, stage_templates: [] }
      }
    }))

    if (requestId !== listRequestId.value) return
    methods.value = details
  } catch (error) {
    if (requestId !== listRequestId.value) return
    loadError.value = toFeedbackError(error, '采购方式')
  } finally {
    if (requestId === listRequestId.value) {
      loading.value = false
    }
  }
}

const showCreateDialog = (): void => {
  isEditMode.value = false
  selectedMethod.value = null
  resetForm({
    values: {
      code: '',
      name: '',
      sort_order: 0,
      description: '',
    },
  })
  dialogOpen.value = true
}

const handleEdit = (record: ProcurementMethodRow): void => {
  isEditMode.value = true
  selectedMethod.value = record
  resetForm({
    values: {
      code: record.code,
      name: record.name,
      sort_order: record.sort_order,
      description: record.description ?? '',
    },
  })
  dialogOpen.value = true
}

const onSubmit = handleSubmit(async (formValues) => {
  dialogSubmitting.value = true
  try {
    if (isEditMode.value && selectedMethod.value) {
      const updateData: ProcurementMethodUpdate = {
        name: formValues.name,
        sort_order: formValues.sort_order,
      }
      if (formValues.description !== undefined && formValues.description !== null && formValues.description.length > 0) {
        updateData.description = formValues.description
      }
      await procurementApi.updateProcurementMethod(selectedMethod.value.id, updateData)
      toast.success('采购方式更新成功')
    } else {
      const createData: ProcurementMethodCreate = {
        code: formValues.code,
        name: formValues.name,
        sort_order: formValues.sort_order,
      }
      if (formValues.description !== undefined && formValues.description !== null && formValues.description.length > 0) {
        createData.description = formValues.description
      }
      await procurementApi.createProcurementMethod(createData)
      toast.success('采购方式创建成功')
    }

    dialogOpen.value = false
    void loadMethods()
  } catch (error) {
    handleApiError(error, isEditMode.value ? '更新采购方式' : '创建采购方式')
  } finally {
    dialogSubmitting.value = false
  }
})

const handleDelete = async (record: ProcurementMethodRow): Promise<void> => {
  const confirmed = await confirmDelete(`采购方式"${record.name}"`)
  if (!confirmed) return

  try {
    await procurementApi.deleteProcurementMethod(record.id)
    toast.success('采购方式删除成功')
    void loadMethods()
  } catch (error) {
    handleApiError(error, '删除采购方式')
  }
}

const handleToggleActive = async (record: ProcurementMethodRow): Promise<void> => {
  const nextActive = record.is_active ? 0 : 1
  const action = nextActive === 1 ? '启用' : '停用'
  const confirmed = await confirmDialog(
    `确定要${action}采购方式"${record.name}"吗？`,
    `确认${action}`,
  )
  if (!confirmed) return

  try {
    await procurementApi.updateProcurementMethod(record.id, { is_active: nextActive })
    toast.success(`采购方式已${action}`)
    void loadMethods()
  } catch (error) {
    handleApiError(error, `${action}采购方式`)
  }
}

const openStageTemplates = (record: ProcurementMethodRow): void => {
  void router.push('/settings/procurement-methods/' + record.id + '/stages')
}

const isProcurementMethodRow = (row: unknown): row is ProcurementMethodRow => {
  if (typeof row !== 'object' || row === null) return false
  const record = row as Record<string, unknown>
  return typeof record['id'] === 'number' &&
    typeof record['code'] === 'string' &&
    typeof record['name'] === 'string' &&
    typeof record['is_active'] === 'number'
}

const asMethodHandler = (handler: (row: ProcurementMethodRow) => void): ActionConfig['handler'] => {
  return (row) => {
    if (!isProcurementMethodRow(row)) return
    handler(row)
  }
}

const getRowActions = (row: ProcurementMethodRow): TableRowActionSet => {
  return {
    primaryActions: [{
      label: '阶段模板',
      desktopPrimary: true,
      visible: true,
      handler: asMethodHandler(openStageTemplates),
    }],
    secondaryActions: [
      { id: 'edit', label: '编辑', visible: canManage.value, handler: asMethodHandler(handleEdit) },
      {
        label: row.is_active ? '停用' : '启用',
        visible: canManage.value,
        handler: asMethodHandler((method) => { void handleToggleActive(method) }),
      },
      {
        id: 'delete',
        label: '删除',
        visible: canManage.value,
        destructive: true,
        risk: 'destructive',
        handler: asMethodHandler((method) => { void handleDelete(method) }),
      },
    ],
  }
}

useTopBarRegistration({
  actionDeps: [canManage],
  actions: () => [{
    id: 'create-method',
    label: '新建采购方式',
    type: 'primary',
    icon: Plus,
    visible: canManage.value,
    handler: showCreateDialog,
  }],
})

const handleSearchApply = (value: string): void => {
  submittedSearch.value = value.trim()
}

const handleSearchClear = (): void => {
  submittedSearch.value = ''
}

watch(() => [route.query['action'], canManage.value] as const, ([action]) => {
  if (queryParam(action) === 'create' && canManage.value) {
    showCreateDialog()
  }
}, { immediate: true })

watch(() => [route.query['action'], route.query['id'], methods.value.length, canManage.value] as const, ([action, id]) => {
  const actionValue = queryParam(action)
  const idValue = queryParam(id)
  if (actionValue === 'edit' && idValue !== '' && canManage.value) {
    const method = methods.value.find(item => String(item.id) === idValue)
    if (method !== undefined) handleEdit(method)
  }
}, { immediate: true })

watch([hasAccess, teamId], (): void => {
  if (!hasAccess.value) return
  void loadMethods()
}, { immediate: true })



</script>

<template>
  <SettingsContent ariaLabel="采购方式管理">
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
      description="你没有访问采购方式的权限，请联系团队所有者或管理员。"
    />
    <DataTable
      v-else
      density="compact"
      :fields="fields"
      :data="paginatedMethods"
      :loading="loading"
      :load-error="loadError"
      :page="page"
      :page-size="pageSize"
      :total="total"
      height="calc(100vh - 65px)"
      height-strategy="fill"
      scroll-mode="contained"
      compact-pagination
      empty-title="暂无采购方式"
      :empty-reason="submittedSearch.trim() !== '' ? 'filtered' : 'not-created'"
      :get-row-actions="getRowActions"
      search-enabled
      :search="submittedSearch"
      search-placeholder="搜索方式名称、编码"
      :search-loading="loading"
      @update:page="handlePageChange"
      @update:page-size="handlePageSizeChange"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
      @filter-reset="handleSearchClear"
      @retry="loadMethods"
    >
      <template v-if="canManage" #tableTools>
        <Button
          type="button"
          class="h-control gap-space-1 px-space-4 text-control-sm font-medium shadow-1"
          @click="showCreateDialog"
        >
          <Plus class="size-3.5" aria-hidden="true" />
          新建采购方式
        </Button>
      </template>
      <template #cell-name="{ row }">
        <div class="min-w-0 max-w-full truncate font-medium text-foreground">{{ row.name }}</div>
        <div class="mt-1 min-w-0 max-w-full truncate text-xs text-muted-foreground">{{ row.code }}</div>
      </template>
      <template #cell-stage_count="{ row }">
        <span class="tabular-nums">{{ Array.isArray(row.stage_templates) ? row.stage_templates.length : 0 }}</span>
      </template>
      <template #cell-is_active="{ row }">
        <StatusBadge
          type="generic"
          :status="row.is_active ? 'active' : 'inactive'"
          :label="row.is_active ? '启用' : '停用'"
        />
      </template>
    </DataTable>
  </SettingsContent>

  <Dialog v-model:open="dialogOpen">
    <DialogContent class="z-[1000]">
      <DialogHeader>
        <DialogTitle>{{ isEditMode ? '编辑采购方式' : '新增采购方式' }}</DialogTitle>
        <DialogDescription class="sm:sr-only">
          {{ isEditMode ? '修改采购方式信息' : '创建新的采购方式' }}
        </DialogDescription>
      </DialogHeader>

      <form class="space-y-4" @submit="onSubmit">
        <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" name="code">
          <InputField
            id="procurement-method-code"
            label="编码"
            required
            :model-value="value as string"
            placeholder="如：PUBLIC_BIDDING"
            :disabled="isEditMode"
            control-class="uppercase"
            :error="errorMessage ?? ''"
            @update:model-value="handleChange"
            @blur="handleBlur"
          />
        </Field>

        <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" name="name">
          <InputField
            id="procurement-method-name"
            label="名称"
            required
            :model-value="value as string"
            placeholder="请输入采购方式名称"
            :error="errorMessage ?? ''"
            @update:model-value="handleChange"
            @blur="handleBlur"
          />
        </Field>

        <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" name="sort_order">
          <InputField
            id="procurement-method-sort-order"
            label="排序序号"
            required
            :model-value="value as string"
            type="number"
            placeholder="请输入排序序号"
            :error="errorMessage ?? ''"
            @update:model-value="handleChange"
            @blur="handleBlur"
          />
        </Field>

        <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" name="description">
          <TextareaField
            id="procurement-method-description"
            label="描述"
            :model-value="value as string"
            placeholder="请输入描述"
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
            @click="dialogOpen = false"
          >
            取消
          </Button>
          <Button type="submit" :loading="dialogSubmitting">
            确定
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  </Dialog>
</template>

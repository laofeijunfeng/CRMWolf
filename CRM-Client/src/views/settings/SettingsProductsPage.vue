<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { toTypedSchema } from '@vee-validate/zod'

import { Field, Form } from 'vee-validate'
import type { GenericObject } from 'vee-validate'
import { z } from 'zod'
import { toast } from 'vue-sonner'
import { Plus } from 'lucide-vue-next'
import { InputField, StatusBadge, TextareaField } from '@/components/crmwolf'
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
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { getSettingsNavigationItem } from '@/settingsNavigation'

import productApi from '@/api/product'
import type {
  ProductCreate,
  ProductModuleCreate,
  ProductModuleResponse,
  ProductResponse,
  ProductUpdate,
} from '@/schemas/product'
import { handleApiError } from '@/utils/errorHandler'
import { confirmDialog, confirmDelete } from '@/utils/confirmDialog'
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
const teamStore = useTeamStore()
const permissionStore = usePermissionStore()
const { canAccess, permissionsUnavailable, permissionsPending } = useSettingsAccess()
const productsSettings = getSettingsNavigationItem('products')
const hasAccess = computed(() => productsSettings !== undefined && canAccess(productsSettings))
const retryingPermissions = computed(() => permissionStore.loadState === 'loading')
const teamId = computed(() => teamStore.currentTeam?.id)


const retryPermissions = async (): Promise<void> => {
  await teamStore.retryPermissionSync()
}


const submittedSearch = ref('')
const products = ref<ProductResponse[]>([])
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)
const listRequestId = ref(0)

const dialogOpen = ref(false)
const moduleDialogOpen = ref(false)
const dialogSubmitting = ref(false)
const moduleDialogSubmitting = ref(false)
const isEditMode = ref(false)
const isModuleEditMode = ref(false)
const selectedProduct = ref<ProductResponse | null>(null)
const selectedModule = ref<ProductModuleResponse | null>(null)

const canCreate = computed<boolean>(() => permissionStore.hasPermission('product:create'))
const canEdit = computed<boolean>(() => permissionStore.hasPermission('product:edit'))
const canDelete = computed<boolean>(() => permissionStore.hasPermission('product:delete'))

const productFormZodSchema = z.object({
  name: z.string().trim().min(1, '请输入产品名称').max(100),
  description: z.string().max(2000).optional(),
})

type ProductFormValues = z.infer<typeof productFormZodSchema>

const moduleFormZodSchema = z.object({
  name: z.string().trim().min(1, '请输入模块名称').max(100),
  description: z.string().max(2000).optional(),
})

type ModuleFormValues = z.infer<typeof moduleFormZodSchema>

const productFormSchema = toTypedSchema(productFormZodSchema)
const moduleFormSchema = toTypedSchema(moduleFormZodSchema)
const productFormValues = ref<ProductFormValues>({ name: '', description: '' })
const moduleFormValues = ref<ModuleFormValues>({ name: '', description: '' })

const displayedProducts = computed(() => {
  const query = submittedSearch.value.trim().toLowerCase()
  if (query.length === 0) return products.value
  return products.value.filter((item) => item.name.toLowerCase().includes(query))
})

const {
  page,
  pageSize,
  total,
  paginatedItems: paginatedProducts,
  handlePageChange,
  handlePageSizeChange,
} = useSettingsPagination(displayedProducts, { resetOn: submittedSearch })

const fields: ListFieldDefinition[] = defineListFields([
  settingsListColumn({ key: 'name', label: '产品', column: { fixed: 'left' } }),
  settingsListColumn({ key: 'status', label: '状态', column: true }),
  settingsListColumn({ key: 'modules', label: '模块', column: true }),
])

const queryParam = (value: unknown): string => {
  if (typeof value === 'string') return value
  if (Array.isArray(value) && typeof value[0] === 'string') return value[0]
  return ''
}

const loadProducts = async (): Promise<void> => {
  if (!hasAccess.value) return

  const requestId = ++listRequestId.value
  loading.value = true
  loadError.value = null
  try {
    const data = await productApi.list()
    if (requestId !== listRequestId.value) return
    products.value = Array.isArray(data) ? data : []
  } catch (error) {
    if (requestId !== listRequestId.value) return
    loadError.value = toFeedbackError(error, '产品')
  } finally {
    if (requestId === listRequestId.value) {
      loading.value = false
    }
  }
}

const showCreateDialog = (): void => {
  if (!canCreate.value) return
  isEditMode.value = false
  selectedProduct.value = null
  productFormValues.value = { name: '', description: '' }
  dialogOpen.value = true
}

const showEditDialog = (product: ProductResponse): void => {
  if (!canEdit.value) return
  isEditMode.value = true
  selectedProduct.value = product
  productFormValues.value = {
    name: product.name,
    description: product.description ?? '',
  }
  dialogOpen.value = true
}

const onSubmit = async (values: GenericObject): Promise<void> => {
  if (isEditMode.value ? !canEdit.value : !canCreate.value) return

  const parsed = productFormZodSchema.parse(values)
  dialogSubmitting.value = true
  try {
    if (isEditMode.value && selectedProduct.value) {
      const data: ProductUpdate = {
        name: parsed.name,
        description: parsed.description ?? null,
      }
      await productApi.update(selectedProduct.value.public_id, data)
      toast.success('产品更新成功')
    } else {
      const data: ProductCreate = {
        name: parsed.name,
        description: parsed.description ?? null,
      }
      await productApi.create(data)
      toast.success('产品创建成功')
    }

    dialogOpen.value = false
    await loadProducts()
  } catch (error) {
    handleApiError(error, isEditMode.value ? '更新产品' : '创建产品')
  } finally {
    dialogSubmitting.value = false
  }
}

const toggleProduct = async (product: ProductResponse): Promise<void> => {
  if (!canEdit.value) return

  const next = !product.is_active
  if (!next) {
    const confirmed = await confirmDialog(
      `停用后产品及模块将不再用于业务配置。确定停用「${product.name}」吗？`,
      '停用产品',
    )
    if (!confirmed) return
  }

  try {
    await productApi.update(product.public_id, { is_active: next })
    toast.success(next ? '产品已启用' : '产品已停用')
    await loadProducts()
  } catch (error) {
    handleApiError(error, '更新产品状态')
  }
}

const deleteProduct = async (product: ProductResponse): Promise<void> => {
  if (!canDelete.value || !(await confirmDelete(`产品「${product.name}」`))) return

  try {
    await productApi.delete(product.public_id)
    toast.success('产品删除成功')
    await loadProducts()
  } catch (error) {
    handleApiError(error, '删除产品')
  }
}

const showCreateModuleDialog = (product: ProductResponse): void => {
  selectedProduct.value = product
  isModuleEditMode.value = false
  selectedModule.value = null
  moduleFormValues.value = { name: '', description: '' }
  moduleDialogOpen.value = true
}

const onModuleSubmit = async (values: GenericObject): Promise<void> => {
  if (!canEdit.value || !selectedProduct.value) return

  const parsed = moduleFormZodSchema.parse(values)
  moduleDialogSubmitting.value = true
  try {
    if (isModuleEditMode.value && selectedModule.value) {
      await productApi.updateModule(
        selectedProduct.value.public_id,
        selectedModule.value.public_id,
        { name: parsed.name, description: parsed.description ?? null },
      )
      toast.success('模块更新成功')
    } else {
      const data: ProductModuleCreate = {
        name: parsed.name,
        description: parsed.description ?? null,
        module_role: 'ADD_ON',
        is_active: true,
        sort_order: 0,
      }
      await productApi.createModule(selectedProduct.value.public_id, data)
      toast.success('模块创建成功')
    }

    moduleDialogOpen.value = false
    await loadProducts()
  } catch (error) {
    handleApiError(error, isModuleEditMode.value ? '更新模块' : '创建模块')
  } finally {
    moduleDialogSubmitting.value = false
  }
}

const deleteModule = async (
  product: ProductResponse,
  module: ProductModuleResponse,
): Promise<void> => {
  if (
    !canEdit.value
    || module.module_role === 'BASE'
    || !(await confirmDelete(`模块「${module.name}」`))
  ) return

  try {
    await productApi.deleteModule(product.public_id, module.public_id)
    toast.success('模块删除成功')
    await loadProducts()
  } catch (error) {
    handleApiError(error, '删除模块')
  }
}

const asProductHandler = (handler: (row: ProductResponse) => void): ActionConfig['handler'] => {
  return (row) => { handler(row as ProductResponse) }
}

const getRowActions = (row: ProductResponse): TableRowActionSet => {
  const addOnModules = row.modules.filter((module) => module.module_role !== 'BASE')
  return {
    primaryActions: [{
      id: 'edit',
      label: '编辑',
      desktopPrimary: true,
      visible: canEdit.value,
      handler: asProductHandler(showEditDialog),
    }],
    secondaryActions: [
      {
        label: '新增模块',
        visible: canEdit.value,
        handler: asProductHandler(showCreateModuleDialog),
      },
      ...addOnModules.map((module) => ({
        label: '删除模块',
        visible: canEdit.value,
        handler: asProductHandler((product) => { void deleteModule(product, module) }),
      })),
      {
        label: row.is_active ? '停用' : '启用',
        visible: canEdit.value,
        handler: asProductHandler((product) => { void toggleProduct(product) }),
      },
      {
        id: 'delete' as const,
        label: '删除',
        visible: canDelete.value,
        destructive: true,
        risk: 'destructive' as const,
        handler: asProductHandler((product) => { void deleteProduct(product) }),
      },
    ],
  }
}

useTopBarRegistration({
  actionDeps: [canCreate],
  actions: () => [{
    id: 'create-product',
    label: '新建产品',
    type: 'primary',
    icon: Plus,
    visible: canCreate.value,
    handler: showCreateDialog,
  }],
})

const handleSearchApply = (value: string): void => {
  submittedSearch.value = value.trim()
}

const handleSearchClear = (): void => {
  submittedSearch.value = ''
}

watch(() => [route.query['action'], canCreate.value] as const, ([action]) => {
  if (queryParam(action) === 'create' && canCreate.value) {
    showCreateDialog()
  }
}, { immediate: true })

watch(() => [route.query['action'], route.query['id'], products.value.length, canEdit.value] as const, ([action, id]) => {
  const actionValue = queryParam(action)
  const idValue = queryParam(id)
  if (actionValue === 'edit' && idValue !== '' && canEdit.value) {
    const product = products.value.find((item) => item.public_id === idValue || item.id === idValue)
    if (product !== undefined) showEditDialog(product)
  }
}, { immediate: true })

watch([hasAccess, teamId], (): void => {
  if (!hasAccess.value) return
  void loadProducts()
}, { immediate: true })



</script>

<template>
  <SettingsContent ariaLabel="产品管理">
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
      description="你没有访问产品管理的权限，请联系团队所有者或管理员。"
    />
    <DataTable
      v-else
      density="compact"
      :fields="fields"
      :data="paginatedProducts"
      :loading="loading"
      :load-error="loadError"
      :page="page"
      :page-size="pageSize"
      :total="total"
      height="calc(100vh - 65px)"
      height-strategy="fill"
      scroll-mode="contained"
      compact-pagination
      empty-title="暂无产品"
      :empty-reason="submittedSearch.trim() !== '' ? 'filtered' : 'not-created'"
      :empty-description="canCreate ? '' : '你没有创建产品的权限，请联系团队管理员'"
      :get-row-actions="getRowActions"
      search-enabled
      :search="submittedSearch"
      search-placeholder="搜索产品名称"
      :search-loading="loading"
      @update:page="handlePageChange"
      @update:page-size="handlePageSizeChange"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
      @filter-reset="handleSearchClear"
      @retry="loadProducts"
    >
      <template v-if="canCreate" #tableTools>
        <Button
          type="button"
          class="h-control gap-space-1 px-space-4 text-control-sm font-medium shadow-1"
          @click="showCreateDialog"
        >
          <Plus class="size-3.5" aria-hidden="true" />
          新建产品
        </Button>
      </template>
      <template #cell-name="{ row }">
        <div class="min-w-0 max-w-full truncate font-medium text-foreground">{{ row.name }}</div>
        <div class="mt-1 min-w-0 max-w-full truncate text-xs text-muted-foreground">{{ row.description || '暂无描述' }}</div>
      </template>
      <template #cell-status="{ row }">
        <StatusBadge
          type="generic"
          :status="row.is_active ? 'active' : 'inactive'"
          :label="row.is_active ? '启用' : '停用'"
        />
      </template>
      <template #cell-modules="{ row }">
        <div class="min-w-0 max-w-full truncate text-sm">
          模块：{{ row.modules.length }} 个
          <span v-if="row.modules.find((module) => module.module_role === 'BASE')">
            ；基础模块：{{ row.modules.find((module) => module.module_role === 'BASE')?.name }}
          </span>
        </div>
        <div class="mt-1 min-w-0 space-y-1">
          <div
            v-for="module in row.modules"
            :key="module.public_id"
            class="min-w-0 max-w-full truncate text-sm text-muted-foreground"
          >
            {{ module.name }}
          </div>
        </div>
      </template>
    </DataTable>
  </SettingsContent>

  <Dialog v-model:open="dialogOpen">
    <DialogContent class="z-[1000]">
      <DialogHeader>
        <DialogTitle>{{ isEditMode ? '编辑产品' : '新建产品' }}</DialogTitle>
        <DialogDescription class="sm:sr-only">维护产品名称和描述。</DialogDescription>
      </DialogHeader>
      <Form
        v-if="dialogOpen"
        :validation-schema="productFormSchema"
        :initial-values="productFormValues"
        class="space-y-4"
        @submit="onSubmit"
      >
        <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" name="name">
          <InputField
            id="product-name"
            name="name"
            label="名称"
            :model-value="value as string"
            :error="errorMessage ?? ''"
            @update:model-value="handleChange"
            @blur="handleBlur"
          />
        </Field>
        <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" name="description">
          <TextareaField
            id="product-description"
            name="description"
            label="描述"
            :model-value="value as string"
            :error="errorMessage ?? ''"
            @update:model-value="handleChange"
            @blur="handleBlur"
          />
        </Field>
        <DialogFooter>
          <Button type="submit" :disabled="dialogSubmitting">保存</Button>
        </DialogFooter>
      </Form>
    </DialogContent>
  </Dialog>

  <Dialog v-model:open="moduleDialogOpen">
    <DialogContent class="z-[1000]">
      <DialogHeader>
        <DialogTitle>{{ isModuleEditMode ? '编辑模块' : '新增模块' }}</DialogTitle>
        <DialogDescription>
          增强模块用于扩展产品能力；基础模块不可修改状态或删除。
        </DialogDescription>
      </DialogHeader>
      <Form
        v-if="moduleDialogOpen"
        :validation-schema="moduleFormSchema"
        :initial-values="moduleFormValues"
        class="space-y-4"
        @submit="onModuleSubmit"
      >
        <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" name="name">
          <InputField
            id="product-module-name"
            name="name"
            label="名称"
            :model-value="value as string"
            :error="errorMessage ?? ''"
            @update:model-value="handleChange"
            @blur="handleBlur"
          />
        </Field>
        <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" name="description">
          <TextareaField
            id="product-module-description"
            name="description"
            label="描述"
            :model-value="value as string"
            :error="errorMessage ?? ''"
            @update:model-value="handleChange"
            @blur="handleBlur"
          />
        </Field>
        <DialogFooter>
          <Button type="submit" :disabled="moduleDialogSubmitting">保存</Button>
        </DialogFooter>
      </Form>
    </DialogContent>
  </Dialog>
</template>

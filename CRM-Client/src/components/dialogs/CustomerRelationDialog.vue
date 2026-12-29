<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { onClickOutside } from '@vueuse/core'
import { ArrowLeftRight, Plus, Search, X } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import { Textarea } from '@/components/ui/textarea'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import CustomerFormDialog from '@/components/dialogs/CustomerFormDialog.vue'
import customerApi, {
  type CustomerCreatePrefill,
  type CustomerDetailResponse,
  type CustomerRelationDirection,
  type CustomerRelationResponse,
  type RelatedCustomerSummary,
} from '@/api/customer'
import { usePermissionStore } from '@/stores/permissions'
import { handleApiError } from '@/utils/errorHandler'
import {
  buildBidirectionalRelationPreview,
  CUSTOMER_RELATION_DIRECTION_META,
  CUSTOMER_RELATION_DIRECTION_OPTIONS,
  getCustomerRelationBadgeClass,
} from '@/utils/customerRelation'
import { licenseDisplayStatus } from '@/utils/licenseStatus'
import type { FormSuccessPayload } from '@/types/actionOutcome'

interface Props {
  open: boolean
  customerId: string
  currentCustomer: CustomerDetailResponse | null
  relation?: CustomerRelationResponse | null
  elevated?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  relation: null,
  elevated: false,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  'success': [relation: CustomerRelationResponse]
}>()

const permissionStore = usePermissionStore()
const canCreateCustomer = computed(() => permissionStore.hasPermission('customer:create'))
const isEditMode = computed(() => props.relation !== null)

const selectedDirection = ref<CustomerRelationDirection>('SUBSIDIARY')
const selectedCandidate = ref<RelatedCustomerSummary | null>(null)
const searchQuery = ref('')
const candidates = ref<RelatedCustomerSummary[]>([])
const searching = ref(false)
const dropdownOpen = ref(false)
const remark = ref('')
const submitting = ref(false)
const submitErrorMessage = ref<string | null>(null)
const createCustomerDialogOpen = ref(false)
const searchBoxRef = ref<HTMLElement | null>(null)

onClickOutside(searchBoxRef, () => {
  dropdownOpen.value = false
})

let searchTimer: number | null = null
let searchGeneration = 0

const currentCustomerName = computed(() => {
  const name = props.currentCustomer?.account_name
  return name !== undefined && name !== '' ? name : '当前客户'
})

const preview = computed(() => {
  const direction = isEditMode.value && props.relation !== null
    ? props.relation.direction
    : selectedDirection.value
  const otherName = isEditMode.value && props.relation !== null
    ? props.relation.related_customer.account_name
    : (selectedCandidate.value?.account_name ?? '对方客户')
  return buildBidirectionalRelationPreview({
    currentCustomerName: currentCustomerName.value,
    otherCustomerName: otherName,
    direction,
  })
})

const createCustomerPrefill = computed<CustomerCreatePrefill>(() => {
  const prefill: CustomerCreatePrefill = {}
  const trimmedSearch = searchQuery.value.trim()
  if (trimmedSearch !== '') {
    prefill.account_name = trimmedSearch
  }
  if (selectedDirection.value === 'NEW_ENTITY' && props.currentCustomer !== null) {
    if (props.currentCustomer.city !== '') prefill.city = props.currentCustomer.city
    const productId = props.currentCustomer.product_public_id
    if (productId !== null && productId !== undefined && productId !== '') {
      prefill.product_public_id = productId
    }
    const industry = props.currentCustomer.industry
    if (industry !== null && industry !== undefined && industry !== '') {
      prefill.industry = industry
    }
  }
  return prefill
})

const canSubmit = computed(() => {
  if (submitting.value) return false
  if (isEditMode.value) return props.relation !== null
  return selectedCandidate.value !== null
})

function clearSearchTimer(): void {
  if (searchTimer !== null) {
    window.clearTimeout(searchTimer)
    searchTimer = null
  }
}

onBeforeUnmount(clearSearchTimer)

async function fetchCandidates(keyword: string): Promise<void> {
  if (!props.open || isEditMode.value || props.customerId === '') return
  const generation = ++searchGeneration
  searching.value = true
  try {
    const trimmedKeyword = keyword.trim()
    const items = await customerApi.searchRelationCandidates(
      props.customerId,
      trimmedKeyword !== '' ? { q: trimmedKeyword, limit: 20 } : { limit: 20 },
    )
    if (generation === searchGeneration) {
      candidates.value = items
    }
  } catch (error) {
    handleApiError(error, '搜索可关联客户')
  } finally {
    if (generation === searchGeneration) {
      searching.value = false
    }
  }
}

watch(
  [(): boolean => props.open, (): CustomerRelationResponse | null => props.relation],
  ([open, relation]): void => {
    clearSearchTimer()
    searchGeneration += 1
    submitErrorMessage.value = null
    submitting.value = false
    createCustomerDialogOpen.value = false
    if (!open) {
      dropdownOpen.value = false
      return
    }
    if (relation !== null) {
      selectedDirection.value = relation.direction
      selectedCandidate.value = relation.related_customer
      remark.value = relation.remark ?? ''
      searchQuery.value = ''
      candidates.value = []
      dropdownOpen.value = false
    } else {
      selectedDirection.value = 'SUBSIDIARY'
      selectedCandidate.value = null
      remark.value = ''
      searchQuery.value = ''
      candidates.value = []
      dropdownOpen.value = false
      void fetchCandidates('')
    }
  },
  { immediate: true },
)

function handleSearchInput(value: string | number): void {
  const nextQuery = String(value)
  searchQuery.value = nextQuery
  dropdownOpen.value = true
  clearSearchTimer()
  searchTimer = window.setTimeout(() => {
    void fetchCandidates(nextQuery)
  }, 250)
}

function handleSelectCandidate(candidate: RelatedCustomerSummary): void {
  selectedCandidate.value = candidate
  searchQuery.value = ''
  dropdownOpen.value = false
  submitErrorMessage.value = null
}

function handleClearCandidate(): void {
  selectedCandidate.value = null
  dropdownOpen.value = true
  void fetchCandidates(searchQuery.value)
}

function handleOpenCreateCustomer(): void {
  dropdownOpen.value = false
  createCustomerDialogOpen.value = true
}

async function handleCreatedCustomerSuccess(payload?: FormSuccessPayload): Promise<void> {
  createCustomerDialogOpen.value = false
  const createdCustomerId = payload?.entityId !== undefined ? String(payload.entityId) : ''
  if (createdCustomerId === '') return
  submitting.value = true
  submitErrorMessage.value = null
  try {
    const createdRelation = await customerApi.createCustomerRelation(props.customerId, {
      related_customer_id: createdCustomerId,
      direction: selectedDirection.value,
      remark: remark.value.trim() || null,
    })
    toast.success('已新建客户并建立关联')
    emit('update:open', false)
    emit('success', createdRelation)
  } catch (error) {
    submitErrorMessage.value = '客户已新建，但建立关联失败，请重试'
    handleApiError(error, '建立客户关联')
    await fetchCandidates('')
    const match = candidates.value.find(item => item.id === createdCustomerId)
    if (match !== undefined) selectedCandidate.value = match
  } finally {
    submitting.value = false
  }
}

async function handleSubmit(): Promise<void> {
  if (!canSubmit.value) return
  submitting.value = true
  submitErrorMessage.value = null
  const normalizedRemark = remark.value.trim() || null
  try {
    if (isEditMode.value && props.relation !== null) {
      const updated = await customerApi.updateCustomerRelation(
        props.customerId,
        props.relation.id,
        { remark: normalizedRemark },
      )
      toast.success('关联备注已更新')
      emit('update:open', false)
      emit('success', updated)
      return
    }

    const candidate = selectedCandidate.value
    if (candidate === null) return
    const created = await customerApi.createCustomerRelation(props.customerId, {
      related_customer_id: candidate.id,
      direction: selectedDirection.value,
      remark: normalizedRemark,
    })
    toast.success('已添加关联客户')
    emit('update:open', false)
    emit('success', created)
  } catch (error) {
    handleApiError(error, isEditMode.value ? '更新关联备注' : '添加关联客户')
  } finally {
    submitting.value = false
  }
}

function handleOpenChange(open: boolean): void {
  if (submitting.value) return
  emit('update:open', open)
}
</script>

<template>
  <Dialog :open="props.open" @update:open="handleOpenChange">
    <DialogContent
      size="md"
      v-bind="elevated ? { elevated: true } : {}"
      class="customer-relation-dialog"
    >
      <DialogHeader>
        <DialogTitle>{{ isEditMode ? '编辑关联备注' : '添加关联客户' }}</DialogTitle>
        <DialogDescription>
          {{
            isEditMode
              ? `修改与「${props.relation?.related_customer.account_name ?? ''}」的关联备注`
              : `为「${currentCustomerName}」建立双向同步的关联客户关系`
          }}
        </DialogDescription>
      </DialogHeader>

      <div class="customer-relation-dialog__body space-y-4">
        <div v-if="isEditMode && props.relation" class="customer-relation-edit-summary">
          <span
            class="customer-relation-direction-pill"
            :class="getCustomerRelationBadgeClass(props.relation.direction)"
          >
            {{ CUSTOMER_RELATION_DIRECTION_META[props.relation.direction].label }}
          </span>
          <span class="font-medium text-foreground">
            {{ props.relation.related_customer.account_name }}
          </span>
        </div>

        <template v-else>
          <!-- 关系方向 -->
          <div class="grid gap-1">
            <Label class="flex h-5 items-center text-caption font-medium text-foreground">关系类型与方向</Label>
            <RadioGroup
              :model-value="selectedDirection"
              class="customer-relation-direction-grid"
              aria-label="关系类型与方向"
              @update:model-value="selectedDirection = $event as CustomerRelationDirection"
            >
              <label
                v-for="option in CUSTOMER_RELATION_DIRECTION_OPTIONS"
                :key="option.direction"
                :for="`relation-direction-${option.direction}`"
                class="customer-relation-direction-option"
                :class="{ 'is-selected': selectedDirection === option.direction }"
              >
                <RadioGroupItem
                  :id="`relation-direction-${option.direction}`"
                  :value="option.direction"
                  :aria-label="option.label"
                  class="mt-0.5 shrink-0"
                />
                <span class="flex min-w-0 flex-col gap-0.5">
                  <span class="customer-relation-direction-option__label">{{ option.label }}</span>
                  <span class="customer-relation-direction-option__hint">
                    对方显示：{{ CUSTOMER_RELATION_DIRECTION_META[option.reverseDirection].label }}
                  </span>
                </span>
              </label>
            </RadioGroup>
          </div>

          <!-- 选择关联客户 -->
          <div class="grid gap-1">
            <Label for="relation-customer-search" class="flex h-5 items-center text-caption font-medium text-foreground">关联客户</Label>
            <div v-if="selectedCandidate" class="customer-relation-selected">
              <div class="customer-relation-selected__info">
                <span class="font-medium text-foreground truncate">
                  {{ selectedCandidate.account_name }}
                </span>
                <span v-if="selectedCandidate.city" class="text-xs text-muted-foreground">
                  {{ selectedCandidate.city }}
                </span>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                aria-label="清除已选关联客户"
                @click="handleClearCandidate"
              >
                <X class="w-4 h-4" />
              </Button>
            </div>

            <div v-else ref="searchBoxRef" class="customer-relation-search-box">
              <div class="relative">
                <Search
                  class="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none"
                  aria-hidden="true"
                />
                <Input
                  id="relation-customer-search"
                  :model-value="searchQuery"
                  placeholder="搜索已有客户名称或城市…"
                  class="pl-9"
                  @focus="dropdownOpen = true"
                  @keydown.escape.stop="dropdownOpen = false"
                  @update:model-value="handleSearchInput"
                />
              </div>

              <div v-if="dropdownOpen" class="customer-relation-dropdown">
                <div v-if="searching" class="customer-relation-dropdown__empty">
                  正在搜索客户…
                </div>
                <div v-else-if="candidates.length === 0" class="customer-relation-dropdown__empty">
                  未找到匹配的可关联客户
                </div>
                <ul v-else class="customer-relation-dropdown__list" role="listbox" aria-label="可关联客户列表">
                  <li v-for="candidate in candidates" :key="candidate.id">
                    <button
                      type="button"
                      class="customer-relation-dropdown__item"
                      @click="handleSelectCandidate(candidate)"
                    >
                      <div class="min-w-0 flex-1">
                        <div class="font-medium text-foreground truncate">
                          {{ candidate.account_name }}
                        </div>
                        <div class="text-xs text-muted-foreground truncate">
                          {{ candidate.city || '未填写城市' }}
                        </div>
                      </div>
                      <div class="flex items-center gap-1.5 shrink-0">
                        <StatusBadge
                          v-if="candidate.derived_status"
                          type="customerDerived"
                          :status="candidate.derived_status"
                        />
                        <StatusBadge
                          type="licenseStatus"
                          :status="licenseDisplayStatus(candidate)"
                        />
                      </div>
                    </button>
                  </li>
                </ul>

                <div v-if="canCreateCustomer" class="customer-relation-dropdown__footer">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    class="w-full justify-start text-primary"
                    @click="handleOpenCreateCustomer"
                  >
                    <Plus class="w-4 h-4 mr-1.5" />
                    新建客户并关联
                  </Button>
                </div>
              </div>
            </div>
          </div>

          <!-- 双向同步预览 -->
          <div class="customer-relation-preview" role="status">
            <div class="customer-relation-preview__header">
              <ArrowLeftRight class="w-3.5 h-3.5" aria-hidden="true" />
              <span>双向关系预览</span>
            </div>
            <p class="customer-relation-preview__line">{{ preview.currentCustomerLine }}</p>
            <p class="customer-relation-preview__line">{{ preview.otherCustomerLine }}</p>
          </div>
        </template>

        <!-- 备注 -->
        <div class="grid gap-1">
          <div class="flex h-5 items-center justify-between gap-2">
            <Label for="relation-remark" class="text-caption font-medium text-foreground">关系备注（选填）</Label>
            <span class="text-caption text-muted-foreground">{{ remark.length }}/200</span>
          </div>
          <Textarea
            id="relation-remark"
            v-model="remark"
            maxlength="200"
            rows="3"
            placeholder="例如：2026年Q1起由新主体统一签约续费、同集团华东事业部等"
          />
        </div>

        <p v-if="submitErrorMessage" class="m-0 text-caption font-medium text-danger" role="alert">
          {{ submitErrorMessage }}
        </p>
      </div>

      <DialogFooter>
        <Button type="button" variant="outline" :disabled="submitting" @click="handleOpenChange(false)">
          取消
        </Button>
        <Button type="button" :disabled="!canSubmit" @click="handleSubmit">
          {{ submitting ? '提交中…' : (isEditMode ? '保存备注' : '确认关联') }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>

  <CustomerFormDialog
    v-if="canCreateCustomer"
    mode="create"
    :open="createCustomerDialogOpen"
    :elevated="true"
    :prefill="createCustomerPrefill"
    @update:open="createCustomerDialogOpen = $event"
    @success="handleCreatedCustomerSuccess"
  />
</template>

<style scoped lang="scss">
.customer-relation-edit-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 8px;
  background: hsl(var(--muted) / 0.5);
}

.customer-relation-direction-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 9999px;
  border: 1px solid transparent;
  font-size: var(--font-size-caption);
  font-weight: 500;
}

.customer-relation-direction-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.customer-relation-direction-option {
  display: flex;
  flex-direction: row;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid hsl(var(--border));
  background: hsl(var(--background));
  text-align: left;
  cursor: pointer;
  transition: border-color var(--duration-base) var(--ease-standard), background-color var(--duration-base) var(--ease-standard);

  &:hover {
    border-color: hsl(var(--primary) / 0.5);
  }

  &.is-selected {
    border-color: hsl(var(--primary));
    background: hsl(var(--primary) / 0.08);
  }
}

.customer-relation-direction-option__label {
  font-size: var(--font-size-control-sm);
  font-weight: 500;
  color: hsl(var(--foreground));
}

.customer-relation-direction-option__hint {
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
}

.customer-relation-selected {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 12px;
  border-radius: 8px;
  border: 1px solid hsl(var(--border));
  background: hsl(var(--muted) / 0.35);
}

.customer-relation-selected__info {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.customer-relation-search-box {
  position: relative;
}

.customer-relation-dropdown {
  position: absolute;
  top: calc(100% + 6px);
  left: 0;
  right: 0;
  z-index: 50;
  border-radius: 8px;
  border: 1px solid hsl(var(--border));
  background: hsl(var(--popover));
  box-shadow: var(--shadow-3);
  overflow: hidden;
}

.customer-relation-dropdown__empty {
  padding: 12px;
  font-size: var(--font-size-control-sm);
  color: hsl(var(--muted-foreground));
  text-align: center;
}

.customer-relation-dropdown__list {
  list-style: none;
  margin: 0;
  padding: 4px;
  max-height: 200px;
  overflow-y: auto;
}

.customer-relation-dropdown__item {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 10px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  text-align: left;
  cursor: pointer;

  &:hover {
    background: hsl(var(--accent));
  }
}

.customer-relation-dropdown__footer {
  padding: 6px;
  border-top: 1px solid hsl(var(--border));
  background: hsl(var(--muted) / 0.25);
}

.customer-relation-preview {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid hsl(var(--border));
  background: hsl(var(--muted) / 0.35);
  font-size: var(--font-size-caption);
}

.customer-relation-preview__header {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 500;
  color: hsl(var(--foreground));
}

.customer-relation-preview__line {
  margin: 0;
  color: hsl(var(--muted-foreground));
}
</style>

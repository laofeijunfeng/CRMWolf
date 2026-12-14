<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { onClickOutside } from '@vueuse/core'
import { Search, X } from 'lucide-vue-next'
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
import { CheckboxField } from '@/components/crmwolf'
import customerApi, {
  type CustomerDetailResponse,
  type TradePartyCandidate,
  type TradePartyResponse,
} from '@/api/customer'
import { handleApiError } from '@/utils/errorHandler'
import { CUSTOMER_RELATION_DIRECTION_META } from '@/utils/customerRelation'

interface Props {
  open: boolean
  customerId: string
  currentCustomer: CustomerDetailResponse | null
  elevated?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  elevated: false,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  'success': [tradeParty: TradePartyResponse]
}>()

const selectedCandidate = ref<TradePartyCandidate | null>(null)
const searchQuery = ref('')
const candidates = ref<TradePartyCandidate[]>([])
const searching = ref(false)
const dropdownOpen = ref(false)
const setAsDefault = ref(false)
const submitting = ref(false)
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

/** 设计稿：关联客户排前面，其余归到「全部客户」。 */
const relatedCandidates = computed(() => candidates.value.filter(item => item.relation_direction !== null))
const otherCandidates = computed(() => candidates.value.filter(item => item.relation_direction === null))

const canSubmit = computed(() => !submitting.value && selectedCandidate.value !== null)

const candidateMeta = (candidate: TradePartyCandidate): string => {
  const parts: string[] = []
  if (candidate.relation_direction !== null) {
    parts.push(CUSTOMER_RELATION_DIRECTION_META[candidate.relation_direction].label)
  }
  const city = candidate.customer.city?.trim() ?? ''
  if (city !== '') parts.push(city)
  parts.push(`抬头${candidate.invoice_title_count}个`)
  return parts.join('，')
}

function clearSearchTimer(): void {
  if (searchTimer !== null) {
    window.clearTimeout(searchTimer)
    searchTimer = null
  }
}

onBeforeUnmount(clearSearchTimer)

async function fetchCandidates(keyword: string): Promise<void> {
  if (!props.open || props.customerId === '') return
  const generation = ++searchGeneration
  searching.value = true
  try {
    const trimmedKeyword = keyword.trim()
    const items = await customerApi.searchTradePartyCandidates(
      props.customerId,
      trimmedKeyword !== '' ? { q: trimmedKeyword, limit: 20 } : { limit: 20 },
    )
    if (generation === searchGeneration) candidates.value = items
  } catch (error) {
    handleApiError(error, '搜索可添加的交易主体')
  } finally {
    if (generation === searchGeneration) searching.value = false
  }
}

watch(
  (): boolean => props.open,
  (open): void => {
    clearSearchTimer()
    searchGeneration += 1
    submitting.value = false
    if (!open) {
      dropdownOpen.value = false
      return
    }
    selectedCandidate.value = null
    setAsDefault.value = false
    searchQuery.value = ''
    candidates.value = []
    dropdownOpen.value = false
    void fetchCandidates('')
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

function handleSelectCandidate(candidate: TradePartyCandidate): void {
  selectedCandidate.value = candidate
  searchQuery.value = ''
  dropdownOpen.value = false
}

function handleClearCandidate(): void {
  selectedCandidate.value = null
  dropdownOpen.value = true
  void fetchCandidates(searchQuery.value)
}

async function handleSubmit(): Promise<void> {
  const candidate = selectedCandidate.value
  if (submitting.value || candidate === null) return
  submitting.value = true
  try {
    const created = await customerApi.addCustomerTradeParty(props.customerId, {
      trade_party_customer_id: candidate.customer.id,
      is_default: setAsDefault.value,
    })
    toast.success('已添加交易主体')
    emit('update:open', false)
    emit('success', created)
  } catch (error) {
    handleApiError(error, '添加交易主体')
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
    <DialogContent size="md" v-bind="elevated ? { elevated: true } : {}" class="customer-trade-party-dialog">
      <DialogHeader>
        <DialogTitle>添加交易主体</DialogTitle>
        <DialogDescription>选择可以替「{{ currentCustomerName }}」签约、付款、收票的客户。</DialogDescription>
      </DialogHeader>

      <div class="customer-trade-party-dialog__body space-y-4">
        <div class="grid gap-1">
          <Label for="trade-party-customer-search" class="flex h-5 items-center text-caption font-medium text-foreground">
            交易主体
          </Label>
          <div v-if="selectedCandidate" class="customer-trade-party-selected">
            <div class="customer-trade-party-selected__info">
              <span class="font-medium text-foreground truncate">
                {{ selectedCandidate.customer.account_name }}
              </span>
              <span class="text-xs text-muted-foreground">{{ candidateMeta(selectedCandidate) }}</span>
            </div>
            <Button type="button" variant="ghost" size="sm" aria-label="清除已选交易主体" @click="handleClearCandidate">
              <X class="w-4 h-4" aria-hidden="true" />
            </Button>
          </div>

          <div v-else ref="searchBoxRef" class="customer-trade-party-search-box">
            <div class="relative">
              <Search
                class="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none"
                aria-hidden="true"
              />
              <Input
                id="trade-party-customer-search"
                :model-value="searchQuery"
                placeholder="搜索客户名称"
                class="pl-9"
                @focus="dropdownOpen = true"
                @keydown.escape.stop="dropdownOpen = false"
                @update:model-value="handleSearchInput"
              />
            </div>

            <div v-if="dropdownOpen" class="customer-trade-party-dropdown">
              <div v-if="searching" class="customer-trade-party-dropdown__empty">正在搜索客户…</div>
              <div v-else-if="candidates.length === 0" class="customer-trade-party-dropdown__empty">
                未找到可添加的客户
              </div>
              <template v-else>
                <template v-if="relatedCandidates.length > 0">
                  <div class="customer-trade-party-dropdown__group">关联客户</div>
                  <ul class="customer-trade-party-dropdown__list" role="listbox" aria-label="关联客户">
                    <li v-for="candidate in relatedCandidates" :key="candidate.customer.id">
                      <button type="button" class="customer-trade-party-dropdown__item" @click="handleSelectCandidate(candidate)">
                        <div class="min-w-0 flex-1">
                          <div class="font-medium text-foreground truncate">{{ candidate.customer.account_name }}</div>
                          <div class="text-xs text-muted-foreground truncate">{{ candidateMeta(candidate) }}</div>
                        </div>
                      </button>
                    </li>
                  </ul>
                </template>
                <template v-if="otherCandidates.length > 0">
                  <div class="customer-trade-party-dropdown__group">全部客户</div>
                  <ul class="customer-trade-party-dropdown__list" role="listbox" aria-label="全部客户">
                    <li v-for="candidate in otherCandidates" :key="candidate.customer.id">
                      <button type="button" class="customer-trade-party-dropdown__item" @click="handleSelectCandidate(candidate)">
                        <div class="min-w-0 flex-1">
                          <div class="font-medium text-foreground truncate">{{ candidate.customer.account_name }}</div>
                          <div class="text-xs text-muted-foreground truncate">{{ candidateMeta(candidate) }}</div>
                        </div>
                      </button>
                    </li>
                  </ul>
                </template>
              </template>
            </div>
          </div>
        </div>

        <CheckboxField
          id="trade-party-set-default"
          v-model="setAsDefault"
          label="设为默认交易主体"
        />
      </div>

      <DialogFooter>
        <Button type="button" variant="outline" :disabled="submitting" @click="handleOpenChange(false)">
          取消
        </Button>
        <Button type="button" :disabled="!canSubmit" @click="handleSubmit">
          {{ submitting ? '提交中…' : '添加' }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

<style scoped lang="scss">
.customer-trade-party-selected {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 12px;
  border-radius: 8px;
  border: 1px solid hsl(var(--border));
  background: hsl(var(--muted) / 0.35);
}

.customer-trade-party-selected__info {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.customer-trade-party-search-box {
  position: relative;
}

.customer-trade-party-dropdown {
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

.customer-trade-party-dropdown__empty {
  padding: 12px;
  font-size: var(--font-size-control-sm);
  color: hsl(var(--muted-foreground));
  text-align: center;
}

.customer-trade-party-dropdown__group {
  padding: 8px 12px 2px;
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
}

.customer-trade-party-dropdown__list {
  list-style: none;
  margin: 0;
  padding: 4px;
  max-height: 160px;
  overflow-y: auto;
}

.customer-trade-party-dropdown__item {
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
</style>

<script setup lang="ts">
/**
 * CampaignAddItemsDialog - 专题清单工作台内「+ 添加线索/客户/商机」搜索入队弹窗（CRM-320）
 */
import { computed, ref, watch } from 'vue'
import { Loader2, Search } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { InputField } from '@/components/crmwolf'
import { campaignListApi } from '@/api/campaignList'
import type {
  CampaignBatchAddResponse,
  CampaignCandidateEntityItem,
  CampaignEntityType,
} from '@/schemas/campaignList'
import { handleApiError } from '@/utils/errorHandler'
import {
  CAMPAIGN_ENTITY_LABELS,
  CAMPAIGN_ENTITY_UNITS,
  formatCampaignBatchReceipt,
} from './campaignUtils'

interface Props {
  open: boolean
  campaignListId: string
  campaignListName: string
  entityType: CampaignEntityType
}

const props = defineProps<Props>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  added: [res: CampaignBatchAddResponse]
}>()

const searchQuery = ref('')
const loading = ref(false)
const submitting = ref(false)
const candidates = ref<CampaignCandidateEntityItem[]>([])
const selectedIds = ref<string[]>([])
let timer: number | undefined
let reqSeq = 0

const entityLabel = computed(() => CAMPAIGN_ENTITY_LABELS[props.entityType])
const unitLabel = computed(() => CAMPAIGN_ENTITY_UNITS[props.entityType])

async function fetchCandidates(keyword: string): Promise<void> {
  if (!props.campaignListId) return
  const seq = ++reqSeq
  loading.value = true
  try {
    const res = await campaignListApi.searchCandidateEntities(props.campaignListId, {
      search: keyword.trim() || undefined,
      limit: 30,
    })
    if (seq !== reqSeq) return
    candidates.value = res.items
  } catch (error) {
    if (seq === reqSeq) handleApiError(error, `搜索${entityLabel.value}`)
  } finally {
    if (seq === reqSeq) loading.value = false
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      searchQuery.value = ''
      selectedIds.value = []
      void fetchCandidates('')
    }
  },
)

watch(searchQuery, (val) => {
  if (!props.open) return
  if (timer !== undefined) window.clearTimeout(timer)
  timer = window.setTimeout(() => {
    void fetchCandidates(val)
  }, 220)
})

function togglePick(item: CampaignCandidateEntityItem): void {
  if (item.already_in_list) return
  const idx = selectedIds.value.indexOf(item.public_id)
  if (idx >= 0) {
    selectedIds.value.splice(idx, 1)
  } else {
    if (selectedIds.value.length >= 50) {
      toast.warning('单次最多添加 50 条记录')
      return
    }
    selectedIds.value.push(item.public_id)
  }
}

async function handleSubmit(): Promise<void> {
  if (selectedIds.value.length === 0 || submitting.value) return
  submitting.value = true
  try {
    const res = await campaignListApi.batchAddItems(props.campaignListId, [...selectedIds.value])
    toast.success(formatCampaignBatchReceipt(res))
    emit('added', res)
    emit('update:open', false)
  } catch (error) {
    handleApiError(error, '添加记录到专题清单')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <Dialog :open="open" @update:open="emit('update:open', $event)">
    <DialogContent size="md" data-testid="campaign-add-items-dialog">
      <DialogHeader>
        <DialogTitle>添加{{ entityLabel }}到「{{ campaignListName }}」</DialogTitle>
        <DialogDescription>
          仅检索你权限范围内的{{ entityLabel }}，已在清单中的记录会自动标灰去重。
        </DialogDescription>
      </DialogHeader>

      <div class="space-y-3">
        <div class="relative">
          <InputField
            id="campaign-candidate-search"
            v-model="searchQuery"
            :placeholder="`搜索${entityLabel}名称…`"
          />
          <Search class="pointer-events-none absolute top-1/2 right-3 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
        </div>

        <div class="max-h-80 space-y-2 overflow-y-auto pr-space-1">
          <div v-if="loading" class="flex items-center justify-center gap-space-2 py-space-8 text-caption text-muted-foreground">
            <Loader2 class="size-4 animate-spin" aria-hidden="true" />
            正在检索可添加的{{ entityLabel }}…
          </div>

          <div
            v-else-if="candidates.length === 0"
            class="rounded-xl border border-dashed border-border py-space-8 text-center text-caption text-muted-foreground"
          >
            未找到匹配的{{ entityLabel }}
          </div>

          <div
            v-for="item in candidates"
            :key="item.public_id"
            role="button"
            :tabindex="item.already_in_list ? -1 : 0"
            :aria-disabled="item.already_in_list"
            class="flex w-full items-center gap-space-3 rounded-xl border px-space-3 py-space-2 text-left transition-colors"
            :class="
              item.already_in_list
                ? 'cursor-not-allowed border-hairline bg-muted/40 opacity-65'
                : selectedIds.includes(item.public_id)
                  ? 'cursor-pointer border-brand bg-brand/5'
                  : 'cursor-pointer border-hairline bg-card hover:border-border hover:bg-muted/30'
            "
            :data-testid="`campaign-candidate-${item.public_id}`"
            @click="!item.already_in_list && togglePick(item)"
            @keydown.enter.prevent="!item.already_in_list && togglePick(item)"
            @keydown.space.prevent="!item.already_in_list && togglePick(item)"
          >
            <Checkbox
              :checked="item.already_in_list || selectedIds.includes(item.public_id)"
              :disabled="item.already_in_list"
              :aria-label="`选择 ${item.name}`"
              class="shrink-0"
              @click.stop
              @update:checked="!item.already_in_list && togglePick(item)"
            />
            <div class="min-w-0 flex-1">
              <div class="truncate text-control-sm font-medium text-foreground">{{ item.name }}</div>
              <div class="mt-space-1 flex items-center gap-space-2 truncate text-caption text-muted-foreground">
                <span v-if="item.subtitle">{{ item.subtitle }}</span>
                <span v-if="item.owner_name">负责人：{{ item.owner_name }}</span>
              </div>
            </div>
            <span
              v-if="item.already_in_list"
              class="shrink-0 rounded-pill bg-muted px-space-2 py-space-1 text-caption text-muted-foreground"
            >
              已在清单中
            </span>
            <span
              v-else-if="item.status_label"
              class="shrink-0 rounded-pill bg-muted px-space-2 py-space-1 text-caption text-muted-foreground"
            >
              {{ item.status_label }}
            </span>
          </div>
        </div>
      </div>

      <DialogFooter class="flex flex-row items-center justify-between border-t border-hairline pt-space-4">
        <span class="text-caption text-muted-foreground">
          已勾选 {{ selectedIds.length }} {{ unitLabel }}
        </span>
        <div class="flex items-center gap-space-2">
          <Button variant="outline" type="button" @click="emit('update:open', false)">取消</Button>
          <Button
            type="button"
            :disabled="selectedIds.length === 0 || submitting"
            :loading="submitting"
            data-testid="confirm-add-candidates-btn"
            @click="handleSubmit"
          >
            确认添加（{{ selectedIds.length }} {{ unitLabel }}）
          </Button>
        </div>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

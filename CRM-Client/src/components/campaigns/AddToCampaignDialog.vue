<script setup lang="ts">
/**
 * AddToCampaignDialog - 加入或新建专题作战清单弹窗（CRM-320，对齐图 4 左侧）
 * 自动锁定并高亮当前对象类型，只列匹配类型的进行中清单，支持自动去重或顺手新建并加入。
 */
import { computed, ref, watch } from 'vue'
import { Loader2, Plus, ShieldCheck } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { InputField, SelectField } from '@/components/crmwolf'
import { campaignListApi } from '@/api/campaignList'
import type {
  CampaignBatchAddResponse,
  CampaignEntityType,
  CampaignList,
  CampaignScope,
  CampaignTemplate,
} from '@/schemas/campaignList'
import { handleApiError } from '@/utils/errorHandler'
import {
  CAMPAIGN_ENTITY_DESCRIPTIONS,
  CAMPAIGN_ENTITY_LABELS,
  CAMPAIGN_ENTITY_UNITS,
  formatCampaignBatchReceipt,
  formatCampaignColumnsPreview,
} from './campaignUtils'

interface Props {
  open: boolean
  entityType: CampaignEntityType
  entityIds: readonly string[]
  elevated?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  elevated: false,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  added: [result: CampaignBatchAddResponse]
}>()

const ENTITY_CARDS: readonly CampaignEntityType[] = ['LEAD', 'CUSTOMER', 'OPPORTUNITY']
const CREATE_NEW_OPTION = '__CREATE_NEW__'

const loading = ref(false)
const submitting = ref(false)
const activeLists = ref<CampaignList[]>([])
const templates = ref<CampaignTemplate[]>([])
const canManageTeamLists = ref(false)

const selectedOption = ref<string>('')
const newListName = ref('')
const newListScope = ref<CampaignScope>('PERSONAL')
const newListTemplateKey = ref<string>('')

const entityLabel = computed(() => CAMPAIGN_ENTITY_LABELS[props.entityType])
const unitLabel = computed(() => CAMPAIGN_ENTITY_UNITS[props.entityType])

const manageableActiveLists = computed(() =>
  activeLists.value.filter((item) => item.can_manage && item.status === 'ACTIVE'),
)

const matchingTemplates = computed(() =>
  templates.value.filter((tpl) => tpl.entity_type === props.entityType),
)

const scopeOptions = computed(() => {
  const opts: { value: CampaignScope; label: string }[] = [
    { value: 'PERSONAL', label: '仅自己可见' },
  ]
  if (canManageTeamLists.value) {
    opts.push({ value: 'TEAM', label: '当前团队共享' })
  }
  return opts
})

const templateSelectOptions = computed(() => [
  ...matchingTemplates.value.map((tpl) => ({
    value: tpl.template_key,
    label: `模板：${tpl.name}（${tpl.columns.map((c) => c.name).join(' / ')}）`,
  })),
  { value: '__BLANK__', label: '空白清单（暂不预设专属列）' },
])

const isCreateNewSelected = computed(() => selectedOption.value === CREATE_NEW_OPTION)

let loadReqSeq = 0

const canSubmit = computed(() => {
  if (loading.value || submitting.value || props.entityIds.length === 0) return false
  if (isCreateNewSelected.value) {
    return newListName.value.trim().length > 0
  }
  return selectedOption.value !== ''
})

async function loadOptions(): Promise<void> {
  const seq = ++loadReqSeq
  loading.value = true
  selectedOption.value = ''
  try {
    const [collection, tplList] = await Promise.all([
      campaignListApi.list({ status: 'ACTIVE', entity_type: props.entityType }),
      campaignListApi.listTemplates(),
    ])
    if (seq !== loadReqSeq) return
    activeLists.value = collection.items
    canManageTeamLists.value = collection.can_manage_team_lists
    templates.value = tplList

    const manageable = collection.items.filter((item) => item.can_manage && item.status === 'ACTIVE')
    if (manageable.length > 0 && manageable[0]) {
      selectedOption.value = manageable[0].public_id
    } else {
      selectedOption.value = CREATE_NEW_OPTION
    }
    const defaultTpl = tplList.find((tpl) => tpl.entity_type === props.entityType)
    newListTemplateKey.value = defaultTpl ? defaultTpl.template_key : '__BLANK__'
    newListScope.value = collection.can_manage_team_lists ? 'TEAM' : 'PERSONAL'
    newListName.value = ''
  } catch (error) {
    if (seq !== loadReqSeq) return
    handleApiError(error, '加载专题清单列表')
  } finally {
    if (seq === loadReqSeq) loading.value = false
  }
}
watch(
  () => [props.open, props.entityType] as const,
  ([isOpen]) => {
    if (isOpen) {
      void loadOptions()
    }
  },
)

async function handleSubmit(): Promise<void> {
  if (!canSubmit.value) return
  submitting.value = true
  try {
    if (isCreateNewSelected.value) {
      const tplKey =
        newListTemplateKey.value && newListTemplateKey.value !== '__BLANK__'
          ? newListTemplateKey.value
          : null
      const created = await campaignListApi.create({
        name: newListName.value.trim(),
        entity_type: props.entityType,
        scope: newListScope.value,
        template_key: tplKey,
        initial_entity_ids: [...props.entityIds],
      })
      const result: CampaignBatchAddResponse = created.initial_add_result ?? {
        campaign_list_id: created.public_id,
        campaign_list_name: created.name,
        entity_type: created.entity_type,
        total_requested: props.entityIds.length,
        added_count: created.visible_item_count,
        skipped_count: 0,
        rejected_count: 0,
        visible_item_count: created.visible_item_count,
        results: [],
      }
      toast.success(`已新建并加入${formatCampaignBatchReceipt(result)}`)
      emit('added', result)
      emit('update:open', false)
      return
    }

    const res = await campaignListApi.batchAddItems(selectedOption.value, [...props.entityIds])
    if (res.added_count > 0) {
      toast.success(formatCampaignBatchReceipt(res))
    } else {
      toast.info(formatCampaignBatchReceipt(res))
    }
    emit('added', res)
    emit('update:open', false)
  } catch (error) {
    handleApiError(error, '加入专题清单')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <Dialog :open="open" @update:open="emit('update:open', $event)">
    <DialogContent size="lg" v-bind="elevated ? { elevated: true } : {}" data-testid="add-to-campaign-dialog">
      <DialogHeader>
        <DialogTitle>加入或新建专题作战清单</DialogTitle>
        <DialogDescription>
          每张专题清单绑定 1 种业务对象（与当前列表勾选自动匹配）
        </DialogDescription>
      </DialogHeader>

      <div class="space-y-4">
        <!-- 3 种对象卡片，自动锁定匹配项 -->
        <div class="grid grid-cols-1 gap-space-3 sm:grid-cols-3">
          <div
            v-for="et in ENTITY_CARDS"
            :key="et"
            class="rounded-xl border px-space-3 py-space-3 transition-colors"
            :class="
              et === entityType
                ? 'border-brand bg-brand/5'
                : 'border-hairline bg-muted/30 opacity-60'
            "
            :data-testid="`campaign-entity-card-${et}`"
          >
            <div class="text-control-sm font-semibold" :class="et === entityType ? 'text-brand' : 'text-foreground'">
              {{ CAMPAIGN_ENTITY_LABELS[et] }}清单{{ et === entityType ? ' · 当前匹配' : '' }}
            </div>
            <div class="mt-space-1 text-caption text-muted-foreground">
              {{ CAMPAIGN_ENTITY_DESCRIPTIONS[et] }}
            </div>
          </div>
        </div>

        <!-- 进行中清单选择 -->
        <div class="space-y-2">
          <div class="text-control-sm font-medium text-foreground">
            选择要加入的进行中「{{ entityLabel }}清单」（已选 {{ entityIds.length }} {{ unitLabel }}将自动去重）
          </div>

          <div v-if="loading" class="flex items-center justify-center gap-space-2 rounded-xl border border-hairline py-space-8 text-caption text-muted-foreground">
            <Loader2 class="size-4 animate-spin" aria-hidden="true" />
            正在加载匹配的进行中清单…
          </div>

          <div v-else class="max-h-72 space-y-2 overflow-y-auto pr-space-1">
            <button
              v-for="item in manageableActiveLists"
              :key="item.public_id"
              type="button"
              class="flex w-full items-center gap-space-3 rounded-xl border px-space-4 py-space-3 text-left transition-colors"
              :class="
                selectedOption === item.public_id
                  ? 'border-brand bg-brand/5'
                  : 'border-hairline bg-card hover:border-border hover:bg-muted/30'
              "
              :data-testid="`campaign-select-option-${item.public_id}`"
              @click="selectedOption = item.public_id"
            >
              <span
                class="flex size-4 shrink-0 items-center justify-center rounded-full border"
                :class="selectedOption === item.public_id ? 'border-brand' : 'border-border'"
              >
                <span
                  v-if="selectedOption === item.public_id"
                  class="size-2 rounded-full bg-brand"
                />
              </span>
              <div class="min-w-0 flex-1">
                <div class="truncate text-control-sm font-semibold text-foreground">
                  {{ item.name }}
                </div>
                <div class="mt-space-1 truncate text-caption text-muted-foreground">
                  {{ item.visible_item_count }} {{ unitLabel }}{{ entityLabel }} · 专属列：{{ formatCampaignColumnsPreview(item) }}
                </div>
              </div>
              <span
                class="tone-surface shrink-0 rounded-pill px-space-2 py-space-1 text-caption font-medium"
                :data-tone="item.scope === 'TEAM' ? 'info' : 'neutral'"
              >
                {{ item.scope_label }}
              </span>
            </button>

            <!-- 顺手新建一张 -->
            <button
              type="button"
              class="flex w-full items-center gap-space-3 rounded-xl border px-space-4 py-space-3 text-left transition-colors"
              :class="
                isCreateNewSelected
                  ? 'border-brand bg-brand/5'
                  : 'border-hairline bg-card hover:border-border hover:bg-muted/30'
              "
              data-testid="campaign-select-create-new"
              @click="selectedOption = CREATE_NEW_OPTION"
            >
              <span
                class="flex size-4 shrink-0 items-center justify-center rounded-full border"
                :class="isCreateNewSelected ? 'border-brand' : 'border-border'"
              >
                <span v-if="isCreateNewSelected" class="size-2 rounded-full bg-brand" />
              </span>
              <div class="min-w-0 flex-1">
                <div class="flex items-center gap-space-1 text-control-sm font-semibold text-brand">
                  <Plus class="size-3.5 shrink-0" aria-hidden="true" />
                  新建一张{{ entityLabel }}专题清单（可选模板或自定义最多 5 个专属列）
                </div>
                <div class="mt-space-1 text-caption text-muted-foreground">
                  支持字段类型：单选进度、短文本卡点/备注、协作负责人；不污染{{ entityLabel }}主档案
                </div>
              </div>
            </button>

            <!-- 顺手新建内联配置表单 -->
            <div
              v-if="isCreateNewSelected"
              class="space-y-3 rounded-xl border border-brand/25 bg-card p-space-4"
              data-testid="campaign-inline-create-form"
            >
              <InputField
                id="quick-campaign-name"
                v-model="newListName"
                label="新专题清单名称"
                required
                :maxlength="120"
                :placeholder="`例如：Q2 ${entityLabel}专项攻坚`"
              />
              <div class="grid grid-cols-1 gap-space-3 sm:grid-cols-2">
                <SelectField
                  id="quick-campaign-scope"
                  v-model="newListScope"
                  label="可见范围"
                  :options="scopeOptions"
                />
                <SelectField
                  id="quick-campaign-template"
                  v-model="newListTemplateKey"
                  label="专属列模板"
                  :options="templateSelectOptions"
                />
              </div>
            </div>
          </div>
        </div>

        <!-- 权限保护提示 -->
        <div class="flex items-start gap-space-2 rounded-xl border border-hairline bg-muted/50 px-space-3 py-space-2 text-caption text-muted-foreground">
          <ShieldCheck class="mt-0.5 size-4 shrink-0 text-brand" aria-hidden="true" />
          <span>
            权限保护：拉进清单后，团队成员在清单里仍然只看到自己权限范围内的线索、客户或商机，绝不借清单越权看数据。
          </span>
        </div>
      </div>

      <DialogFooter class="flex flex-row items-center justify-between gap-space-3 border-t border-hairline pt-space-4">
        <span class="text-caption text-muted-foreground">
          已选 {{ entityIds.length }} {{ unitLabel }}{{ entityLabel }} · 不修改主档案
        </span>
        <div class="flex items-center gap-space-2">
          <Button variant="outline" type="button" @click="emit('update:open', false)">
            取消
          </Button>
          <Button
            type="button"
            :disabled="!canSubmit"
            :loading="submitting"
            data-testid="confirm-add-to-campaign-btn"
            @click="handleSubmit"
          >
            {{ isCreateNewSelected ? `新建并加入（${entityIds.length} ${unitLabel}）` : `确认加入（${entityIds.length} ${unitLabel}）` }}
          </Button>
        </div>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

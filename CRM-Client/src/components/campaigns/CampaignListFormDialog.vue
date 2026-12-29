<script setup lang="ts">
/**
 * CampaignListFormDialog - 新建专题清单 / 编辑专属列设置弹窗（CRM-320）
 * 严格受控 3 类专属列（单选选项 / 短文本 / 团队成员），最多 5 列。
 */
import { computed, ref, watch } from 'vue'
import { Plus, Trash2 } from 'lucide-vue-next'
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
  CampaignColumnInput,
  CampaignColumnType,
  CampaignEntityType,
  CampaignList,
  CampaignOptionTone,
  CampaignScope,
  CampaignTemplate,
} from '@/schemas/campaignList'
import { handleApiError } from '@/utils/errorHandler'
import {
  CAMPAIGN_COLUMN_TYPE_LABELS,
  CAMPAIGN_ENTITY_DESCRIPTIONS,
  CAMPAIGN_ENTITY_LABELS,
  CAMPAIGN_TONE_OPTIONS,
  normalizeCampaignTone,
} from './campaignUtils'

interface DraftOption {
  label: string
  tone: CampaignOptionTone
}

interface DraftColumn {
  localId: string
  column_key: string | null
  name: string
  field_type: CampaignColumnType
  options: DraftOption[]
  summary_mode: string | null
}

interface Props {
  open: boolean
  mode: 'create' | 'edit'
  campaignList?: CampaignList | null
  allowedEntityTypes: readonly CampaignEntityType[]
  canManageTeamLists: boolean
  templates: readonly CampaignTemplate[]
}

const props = withDefaults(defineProps<Props>(), {
  campaignList: null,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  saved: [list: CampaignList]
}>()

const MAX_COLUMNS = 5
let localSeq = 0

const name = ref('')
const description = ref('')
const entityType = ref<CampaignEntityType>('CUSTOMER')
const scope = ref<CampaignScope>('PERSONAL')
const selectedTemplateKey = ref<string>('')
const draftColumns = ref<DraftColumn[]>([])
const submitting = ref(false)
const formError = ref<string | null>(null)

const isEdit = computed(() => props.mode === 'edit' && props.campaignList !== null)

const matchingTemplates = computed(() =>
  props.templates.filter((tpl) => tpl.entity_type === entityType.value),
)

const scopeOptions = computed(() => {
  const opts: { value: CampaignScope; label: string }[] = [
    { value: 'PERSONAL', label: '仅自己可见' },
  ]
  if (props.canManageTeamLists || (isEdit.value && props.campaignList?.scope === 'TEAM')) {
    opts.push({ value: 'TEAM', label: '当前团队共享' })
  }
  return opts
})

const columnTypeOptions: { value: CampaignColumnType; label: string }[] = [
  { value: 'SINGLE_SELECT', label: CAMPAIGN_COLUMN_TYPE_LABELS.SINGLE_SELECT },
  { value: 'SHORT_TEXT', label: CAMPAIGN_COLUMN_TYPE_LABELS.SHORT_TEXT },
  { value: 'TEAM_MEMBER', label: CAMPAIGN_COLUMN_TYPE_LABELS.TEAM_MEMBER },
]

function nextLocalId(): string {
  localSeq += 1
  return `col-draft-${localSeq}`
}

function applyTemplate(tpl: CampaignTemplate): void {
  selectedTemplateKey.value = tpl.template_key
  draftColumns.value = tpl.columns.map((col) => ({
    localId: nextLocalId(),
    column_key: col.column_key ?? null,
    name: col.name,
    field_type: col.field_type,
    summary_mode: col.summary_mode ?? null,
    options: (col.options ?? []).map((opt) => ({
      label: opt.label,
      tone: normalizeCampaignTone(opt.tone),
    })),
  }))
}

function clearTemplate(): void {
  selectedTemplateKey.value = ''
  draftColumns.value = []
}

function initForm(): void {
  formError.value = null
  if (isEdit.value && props.campaignList) {
    const list = props.campaignList
    name.value = list.name
    description.value = list.description ?? ''
    entityType.value = list.entity_type
    scope.value = list.scope
    selectedTemplateKey.value = list.template_key ?? ''
    draftColumns.value = list.columns.map((col) => ({
      localId: nextLocalId(),
      column_key: col.column_key,
      name: col.name,
      field_type: col.field_type,
      summary_mode: col.summary_mode ?? null,
      options: col.options.map((opt) => ({
        label: opt.label,
        tone: normalizeCampaignTone(opt.tone),
      })),
    }))
    return
  }

  name.value = ''
  description.value = ''
  entityType.value = props.allowedEntityTypes[0] ?? 'CUSTOMER'
  scope.value = props.canManageTeamLists ? 'TEAM' : 'PERSONAL'
  const firstTpl = props.templates.find((tpl) => tpl.entity_type === entityType.value)
  if (firstTpl) {
    applyTemplate(firstTpl)
  } else {
    clearTemplate()
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) initForm()
  },
)

function handleSelectEntityType(et: CampaignEntityType): void {
  if (isEdit.value) return
  entityType.value = et
  const tpl = props.templates.find((item) => item.entity_type === et)
  if (tpl) {
    applyTemplate(tpl)
  } else {
    clearTemplate()
  }
}

function addColumn(): void {
  if (draftColumns.value.length >= MAX_COLUMNS) return
  draftColumns.value.push({
    localId: nextLocalId(),
    column_key: null,
    name: '',
    field_type: 'SINGLE_SELECT',
    summary_mode: null,
    options: [
      { label: '未开始', tone: 'neutral' },
      { label: '推进中', tone: 'info' },
      { label: '已完成', tone: 'success' },
    ],
  })
}

function removeColumn(localId: string): void {
  draftColumns.value = draftColumns.value.filter((col) => col.localId !== localId)
}

function handleColumnTypeChange(col: DraftColumn, nextType: string): void {
  const typed = nextType as CampaignColumnType
  if (col.field_type !== typed) {
    col.column_key = null
  }
  col.field_type = typed
  if (typed === 'SINGLE_SELECT' && col.options.length === 0) {
    col.options = [
      { label: '未开始', tone: 'neutral' },
      { label: '进行中', tone: 'info' },
      { label: '已完成', tone: 'success' },
    ]
  }
}
function addOption(col: DraftColumn): void {
  if (col.options.length >= 20) return
  col.options.push({ label: '', tone: 'neutral' })
}

function removeOption(col: DraftColumn, index: number): void {
  if (col.options.length <= 1) return
  col.options.splice(index, 1)
}

function buildColumnsPayload(): CampaignColumnInput[] | null {
  const cols: CampaignColumnInput[] = []
  const seenNames = new Set<string>()
  for (const col of draftColumns.value) {
    const colName = col.name.trim()
    if (!colName) {
      formError.value = '请填写所有专属列的名称'
      return null
    }
    if (seenNames.has(colName)) {
      formError.value = `专属列名称「${colName}」重复`
      return null
    }
    seenNames.add(colName)

    if (col.field_type === 'SINGLE_SELECT') {
      const cleanedOpts = col.options
        .map((opt) => ({
          value: opt.label.trim(),
          label: opt.label.trim(),
          tone: opt.tone,
        }))
        .filter((opt) => opt.label.length > 0)
      if (cleanedOpts.length === 0) {
        formError.value = `单选列「${colName}」至少需要 1 个有效选项`
        return null
      }
      const optSet = new Set<string>()
      for (const opt of cleanedOpts) {
        if (optSet.has(opt.value)) {
          formError.value = `单选列「${colName}」存在重复选项「${opt.label}」`
          return null
        }
        optSet.add(opt.value)
      }
      cols.push({
        column_key: col.column_key,
        name: colName,
        field_type: col.field_type,
        options: cleanedOpts,
        summary_mode: col.summary_mode,
      })
    } else {
      cols.push({
        column_key: col.column_key,
        name: colName,
        field_type: col.field_type,
        options: null,
        summary_mode: col.summary_mode,
      })
    }
  }
  return cols
}

async function handleSubmit(): Promise<void> {
  formError.value = null
  const trimmedName = name.value.trim()
  if (!trimmedName) {
    formError.value = '请输入专题清单名称'
    return
  }
  const columnsPayload = buildColumnsPayload()
  if (columnsPayload === null) return

  submitting.value = true
  try {
    if (isEdit.value && props.campaignList) {
      const updated = await campaignListApi.update(props.campaignList.public_id, {
        name: trimmedName,
        description: description.value.trim() || null,
        scope: scope.value,
        columns: columnsPayload,
      })
      toast.success('专题清单配置已保存')
      emit('saved', updated)
      emit('update:open', false)
    } else {
      const created = await campaignListApi.create({
        name: trimmedName,
        description: description.value.trim() || null,
        entity_type: entityType.value,
        scope: scope.value,
        template_key: selectedTemplateKey.value || null,
        columns: columnsPayload,
      })
      toast.success(`已创建专题清单「${created.name}」`)
      emit('saved', created)
      emit('update:open', false)
    }
  } catch (error) {
    handleApiError(error, isEdit.value ? '更新专题清单' : '创建专题清单')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <Dialog :open="open" @update:open="emit('update:open', $event)">
    <DialogContent size="lg" data-testid="campaign-list-form-dialog">
      <DialogHeader>
        <DialogTitle>{{ isEdit ? '专题清单与专属列设置' : '新建专题作战清单' }}</DialogTitle>
        <DialogDescription>
          专属列仅保存在当前清单，绝不改动线索、客户或商机主档案结构（最多 5 列）。
        </DialogDescription>
      </DialogHeader>

      <div class="max-h-[65vh] space-y-4 overflow-y-auto pr-space-1">
        <!-- 绑定对象类型（仅新建时可选） -->
        <div v-if="!isEdit" class="space-y-2">
          <div class="text-control-sm font-medium text-foreground">绑定业务对象（三选一）</div>
          <div class="grid grid-cols-1 gap-space-2 sm:grid-cols-3">
            <button
              v-for="et in allowedEntityTypes"
              :key="et"
              type="button"
              class="rounded-xl border px-space-3 py-space-3 text-left transition-colors"
              :class="
                entityType === et
                  ? 'border-brand bg-brand/5'
                  : 'border-hairline bg-card hover:border-border'
              "
              :data-testid="`form-entity-type-${et}`"
              @click="handleSelectEntityType(et)"
            >
              <div class="text-control-sm font-semibold" :class="entityType === et ? 'text-brand' : 'text-foreground'">
                {{ CAMPAIGN_ENTITY_LABELS[et] }}清单
              </div>
              <div class="mt-space-1 text-caption text-muted-foreground">
                {{ CAMPAIGN_ENTITY_DESCRIPTIONS[et] }}
              </div>
            </button>
          </div>
        </div>

        <div class="grid grid-cols-1 gap-space-3 sm:grid-cols-2">
          <InputField
            id="campaign-form-name"
            v-model="name"
            label="专题清单名称"
            required
            :maxlength="120"
            placeholder="例如：Q2 老客户续费攻坚"
          />
          <SelectField
            id="campaign-form-scope"
            v-model="scope"
            label="可见范围"
            :options="scopeOptions"
          />
        </div>

        <!-- 快捷模板（仅新建） -->
        <div v-if="!isEdit && matchingTemplates.length > 0" class="space-y-2">
          <div class="text-control-sm font-medium text-foreground">快捷套用场景模板</div>
          <div class="flex flex-wrap gap-space-2">
            <button
              v-for="tpl in matchingTemplates"
              :key="tpl.template_key"
              type="button"
              class="rounded-pill border px-space-3 py-space-1 text-caption font-medium transition-colors"
              :class="
                selectedTemplateKey === tpl.template_key
                  ? 'border-brand bg-brand/10 text-brand'
                  : 'border-border bg-card text-foreground hover:bg-muted/50'
              "
              @click="applyTemplate(tpl)"
            >
              {{ tpl.name }}
            </button>
            <button
              type="button"
              class="rounded-pill border px-space-3 py-space-1 text-caption font-medium transition-colors"
              :class="
                selectedTemplateKey === ''
                  ? 'border-brand bg-brand/10 text-brand'
                  : 'border-border bg-card text-muted-foreground hover:bg-muted/50'
              "
              @click="clearTemplate"
            >
              自定义空白列
            </button>
          </div>
        </div>

        <!-- 专属列编辑器 -->
        <div class="space-y-3">
          <div class="flex items-center justify-between gap-space-2">
            <div>
              <div class="text-control-sm font-semibold text-foreground">
                本清单专属列（{{ draftColumns.length }}/{{ MAX_COLUMNS }}）
              </div>
              <div class="text-caption text-muted-foreground">
                仅支持单选选项、短文本、团队成员三种轻量协作列
              </div>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              :disabled="draftColumns.length >= MAX_COLUMNS"
              data-testid="add-custom-column-btn"
              @click="addColumn"
            >
              <Plus class="size-3.5" aria-hidden="true" />
              新增专属列
            </Button>
          </div>

          <div
            v-if="draftColumns.length === 0"
            class="rounded-xl border border-dashed border-border bg-muted/30 px-space-4 py-space-6 text-center text-caption text-muted-foreground"
          >
            暂未配置专属列，可点击右上角「新增专属列」添加。
          </div>

          <div
            v-for="(col, colIdx) in draftColumns"
            :key="col.localId"
            class="space-y-3 rounded-xl border border-hairline bg-card p-space-4"
            :data-testid="`custom-column-editor-${colIdx}`"
          >
            <div class="flex items-start gap-space-3">
              <div class="grid min-w-0 flex-1 grid-cols-1 gap-space-3 sm:grid-cols-2">
                <InputField
                  :id="`col-name-${col.localId}`"
                  v-model="col.name"
                  :label="`专属列 ${colIdx + 1} 名称`"
                  required
                  :maxlength="60"
                  placeholder="例如：攻坚进度 / 本周卡点 / 介入高管"
                />
                <SelectField
                  :id="`col-type-${col.localId}`"
                  :model-value="col.field_type"
                  label="字段类型"
                  :options="columnTypeOptions"
                  @update:model-value="(val) => handleColumnTypeChange(col, String(val))"
                />
              </div>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                class="mt-6 shrink-0 text-muted-foreground hover:text-tone-danger"
                aria-label="删除专属列"
                @click="removeColumn(col.localId)"
              >
                <Trash2 class="size-4" aria-hidden="true" />
              </Button>
            </div>

            <!-- 单选选项编辑区 -->
            <div v-if="col.field_type === 'SINGLE_SELECT'" class="space-y-2 rounded-lg bg-muted/40 p-space-3">
              <div class="flex items-center justify-between">
                <span class="text-caption font-medium text-foreground">单选选项（可配置状态色）</span>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  :disabled="col.options.length >= 20"
                  @click="addOption(col)"
                >
                  <Plus class="size-3.5" aria-hidden="true" />
                  添加选项
                </Button>
              </div>
              <div class="space-y-2">
                <div
                  v-for="(opt, optIdx) in col.options"
                  :key="`${col.localId}-opt-${optIdx}`"
                  class="flex items-center gap-space-2"
                >
                  <div class="min-w-0 flex-1">
                    <InputField
                      :id="`opt-label-${col.localId}-${optIdx}`"
                      v-model="opt.label"
                      placeholder="选项名称"
                      :maxlength="60"
                    />
                  </div>
                  <div class="w-28 shrink-0">
                    <SelectField
                      :id="`opt-tone-${col.localId}-${optIdx}`"
                      v-model="opt.tone"
                      :options="CAMPAIGN_TONE_OPTIONS"
                    />
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    class="shrink-0 text-muted-foreground hover:text-tone-danger"
                    :disabled="col.options.length <= 1"
                    aria-label="删除选项"
                    @click="removeOption(col, optIdx)"
                  >
                    <Trash2 class="size-3.5" aria-hidden="true" />
                  </Button>
                </div>
              </div>
            </div>
          </div>
        </div>

        <p v-if="formError" class="m-0 text-caption font-medium text-tone-danger">
          {{ formError }}
        </p>
      </div>

      <DialogFooter class="border-t border-hairline pt-space-4">
        <Button variant="outline" type="button" @click="emit('update:open', false)">
          取消
        </Button>
        <Button
          type="button"
          :loading="submitting"
          data-testid="save-campaign-list-btn"
          @click="handleSubmit"
        >
          {{ isEdit ? '保存设置' : '创建专题清单' }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

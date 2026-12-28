<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import { ArrowLeft, Info, Play, Save, Send } from 'lucide-vue-next'
import automationApi from '@/api/automation'
import type {
  AutomationCatalog,
  AutomationConfig,
  AutomationDetail,
  AutomationRecipients,
  AutomationStepConfig,
  AutomationTemplate,
} from '@/schemas/automation'
import AutomationActionRiskList from '@/components/automation/AutomationActionRiskList.vue'
import AutomationConditionList from '@/components/automation/AutomationConditionList.vue'
import AutomationRecipientPicker from '@/components/automation/AutomationRecipientPicker.vue'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import {
  CheckboxField,
  CopyableText,
  ErrorState,
  FieldHelpTip,
  FormErrorSummary,
  InputField,
  LoadingSkeleton,
  SelectField,
  TableToolbarButton,
  TextareaField,
} from '@/components/crmwolf'
import { usePageTitle } from '@/composables/usePageTitle'
import { useRouteLeaveGuard } from '@/composables/useRouteLeaveGuard'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { getSettingsNavigationItem } from '@/settingsNavigation'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import { handleApiError } from '@/utils/errorHandler'
import SettingsContent from '@/views/settings/SettingsContent.vue'

interface EditorValidationItem {
  field: string
  label: string
  message: string
  targetId?: string
}

usePageTitle()

const route = useRoute()
const router = useRouter()
const teamStore = useTeamStore()
const permissionStore = usePermissionStore()
const { canAccess, permissionsPending, permissionsUnavailable } = useSettingsAccess()
const settingsItem = getSettingsNavigationItem('automation')
const automationPublicId = computed(() => {
  const param = route.params['id']
  return typeof param === 'string' && param.length > 0 ? param : null
})
const isEditMode = computed(() => automationPublicId.value !== null)

const hasPermission = computed(() => {
  if (!settingsItem || !canAccess(settingsItem)) return false
  return isEditMode.value
    ? permissionStore.hasPermission('automation:edit')
    : permissionStore.hasPermission('automation:create')
})
const canPublish = computed(() => permissionStore.hasPermission('automation:publish'))
const retryingPermissions = computed(() => permissionStore.loadState === 'loading')

const retryPermissions = async (): Promise<void> => {
  await teamStore.retryPermissionSync()
}

const loading = ref(false)
const saving = ref(false)
const savingAction = ref<'draft' | 'publish' | 'dry-run' | null>(null)
const submitAttempted = ref(false)
const loadError = ref<FeedbackError | null>(null)
const catalog = ref<AutomationCatalog | null>(null)
const recipientsData = ref<AutomationRecipients | null>(null)
const existingDetail = ref<AutomationDetail | null>(null)

const name = ref('')
const templateKey = ref('opportunity_stage_stagnant')
const config = ref<AutomationConfig>({
  schema_version: 1,
  object_type: 'opportunity',
  trigger: { kind: 'schedule', frequency: 'daily', time: '09:00' },
  conditions: [],
  steps: [],
  recipients: ['owner'],
  confirmers: [],
  allowed_writes: [],
})
const initialSnapshot = ref('')

const currentSnapshot = computed(() =>
  JSON.stringify({ name: name.value, templateKey: templateKey.value, config: config.value }),
)

const isDirty = computed(() => initialSnapshot.value !== '' && currentSnapshot.value !== initialSnapshot.value)

const { allowNextNavigation } = useRouteLeaveGuard({
  isDirty: () => isDirty.value,
  isSubmitting: () => saving.value,
})
const selectedObjectCatalog = computed(() =>
  catalog.value?.objects.find((obj) => obj.object_type === config.value.object_type) ?? null,
)

const objectOptions = computed(() =>
  (catalog.value?.objects ?? []).map((o) => ({ value: o.object_type, label: o.label })),
)

const timeOptions = computed(() =>
  (catalog.value?.schedule_times ?? ['09:00']).map((t) => ({ value: t, label: t })),
)

const weekdayOptions = computed(() =>
  (catalog.value?.weekdays ?? []).map((w) => ({ value: String(w.value), label: w.label })),
)

const eventOptions = computed(() =>
  (catalog.value?.events ?? []).map((e) => ({ value: e.key, label: e.label })),
)

const previewSentence = computed(() => {
  const objLabel = selectedObjectCatalog.value?.label ?? config.value.object_type
  const trig = config.value.trigger
  let trigText = '当手动触发运行时'
  if (trig.kind === 'schedule') {
    if (trig.frequency === 'weekly') {
      const dayLabel = catalog.value?.weekdays.find((w) => w.value === (trig.weekday ?? 0))?.label ?? '周一'
      trigText = `每${dayLabel} ${trig.time ?? '09:00'}`
    } else {
      trigText = `每天 ${trig.time ?? '09:00'}`
    }
  } else if (trig.kind === 'event') {
    const names = (trig.event_types ?? []).map(
      (k) => catalog.value?.events.find((e) => e.key === k)?.label ?? k,
    )
    trigText = `当发生「${names.join(' / ') || 'CRM 事件'}」时`
  }
  const hasAgent = config.value.steps.some((s) => s.kind === 'agent')
  const writeNames = config.value.allowed_writes.map(
    (w) => catalog.value?.actions.confirm.find((a) => a.key === w)?.label ?? w,
  )
  const writePart = writeNames.length > 0 ? `，并在人工确认后执行「${writeNames.join('、')}」` : ''
  return `${trigText}，检查${objLabel}并${hasAgent ? '由只读 Agent 分析、发送飞书通知' : '发送飞书通知'}${writePart}。`
})

const validationItems = computed<EditorValidationItem[]>(() => {
  const errs: EditorValidationItem[] = []
  if (name.value.trim().length === 0) {
    errs.push({ field: 'name', label: '自动化名称', message: '请填写自动化名称', targetId: 'automation-name' })
  }
  if (config.value.recipients.length === 0) {
    errs.push({ field: 'recipients', label: '通知接收人', message: '请至少选择一位通知接收人', targetId: 'automation-recipients' })
  }
  if (config.value.allowed_writes.length > 0 && config.value.confirmers.length === 0) {
    errs.push({ field: 'confirmers', label: '写入确认人', message: '已勾选需要确认的写入动作，请配置至少一位确认人', targetId: 'automation-confirmers' })
  }
  config.value.steps.forEach((step, idx) => {
    if (step.kind === 'agent') {
      if ((step.goal ?? '').trim() === '') {
        errs.push({
          field: `step-${idx}-goal`,
          label: `步骤「${step.title || idx + 1}」目标说明`,
          message: '目标说明不能为空',
          targetId: `automation-step-goal-${idx}`,
        })
      }
      if (!step.tools || step.tools.length === 0) {
        errs.push({
          field: `step-${idx}-tools`,
          label: `步骤「${step.title || idx + 1}」只读工具`,
          message: '请至少选择一个只读工具',
        })
      }
    }
  })
  return errs
})

const visibleValidationItems = computed<EditorValidationItem[]>(() =>
  submitAttempted.value ? validationItems.value : [],
)

const fieldErrorMap = computed<Record<string, string>>(() => {
  const map: Record<string, string> = {}
  for (const item of visibleValidationItems.value) {
    if (!(item.field in map)) map[item.field] = item.message
  }
  return map
})
const loadInitialData = async (): Promise<void> => {
  loading.value = true
  loadError.value = null
  try {
    const [cat, recips, templates] = await Promise.all([
      automationApi.catalog(),
      automationApi.recipients(),
      automationApi.templates(),
    ])
    catalog.value = cat
    recipientsData.value = recips

    if (automationPublicId.value !== null && automationPublicId.value !== '') {
      const detail = await automationApi.get(automationPublicId.value)
      existingDetail.value = detail
      name.value = detail.name
      templateKey.value = detail.template_key
      config.value = structuredClone(detail.draft_config)
    } else {
      const requestedKey = typeof route.query['template'] === 'string' ? route.query['template'] : 'opportunity_stage_stagnant'
      const tpl: AutomationTemplate | undefined =
        templates.find((t) => t.key === requestedKey) ?? templates[0]
      if (tpl) {
        templateKey.value = tpl.key
        name.value = tpl.default_name
        config.value = structuredClone(tpl.default_config)
      }
    }
    initialSnapshot.value = currentSnapshot.value
  } catch (err) {
    loadError.value = toFeedbackError(err, '加载自动化配置失败')
  } finally {
    loading.value = false
  }
}

watch(
  [hasPermission, (): number | undefined => teamStore.currentTeam?.id, automationPublicId],
  () => {
    if (hasPermission.value && teamStore.currentTeam?.id !== undefined) {
      void loadInitialData()
    }
  },
  { immediate: true },
)
const toggleStepTool = (step: AutomationStepConfig, toolKey: string, checked: boolean): void => {
  const next = new Set(step.tools ?? [])
  if (checked) next.add(toolKey)
  else next.delete(toolKey)
  step.tools = Array.from(next)
}

const toggleTriggerEvent = (eventKey: string, checked: boolean): void => {
  const next = new Set(config.value.trigger.event_types ?? [])
  if (checked) next.add(eventKey)
  else next.delete(eventKey)
  config.value.trigger.event_types = Array.from(next)
}

const persistDraft = async (): Promise<AutomationDetail | null> => {
  submitAttempted.value = true
  if (validationItems.value.length > 0) {
    toast.error(validationItems.value[0]?.message ?? '请检查配置项')
    return null
  }
  if (existingDetail.value) {
    const updated = await automationApi.update(existingDetail.value.public_id, {
      name: name.value.trim(),
      config: config.value,
      expected_draft_revision: existingDetail.value.draft_revision,
    })
    existingDetail.value = updated
    initialSnapshot.value = currentSnapshot.value
    return updated
  }
  const created = await automationApi.create({
    name: name.value.trim(),
    template_key: templateKey.value,
    config: config.value,
  })
  existingDetail.value = created
  initialSnapshot.value = currentSnapshot.value
  return created
}

const handleSaveDraft = async (): Promise<void> => {
  saving.value = true
  savingAction.value = 'draft'
  try {
    const saved = await persistDraft()
    if (!saved) return
    toast.success('草稿已保存')
    allowNextNavigation()
    void router.push(`/settings/automation/${saved.public_id}`)
  } catch (err) {
    handleApiError(err, '保存草稿失败')
  } finally {
    saving.value = false
    savingAction.value = null
  }
}

const handleSaveAndPublish = async (): Promise<void> => {
  saving.value = true
  savingAction.value = 'publish'
  try {
    const saved = await persistDraft()
    if (!saved) return
    await automationApi.publish(saved.public_id)
    toast.success('已保存并发布')
    allowNextNavigation()
    void router.push(`/settings/automation/${saved.public_id}`)
  } catch (err) {
    handleApiError(err, '发布失败')
  } finally {
    saving.value = false
    savingAction.value = null
  }
}

const handleSaveAndDryRun = async (): Promise<void> => {
  saving.value = true
  savingAction.value = 'dry-run'
  try {
    const saved = await persistDraft()
    if (!saved) return
    const run = await automationApi.dryRun(saved.public_id)
    toast.success('试运行已完成')
    allowNextNavigation()
    void router.push(`/settings/automation/${saved.public_id}/runs/${run.public_id}`)
  } catch (err) {
    handleApiError(err, '试运行失败')
  } finally {
    saving.value = false
    savingAction.value = null
  }
}
</script>

<template>
  <SettingsContent ariaLabel="配置自动化">
    <ErrorState
      v-if="permissionsUnavailable"
      variant="error"
      title="权限信息暂不可用"
      description="暂时无法确认你的自动化权限，请重试权限同步。"
    >
      <template #action>
        <Button type="button" variant="outline" size="sm" :loading="retryingPermissions" @click="retryPermissions">
          重试权限同步
        </Button>
      </template>
    </ErrorState>

    <LoadingSkeleton v-else-if="permissionsPending" :rows="6" />

    <ErrorState
      v-else-if="!hasPermission"
      variant="forbidden"
      title="无权配置自动化"
      description="当前角色缺少新建或编辑自动化的权限。"
    />

    <ErrorState
      v-else-if="loadError"
      :title="loadError.title"
      :description="loadError.description"
    >
      <template #action>
        <Button type="button" variant="outline" size="sm" @click="loadInitialData">
          重新加载
        </Button>
      </template>
    </ErrorState>

    <LoadingSkeleton v-else-if="loading" :rows="6" />

    <template v-else>
      <div class="flex flex-col gap-space-2 md:flex-row md:items-center md:justify-between">
        <div class="flex min-w-0 items-center gap-space-3">
          <TableToolbarButton
            icon-only
            tooltip="返回"
            aria-label="返回"
            @click="router.push(existingDetail ? `/settings/automation/${existingDetail.public_id}` : '/settings/automation')"
          >
            <ArrowLeft class="size-4" aria-hidden="true" />
          </TableToolbarButton>
          <span class="truncate text-body-strong text-foreground">
            {{ isEditMode ? '编辑自动化' : '新建自动化' }}
          </span>
          <CopyableText
            v-if="existingDetail"
            :value="existingDetail.code"
            label="规则编号"
            class="text-caption"
          />
        </div>
      </div>

      <FormErrorSummary :items="visibleValidationItems" />

      <form class="flex flex-col gap-space-4" @submit.prevent="handleSaveDraft">
        <Card class="flex flex-col gap-space-4 p-space-4">
          <div class="flex items-center justify-between gap-space-2">
            <h2 class="text-body-strong text-foreground">1. 基本信息与触发方式</h2>
            <Badge variant="outline" class="font-medium">草稿可随时试运行</Badge>
          </div>

          <div class="grid grid-cols-1 gap-space-4 md:grid-cols-2">
            <InputField
              id="automation-name"
              v-model="name"
              label="自动化名称"
              placeholder="例如：商机阶段停留提醒"
              :error="fieldErrorMap['name'] ?? ''"
              required
            />
            <SelectField
              :model-value="config.object_type"
              :options="objectOptions"
              label="业务对象"
              :disabled="templateKey !== 'scheduled_reminder'"
              @update:model-value="(val) => { config.object_type = String(val); config.conditions = [] }"
            />
          </div>

          <div
            :class="[
              'grid grid-cols-1 gap-space-4',
              config.trigger.kind === 'schedule' && config.trigger.frequency === 'weekly'
                ? 'md:grid-cols-4'
                : 'md:grid-cols-3',
            ]"
          >
            <SelectField
              :model-value="config.trigger.kind"
              label="触发方式"
              :options="[
                { value: 'schedule', label: '定时触发' },
                { value: 'event', label: '业务事件触发' },
                { value: 'manual', label: '仅手动触发' },
              ]"
              @update:model-value="(val) => { config.trigger.kind = val as AutomationConfig['trigger']['kind'] }"
            />

            <template v-if="config.trigger.kind === 'schedule'">
              <SelectField
                :model-value="config.trigger.frequency ?? 'daily'"
                label="执行频率"
                :options="[
                  { value: 'daily', label: '每天' },
                  { value: 'weekly', label: '每周' },
                ]"
                @update:model-value="(val) => { config.trigger.frequency = val as 'daily' | 'weekly' }"
              />
              <SelectField
                v-if="config.trigger.frequency === 'weekly'"
                :model-value="String(config.trigger.weekday ?? 0)"
                :options="weekdayOptions"
                label="每周几"
                @update:model-value="(val) => { config.trigger.weekday = Number(val) }"
              />
              <SelectField
                :model-value="config.trigger.time ?? '09:00'"
                :options="timeOptions"
                label="执行时间"
                @update:model-value="(val) => { config.trigger.time = String(val) }"
              />
            </template>
          </div>

          <div v-if="config.trigger.kind === 'event'" class="flex flex-col gap-space-2">
            <div class="text-caption font-medium text-foreground">监听的业务事件</div>
            <div class="grid grid-cols-1 gap-space-2 sm:grid-cols-2">
              <CheckboxField
                v-for="ev in eventOptions"
                :key="ev.value"
                :model-value="(config.trigger.event_types ?? []).includes(ev.value)"
                :label="ev.label"
                @update:model-value="(val) => toggleTriggerEvent(ev.value, Boolean(val))"
              />
            </div>
          </div>
        </Card>

        <Card class="flex flex-col gap-space-4 p-space-4">
          <div>
            <h2 class="text-body-strong text-foreground">2. 过滤条件</h2>
            <p class="mt-space-1 text-caption text-muted-foreground">所有条件同时满足时才会进入后续步骤。</p>
          </div>
          <AutomationConditionList
            v-model="config.conditions"
            :object-catalog="selectedObjectCatalog"
          />
        </Card>

        <Card class="flex flex-col gap-space-4 p-space-4">
          <div>
            <h2 class="text-body-strong text-foreground">3. 做什么（执行步骤）</h2>
            <p class="mt-space-1 text-caption text-muted-foreground">
              Agent 步骤仅允许调用只读工具查数，并受单次步数和估算成本上限保护。
            </p>
          </div>

          <div
            v-for="(step, idx) in config.steps"
            :key="step.key || idx"
            class="flex flex-col gap-space-4 rounded-lg border border-hairline bg-muted/20 p-space-4"
          >
            <div class="flex flex-wrap items-center justify-between gap-space-2">
              <div class="flex items-center gap-space-2">
                <Badge variant="secondary" class="font-medium tabular-nums">步骤 {{ idx + 1 }}</Badge>
                <span class="text-body font-medium text-foreground">
                  {{ step.kind === 'agent' ? '只读 Agent 分析与起草' : '固定规则飞书通知' }}
                </span>
              </div>
            </div>

            <InputField
              v-model="step.title"
              label="步骤名称"
              placeholder="简要描述这一步做什么"
            />

            <template v-if="step.kind === 'agent'">
              <TextareaField
                :id="`automation-step-goal-${idx}`"
                :model-value="step.goal ?? ''"
                label="目标说明（告诉助手要查什么、起草什么）"
                placeholder="例如：查看该商机近 30 天客户时间线，总结停留原因并起草下一步跟进任务"
                :error="fieldErrorMap[`step-${idx}-goal`] ?? ''"
                required
                @update:model-value="(val) => { step.goal = String(val ?? '') }"
              />

              <div class="flex flex-col gap-space-2">
                <div class="flex items-center gap-space-1 text-caption font-medium text-foreground">
                  <span>允许调用的只读工具</span>
                  <FieldHelpTip label="只读工具说明">
                    Agent 仅可调用勾选的只读工具查数，不会自动修改任何 CRM 业务记录。
                  </FieldHelpTip>
                </div>
                <div class="grid grid-cols-1 gap-space-2 sm:grid-cols-2 md:grid-cols-3">
                  <CheckboxField
                    v-for="tool in catalog?.tools ?? []"
                    :key="tool.key"
                    :model-value="(step.tools ?? []).includes(tool.key)"
                    :label="tool.label"
                    :helper-text="tool.description ?? ''"
                    @update:model-value="(val) => toggleStepTool(step, tool.key, Boolean(val))"
                  />
                </div>
                <p v-if="fieldErrorMap[`step-${idx}-tools`]" class="m-0 text-caption font-medium text-tone-danger" role="alert">
                  {{ fieldErrorMap[`step-${idx}-tools`] }}
                </p>
              </div>

              <div class="grid grid-cols-1 gap-space-4 sm:grid-cols-2">
                <InputField
                  :model-value="step.max_steps ?? 6"
                  type="number"
                  label="单次最大工具步数（1–12）"
                  suffix="步"
                  @update:model-value="(val) => { step.max_steps = Math.max(1, Math.min(12, Number(val) || 6)) }"
                />
                <InputField
                  :model-value="step.cost_limit ?? 0.5"
                  type="number"
                  step="0.1"
                  label="单次成本上限（估算）"
                  suffix="元"
                  @update:model-value="(val) => { step.cost_limit = Math.max(0.05, Number(val) || 0.5) }"
                />
              </div>
            </template>

            <template v-else>
              <TextareaField
                :model-value="step.message_template ?? ''"
                label="飞书提醒文案模板"
                placeholder="例如：{商机名称}在{当前阶段}已停留 {天数} 天，请及时跟进。"
                :helper-text="selectedObjectCatalog?.template_vars?.length ? `可用变量：${selectedObjectCatalog.template_vars.map(v => `{${v}}`).join(' ')}` : ''"
                @update:model-value="(val) => { step.message_template = String(val ?? '') }"
              />
            </template>
          </div>
        </Card>

        <Card class="flex flex-col gap-space-4 p-space-4">
          <div>
            <h2 class="text-body-strong text-foreground">4. 结果给谁与谁来确认</h2>
            <p class="mt-space-1 text-caption text-muted-foreground">通知接收人会收到飞书卡片；若允许写入草稿，需要指定确认人。</p>
          </div>
          <div class="grid grid-cols-1 gap-space-4 md:grid-cols-2">
            <AutomationRecipientPicker
              id="automation-recipients"
              v-model="config.recipients"
              :preset-tokens="catalog?.recipients ?? []"
              :recipients-data="recipientsData"
              label="通知接收人"
              placeholder="选择接收飞书卡片的对象"
              :error="fieldErrorMap['recipients'] ?? ''"
              required
            />
            <AutomationRecipientPicker
              id="automation-confirmers"
              v-model="config.confirmers"
              :preset-tokens="catalog?.recipients ?? []"
              :recipients-data="recipientsData"
              label="写入确认人"
              placeholder="勾选写入动作后必填"
              helper-text="确认时还会再次校验确认人本人对目标客户/联系人的写入权限。"
              :error="fieldErrorMap['confirmers'] ?? ''"
              :required="config.allowed_writes.length > 0"
            />
          </div>
        </Card>

        <Card class="flex flex-col gap-space-4 p-space-4">
          <div>
            <h2 class="text-body-strong text-foreground">5. 动作与风险边界</h2>
            <p class="mt-space-1 text-caption text-muted-foreground">明确区分自动执行、需人确认、首版不允许三类能力。</p>
          </div>
          <AutomationActionRiskList
            v-if="catalog"
            v-model="config.allowed_writes"
            :actions="catalog.actions"
          />
        </Card>

        <Card class="flex flex-col gap-space-3 p-space-4">
          <h2 class="text-body-strong text-foreground">6. 一句话规则预览</h2>
          <p class="rounded-lg bg-muted/40 px-space-4 py-space-3 text-body text-foreground">
            {{ previewSentence }}
          </p>
        </Card>

        <footer class="settings-form-actions flex-wrap items-center justify-between gap-space-3">
          <div class="flex items-center gap-space-2 text-caption text-muted-foreground">
            <Info class="size-4 shrink-0" aria-hidden="true" />
            <span>保存草稿不会影响当前已发布版本；点击「发布」后才会按新规则生效。</span>
          </div>
          <div class="flex flex-wrap items-center gap-space-2">
            <Button
              type="button"
              variant="outline"
              :disabled="saving"
              @click="router.push(existingDetail ? `/settings/automation/${existingDetail.public_id}` : '/settings/automation')"
            >
              取消
            </Button>
            <Button
              type="button"
              variant="outline"
              :loading="savingAction === 'dry-run'"
              :disabled="saving"
              @click="handleSaveAndDryRun"
            >
              <Play class="size-3.5" aria-hidden="true" />
              保存并试运行
            </Button>
            <Button
              type="submit"
              :variant="canPublish ? 'outline' : 'default'"
              :loading="savingAction === 'draft'"
              :disabled="saving"
            >
              <Save class="size-3.5" aria-hidden="true" />
              保存为草稿
            </Button>
            <Button
              v-if="canPublish"
              type="button"
              :loading="savingAction === 'publish'"
              :disabled="saving"
              @click="handleSaveAndPublish"
            >
              <Send class="size-3.5" aria-hidden="true" />
              发布
            </Button>
          </div>
        </footer>
      </form>
    </template>
  </SettingsContent>
</template>

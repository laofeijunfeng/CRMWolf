<!-- CRM-Client/src/components/ApprovalFlowAIDialog.vue -->

<template>
  <Dialog v-model:open="visible">
    <DialogContent size="xl" class="dialog-content">
      <DialogHeader>
        <DialogTitle>AI 智能创建审批流程</DialogTitle>
        <DialogDescription>
          根据自然语言生成审批流程和节点配置，确认后保存为系统审批流程
        </DialogDescription>
      </DialogHeader>

      <div v-if="stage === 'input'" class="input-stage">
        <div class="input-hint" role="note">
          <Info class="hint-icon" aria-hidden="true" />
          <span>请用自然语言描述审批流程，AI 会自动生成节点配置</span>
        </div>

        <TextareaField
          v-model="inputText"
          :rows="5"
          placeholder="例如：创建商机审批流程，销售总监审批"
          :disabled="isParsing"
          aria-label="输入审批流程描述"
          control-class="input-textarea"
          @keydown.ctrl.enter="handleParse"
        />

        <div class="input-tip">按 Ctrl+Enter 快速生成</div>

        <div class="input-actions">
          <Button
            variant="outline"
            class="dialog-button"
            aria-label="取消创建"
            @click="handleClose"
          >
            取消
          </Button>
          <Button
            variant="default"
            class="dialog-button"
            :disabled="!inputText.trim() || isParsing"
            aria-label="生成审批流程配置"
            @click="handleParse"
          >
            <WandSparkles v-if="!isParsing" class="w-4 h-4 mr-2" aria-hidden="true" />
            <Loader2 v-else class="w-4 h-4 mr-2 animate-spin" aria-hidden="true" />
            AI 生成配置
          </Button>
        </div>
      </div>

      <div v-if="stage === 'parsing'" class="parse-stage" role="status" aria-live="polite">
        <div class="progress-section">
          <Progress :model-value="progressPercentage" class="progress-bar" />
          <div class="progress-stage">
            <span>{{ progressStageLabel }}</span>
            <span v-if="estimatedSeconds">预计 {{ estimatedSeconds }} 秒</span>
          </div>
        </div>

        <div class="status-message">
          <Loader2 class="w-5 h-5 animate-spin status-icon" aria-hidden="true" />
          <span>{{ statusMessage }}</span>
        </div>

        <div v-if="thinkingContent" class="thinking-section">
          <div class="thinking-header">
            <MessagesSquare class="w-4 h-4" aria-hidden="true" />
            <span>AI 思考过程</span>
          </div>
          <ScrollArea class="thinking-scroll">
            <div class="thinking-content">{{ thinkingContent }}</div>
          </ScrollArea>
        </div>

        <div class="parse-actions">
          <Button
            variant="outline"
            class="dialog-button"
            :disabled="!canCancel"
            @click="handleCancel"
          >
            取消生成
          </Button>
        </div>
      </div>

      <div v-if="stage === 'error'" class="error-stage" role="alert">
        <div class="error-message">
          <AlertCircle class="warning-icon" aria-hidden="true" />
          <span>{{ errorMessage }}</span>
        </div>

        <div v-if="errorRecovery" class="error-recovery">
          {{ errorRecovery }}
        </div>

        <div v-if="errorActions.length" class="error-actions">
          <Button
            v-for="action in errorActions"
            :key="`${action.type}-${action.label}`"
            :variant="action.type === 'retry' ? 'default' : 'outline'"
            class="dialog-button"
            @click="handleErrorAction(action)"
          >
            {{ action.label }}
          </Button>
        </div>

        <div class="error-back">
          <Button variant="outline" class="dialog-button" @click="handleBackToInput">
            返回重新输入
          </Button>
        </div>
      </div>

      <ScrollArea v-if="stage === 'preview'" class="preview-scroll">
        <div class="preview-stage">
          <div class="preview-header" role="status">
            <CircleCheck class="preview-icon" aria-hidden="true" />
            <span>配置生成完成，可编辑调整后确认创建</span>
          </div>

          <form class="preview-form" @submit.prevent="handleCreate">
            <div class="form-grid">
              <div class="form-item">
                <InputField
                  id="flow-name"
                  v-model="flowForm.flow_name"
                  label="流程名称"
                  required
                  placeholder="请输入流程名称"
                  :error="!flowForm.flow_name ? '请输入流程名称' : ''"
                />
              </div>

              <div class="form-item">
                <InputField
                  id="flow-code"
                  v-model="flowForm.flow_code"
                  label="流程编码"
                  required
                  placeholder="英文大写+下划线"
                  :error="flowForm.flow_code && !isFlowCodeValid ? '编码必须为大写字母、数字和下划线' : !flowForm.flow_code ? '请输入流程编码' : ''"
                />
              </div>
            </div>

            <div class="form-item">
              <InputField
                id="flow-description"
                v-model="flowForm.description"
                label="描述"
                placeholder="一句话描述适用场景"
              />
            </div>

            <div class="form-grid">
              <div class="form-item">
                <SelectField
                  id="business-type"
                  v-model="flowForm.business_type"
                  label="适用单据"
                  :options="businessTypeOptions"
                  placeholder="请选择单据类型"
                />
              </div>

              <div class="form-item">
                <SelectField
                  id="license-type"
                  v-model="flowForm.license_type"
                  label="授权类型"
                  :options="licenseTypeOptions"
                  placeholder="不限"
                />
              </div>
            </div>

            <div class="form-grid">
              <div class="form-item">
                <InputField
                  id="min-amount"
                  v-model="minAmountText"
                  label="最小金额（元）"
                  type="number"
                  min="0"
                  step="0.01"
                  placeholder="不限"
                  @blur="syncAmount('min')"
                />
              </div>

              <div class="form-item">
                <InputField
                  id="max-amount"
                  v-model="maxAmountText"
                  label="最大金额（元）"
                  type="number"
                  min="0"
                  step="0.01"
                  placeholder="不限"
                  @blur="syncAmount('max')"
                />
              </div>
            </div>
          </form>

          <div class="nodes-section">
            <div class="nodes-header">
              <div>
                <div class="section-title">审批节点配置</div>
                <div class="section-subtitle">首个节点必须是审批节点；每个节点至少选择一个角色或人员</div>
              </div>
              <div class="flex flex-wrap gap-2">
                <Button variant="outline" size="sm" @click="handleAddNode('APPROVAL')">
                  <Plus class="size-4" /> 添加审批节点
                </Button>
                <Button variant="outline" size="sm" :disabled="!flowForm.nodes.length" @click="handleAddNode('CC')">
                  <Plus class="size-4" /> 添加抄送节点
                </Button>
              </div>
            </div>

            <DataViewStatePanel
              :state="flowForm.nodes.length ? 'ready' : 'empty'"
              class="node-list"
              empty-title="暂无审批节点"
            >
              <div
                v-for="(node, index) in flowForm.nodes"
                :key="node.key"
                class="node-item"
              >
                <div class="node-order">{{ index + 1 }}</div>

                <div class="node-fields">
                  <Badge variant="secondary" class="mb-2">{{ node.node_type === 'CC' ? '抄送' : '审批' }}</Badge>
                  <div class="node-grid">
                    <div class="form-item">
                      <InputField
                        :id="`node-name-${index}`"
                        v-model="node.node_name"
                        label="节点名称"
                        placeholder="例如：销售总监审批"
                      />
                    </div>

                    <div class="form-item">
                      <InputField
                        :id="`node-code-${index}`"
                        v-model="node.node_code"
                        label="节点编码"
                        placeholder="例如：SALES_REVIEW"
                      />
                    </div>

                    <div class="form-item">
                      <Label :for="`ai-node-assignees-${node.key}`" class="flex h-5 items-center text-caption font-medium text-foreground">{{ node.node_type === 'CC' ? '抄送对象' : '审批人员' }}</Label>
                      <ApprovalNodeApproverPicker
                        :id="`ai-node-assignees-${node.key}`"
                        v-model="node.assignees"
                        :disabled="isCreating"
                      />
                    </div>
                  </div>

                  <div class="node-bottom">
                    <div class="form-item node-description">
                      <InputField
                        :id="`node-description-${index}`"
                        :model-value="node.description ?? ''"
                        label="描述"
                        placeholder="节点描述"
                        @update:model-value="(value) => {
                          node.description = String(value)
                        }"
                      />
                    </div>
                  </div>
                </div>

                <div class="node-actions">
                  <Tooltip>
                    <TooltipTrigger as-child>
                      <span class="inline-flex">
                        <Button
                          variant="ghost"
                          size="icon"
                          aria-label="上移节点"
                          :disabled="index === 0"
                          @click="handleMoveNode(index, -1)"
                        >
                          <ArrowUp class="w-4 h-4" aria-hidden="true" />
                        </Button>
                      </span>
                    </TooltipTrigger>
                    <TooltipContent>上移</TooltipContent>
                  </Tooltip>
                  <Tooltip>
                    <TooltipTrigger as-child>
                      <span class="inline-flex">
                        <Button
                          variant="ghost"
                          size="icon"
                          aria-label="下移节点"
                          :disabled="index === flowForm.nodes.length - 1"
                          @click="handleMoveNode(index, 1)"
                        >
                          <ArrowDown class="w-4 h-4" aria-hidden="true" />
                        </Button>
                      </span>
                    </TooltipTrigger>
                    <TooltipContent>下移</TooltipContent>
                  </Tooltip>
                  <Tooltip>
                    <TooltipTrigger as-child>
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label="删除节点"
                        class="danger-button"
                        @click="handleRemoveNode(index)"
                      >
                        <Trash2 class="w-4 h-4" aria-hidden="true" />
                      </Button>
                    </TooltipTrigger>
                    <TooltipContent>删除</TooltipContent>
                  </Tooltip>
                </div>
              </div>
              <template #empty-action>
                <Button variant="outline" size="sm" class="compact-button" @click="handleAddNode('APPROVAL')">
                  添加审批节点
                </Button>
              </template>
            </DataViewStatePanel>
          </div>

          <div class="preview-actions">
            <Button variant="outline" class="dialog-button" @click="handleBackToInput">
              返回修改
            </Button>
            <Button variant="outline" class="dialog-button" @click="handleReset">
              重新生成
            </Button>
            <Button
              variant="default"
              class="dialog-button"
              :disabled="!isFormValid || isCreating"
              :aria-disabled="!isFormValid || isCreating"
              @click="handleCreate"
            >
              <Loader2 v-if="isCreating" class="w-4 h-4 mr-2 animate-spin" aria-hidden="true" />
              确认创建
            </Button>
          </div>
        </div>
      </ScrollArea>
    </DialogContent>
  </Dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  CircleCheck,
  Info,
  Loader2,
  MessagesSquare,
  Plus,
  Trash2,
  WandSparkles
} from 'lucide-vue-next'
import { DataViewStatePanel, InputField, SelectField, TextareaField } from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import ApprovalNodeApproverPicker from '@/components/ApprovalNodeApproverPicker.vue'
import { Label } from '@/components/ui/label'
import type { ApprovalNodeAssignees, ApprovalNodeType } from '@/api/approvalFlow'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Progress } from '@/components/ui/progress'
import { ScrollArea } from '@/components/ui/scroll-area'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useUserStore } from '@/stores/user'
import {
  approvalAiApi,
  type ApprovalAIParsedNode,
  type ErrorAction
} from '@/api/approvalAI'

type BusinessType = 'CONTRACT' | 'PAYMENT' | 'INVOICE' | 'INVOICE_REISSUE' | 'LICENSE' | 'OPPORTUNITY'
const businessTypeOptions = [
  { value: 'CONTRACT', label: '合同' },
  { value: 'PAYMENT', label: '回款登记' },
  { value: 'INVOICE', label: '发票申请' },
  { value: 'INVOICE_REISSUE', label: '发票重开申请' },
  { value: 'LICENSE', label: 'License申请' },
  { value: 'OPPORTUNITY', label: '商机' },
]
const licenseTypeOptions = [
  { value: '__NONE__', label: '不限' },
  { value: 'SUBSCRIPTION', label: '订阅' },
  { value: 'PERPETUAL', label: '买断' },
]
interface AINodeForm extends Omit<ApprovalAIParsedNode, 'approver_roles' | 'approver_users'> {
  key: number
  assignees: ApprovalNodeAssignees
}
let nextNodeKey = 0

const props = defineProps<{
  modelValue: boolean
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'created', data: { id: number; flow_name: string }): void
}>()

const userStore = useUserStore()

const visible = computed({
  get: () => props.modelValue,
  set: (val) => emit('update:modelValue', val)
})

const stage = ref<'input' | 'parsing' | 'preview' | 'error'>('input')
const inputText = ref('')
const isParsing = ref(false)
const isCreating = ref(false)
const statusMessage = ref('')
const thinkingContent = ref('')

const progressPercentage = ref<number>(0)
const progressStage = ref<'analyzing' | 'generating' | 'validating' | 'complete'>('analyzing')
const estimatedSeconds = ref<number | undefined>(undefined)
const canCancel = ref<boolean>(true)

const errorMessage = ref('')
const errorRecovery = ref('')
const errorActions = ref<ErrorAction[]>([])

const flowForm = ref<{
  flow_name: string
  flow_code: string
  description: string
  min_amount: number | undefined
  max_amount: number | undefined
  license_type: string
  business_type: BusinessType
  nodes: AINodeForm[]
}>({
  flow_name: '',
  flow_code: '',
  description: '',
  min_amount: undefined,
  max_amount: undefined,
  license_type: '__NONE__',
  business_type: 'CONTRACT',
  nodes: []
})
const minAmountText = ref('')
const maxAmountText = ref('')

const progressStageLabel = computed(() => {
  const labels = {
    analyzing: '正在理解您的需求',
    generating: '正在生成审批流程配置',
    validating: '正在验证角色',
    complete: '配置生成完成'
  }
  return labels[progressStage.value]
})

const isFlowCodeValid = computed(() => /^[A-Z][A-Z0-9_]*$/.test(flowForm.value.flow_code))

const isFormValid = computed(() => {
  if (!flowForm.value.flow_name || !isFlowCodeValid.value) return false
  if (flowForm.value.nodes[0]?.node_type !== 'APPROVAL') return false

  const codes = flowForm.value.nodes.map(n => n.node_code).filter(Boolean)
  if (codes.length !== flowForm.value.nodes.length || codes.length !== new Set(codes).size) return false

  return flowForm.value.nodes.every(node =>
    node.node_name.trim() !== '' &&
    (node.assignees.roles.length > 0 || node.assignees.users.length > 0)
  )
})

const resetState = (): void => {
  stage.value = 'input'
  inputText.value = ''
  isParsing.value = false
  isCreating.value = false
  statusMessage.value = ''
  thinkingContent.value = ''
  progressPercentage.value = 0
  progressStage.value = 'analyzing'
  estimatedSeconds.value = undefined
  canCancel.value = true
  errorMessage.value = ''
  errorRecovery.value = ''
  errorActions.value = []
  flowForm.value = {
    flow_name: '',
    flow_code: '',
    description: '',
    min_amount: undefined,
    max_amount: undefined,
    license_type: '__NONE__',
    business_type: 'CONTRACT',
    nodes: []
  }
  minAmountText.value = ''
  maxAmountText.value = ''
}

const handleClose = (): void => {
  resetState()
  visible.value = false
}

const handleParse = async (): Promise<void> => {
  const content = inputText.value.trim()
  if (content === '' || isParsing.value) return

  stage.value = 'parsing'
  isParsing.value = true
  statusMessage.value = '正在连接 AI 服务...'
  thinkingContent.value = ''
  progressPercentage.value = 0
  progressStage.value = 'analyzing'
  estimatedSeconds.value = undefined
  canCancel.value = true
  errorMessage.value = ''
  errorRecovery.value = ''
  errorActions.value = []

  const token = userStore.token
  if (!token) {
    toast.error('请先登录')
    stage.value = 'input'
    isParsing.value = false
    return
  }

  try {
    await approvalAiApi.parseSSE(
      { content },
      (event): void => {
        switch (event.event) {
          case 'status':
            statusMessage.value = event.message ?? '正在解析...'
            if (event.estimated_seconds !== undefined) {
              estimatedSeconds.value = event.estimated_seconds
            }
            break
          case 'progress':
            progressPercentage.value = event.percentage ?? 0
            if (event.stage !== undefined) {
              progressStage.value = event.stage
            }
            statusMessage.value = event.message ?? '正在解析...'
            break
          case 'content':
            thinkingContent.value += event.content ?? ''
            break
          case 'parsed':
            if (event.flow) {
              progressPercentage.value = 100
              progressStage.value = 'complete'
              const minAmount = event.flow.min_amount
              const maxAmount = event.flow.max_amount
              flowForm.value = {
                flow_name: event.flow.flow_name,
                flow_code: event.flow.flow_code,
                description: event.flow.description ?? '',
                min_amount: minAmount,
                max_amount: maxAmount,
                license_type: event.flow.license_type ?? '__NONE__',
                business_type: event.flow.business_type ?? 'CONTRACT',
                nodes: [...event.flow.nodes].sort((a, b) => a.node_order - b.node_order).map(({ approver_roles, approver_users, ...node }) => ({
                  ...node,
                  key: nextNodeKey++,
                  assignees: { roles: approver_roles, users: approver_users },
                }))
              }
              minAmountText.value = minAmount !== undefined ? String(minAmount) : ''
              maxAmountText.value = maxAmount !== undefined ? String(maxAmount) : ''
              stage.value = 'preview'
            }
            break
          case 'error':
            errorMessage.value = event.message ?? '解析失败'
            errorRecovery.value = event.recovery ?? ''
            errorActions.value = event.actions ?? []
            stage.value = 'error'
            break
          case 'done':
            canCancel.value = false
            if (event.success === false && stage.value === 'parsing') {
              errorMessage.value = 'AI 服务连接中断'
              errorRecovery.value = '请检查网络连接后重试'
              stage.value = 'error'
            }
            break
        }
      },
      token
    )
  } catch (error: unknown) {
    const err = error as Error
    errorMessage.value = err.message ?? 'AI 服务异常'
    errorRecovery.value = '请稍后重试'
    stage.value = 'error'
  } finally {
    isParsing.value = false
  }
}

const handleBackToInput = (): void => {
  stage.value = 'input'
}

const handleReset = (): void => {
  stage.value = 'input'
  inputText.value = ''
  thinkingContent.value = ''
}

const handleErrorAction = (action: ErrorAction): void => {
  switch (action.type) {
    case 'retry':
      if (action.suggestion !== undefined && action.suggestion !== '') {
        inputText.value = action.suggestion
      }
      void handleParse()
      break
    case 'simplify':
      if (action.suggestion !== undefined && action.suggestion !== '') {
        inputText.value = action.suggestion
        void handleParse()
      }
      break
    case 'help':
      if (action.url !== undefined && action.url !== '') {
        window.open(action.url, '_blank')
      }
      break
  }
}

const handleCancel = (): void => {
  canCancel.value = false
  stage.value = 'input'
  statusMessage.value = ''
  thinkingContent.value = ''
  toast.info('已取消生成')
}

const handleAddNode = (nodeType: ApprovalNodeType): void => {
  flowForm.value.nodes.push({
    key: nextNodeKey++,
    node_name: '',
    node_code: '',
    node_order: flowForm.value.nodes.length + 1,
    node_type: nodeType,
    assignees: { roles: [], users: [] },
    description: '',
  })
}

const handleRemoveNode = (index: number): void => {
  flowForm.value.nodes.splice(index, 1)
  normalizeNodeOrder()
}

const handleMoveNode = (index: number, direction: number): void => {
  const newIndex = index + direction
  if (newIndex < 0 || newIndex >= flowForm.value.nodes.length) return

  const nodes = flowForm.value.nodes
  const temp = nodes[index]
  const targetNode = nodes[newIndex]
  if (!temp || !targetNode) return

  nodes[index] = targetNode
  nodes[newIndex] = temp
  normalizeNodeOrder()
}

const normalizeNodeOrder = (): void => {
  flowForm.value.nodes.forEach((node, index) => {
    node.node_order = index + 1
  })
}

const syncAmount = (field: 'min' | 'max'): void => {
  const source = field === 'min' ? minAmountText : maxAmountText
  const value = source.value.trim()
  const amount = value === '' ? undefined : Number(value)
  const normalized = amount !== undefined && Number.isFinite(amount) && amount >= 0 ? amount : undefined

  if (field === 'min') {
    flowForm.value.min_amount = normalized
    minAmountText.value = normalized !== undefined ? String(normalized) : ''
  } else {
    flowForm.value.max_amount = normalized
    maxAmountText.value = normalized !== undefined ? String(normalized) : ''
  }
}

const handleCreate = async (): Promise<void> => {
  syncAmount('min')
  syncAmount('max')

  if (!isFormValid.value) {
    toast.error('请完善流程名称、编码和审批节点')
    return
  }

  isCreating.value = true

  try {
    const requestData: import('@/api/approvalAI').ApprovalAICreateRequest = {
      flow_name: flowForm.value.flow_name,
      flow_code: flowForm.value.flow_code,
      nodes: flowForm.value.nodes.map((node, index) => ({
        node_name: node.node_name.trim(),
        node_code: node.node_code.trim(),
        node_order: index + 1,
        node_type: node.node_type,
        approver_roles: node.assignees.roles,
        approver_users: node.assignees.users,
        description: node.description?.trim() ?? '',
      }))
    }
    if (flowForm.value.description !== '') requestData.description = flowForm.value.description
    if (flowForm.value.min_amount !== undefined) requestData.min_amount = flowForm.value.min_amount
    if (flowForm.value.max_amount !== undefined) requestData.max_amount = flowForm.value.max_amount
    if (flowForm.value.license_type !== '__NONE__') requestData.license_type = flowForm.value.license_type
    if (flowForm.value.business_type !== 'CONTRACT') requestData.business_type = flowForm.value.business_type

    const result = await approvalAiApi.createFromAI(requestData)

    toast.success(result.message)
    emit('created', result.data.flow)
    handleClose()
  } catch (error: unknown) {
    const err = error as { response?: { data?: { detail?: string } }; message?: string }
    toast.error(err.response?.data?.detail ?? err.message ?? '创建失败')
  } finally {
    isCreating.value = false
  }
}

watch(visible, (val): void => {
  if (!val) {
    resetState()
  }
})
</script>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.dialog-content {
  max-height: 88vh;
  border-radius: var(--radius-xl);
  background: hsl(var(--card));
  box-shadow: var(--shadow-3);
  padding: $space-4;
}

.input-hint,
.status-message,
.preview-header,
.error-message,
.error-recovery {
  display: flex;
  align-items: center;
  gap: $space-2;
  padding: $space-3;
  border-radius: var(--radius-md);
  font-size: var(--font-size-body);
}

.input-hint,
.status-message {
  background: var(--wash-hover);
  color: hsl(var(--muted-foreground));
}

.hint-icon,
.status-icon {
  width: 20px;
  height: 20px;
  color: hsl(var(--brand));
  flex: 0 0 auto;
}

.input-stage {
  .input-hint {
    margin-bottom: $space-3;
  }

  .input-tip {
    font-size: var(--font-size-caption);
    color: hsl(var(--muted-foreground));
    margin-top: $space-2;
  }

  .input-actions {
    display: flex;
    justify-content: flex-end;
    gap: $space-2;
    margin-top: $space-3;
  }
}

.input-textarea {
  border-radius: var(--radius-md);
  border: 1px solid hsl(var(--border));

  &:focus-visible {
    border-color: hsl(var(--brand));
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: 2px;
  }
}

.parse-stage {
  .progress-section {
    margin-bottom: $space-3;
  }

  .progress-bar {
    height: 8px;
  }

  .progress-stage {
    display: flex;
    justify-content: space-between;
    gap: $space-3;
    margin-top: $space-2;
    color: hsl(var(--muted-foreground));
    font-size: var(--font-size-caption);
  }

  .thinking-section {
    margin-top: $space-3;
  }

  .thinking-header {
    display: flex;
    align-items: center;
    gap: $space-1;
    margin-bottom: $space-2;
    color: hsl(var(--muted-foreground));
    font-size: var(--font-size-caption);
  }

  .thinking-scroll {
    max-height: 220px;
  }

  .thinking-content {
    padding: $space-3;
    border-radius: var(--radius-sm);
    background: hsl(var(--muted));
    color: hsl(var(--muted-foreground));
    font-size: var(--font-size-caption);
    line-height: 1.6;
    white-space: pre-wrap;
  }

  .parse-actions {
    display: flex;
    justify-content: flex-end;
    margin-top: $space-3;
  }
}

.error-stage {
  .error-message {
    background: color-mix(in srgb, hsl(var(--status-danger)) var(--status-bg-mix), transparent);
    color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  }

  .warning-icon {
    width: 20px;
    height: 20px;
    color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
    flex: 0 0 auto;
  }

  .error-recovery {
    margin-top: $space-3;
    background: var(--wash-hover);
    color: hsl(var(--muted-foreground));
  }

  .error-actions,
  .error-back {
    display: flex;
    justify-content: flex-end;
    gap: $space-2;
    margin-top: $space-3;
  }
}

.preview-scroll {
  max-height: calc(88vh - 112px);
  padding-right: $space-1;
}

.preview-stage {
  .preview-header {
    margin-bottom: $space-3;
    background: color-mix(in srgb, hsl(var(--status-success)) var(--status-bg-mix), transparent);
    color: color-mix(in srgb, hsl(var(--status-success)) var(--status-fg-mix), hsl(var(--foreground)));
  }

  .preview-icon {
    width: 20px;
    height: 20px;
    flex: 0 0 auto;
  }
}

.preview-form {
  display: flex;
  flex-direction: column;
  gap: $space-3;
}

.form-grid,
.node-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: $space-3;
}

.node-grid {
  grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr) minmax(180px, 0.8fr);

  @media (max-width: $bp-md - 1) {
    grid-template-columns: 1fr;
  }
}

.form-item {
  display: flex;
  flex-direction: column;
  gap: $space-1;
  min-width: 0;
}

.form-label {
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-body);
  font-weight: 500;

  .required {
    color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  }
}

.error-message {
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  font-size: var(--font-size-caption);
}

.dialog-input,
.dialog-select {
  height: var(--control-h-md);
  border-radius: var(--radius-md);
  border: 1px solid hsl(var(--border));

  &:focus-visible {
    border-color: hsl(var(--brand));
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: 2px;
  }
}

.nodes-section {
  margin-top: $space-4;
}

.nodes-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-3;
  margin-bottom: $space-3;
}

.section-title {
  color: hsl(var(--foreground));
  font-size: var(--font-size-body);
  font-weight: 600;
}

.section-subtitle {
  margin-top: $space-1;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
}

.node-list {
  display: flex;
  flex-direction: column;
  gap: $space-3;
}

.node-item {
  display: grid;
  grid-template-columns: 32px minmax(0, 1fr) auto;
  gap: $space-3;
  padding: $space-3;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-md);
  background: hsl(var(--card));
}

.node-order {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: var(--radius-sm);
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-weight: 600;
}

.node-fields {
  min-width: 0;
}

.node-bottom {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: $space-3;
  align-items: end;
  margin-top: $space-3;
}

.required-toggle {
  display: flex;
  align-items: center;
  gap: $space-2;
  height: var(--control-h-md);
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-body);
  white-space: nowrap;
}

.node-actions {
  display: flex;
  align-items: center;
  gap: $space-1;
}

.danger-button {
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
}

.preview-actions {
  display: flex;
  justify-content: flex-end;
  gap: $space-2;
  margin-top: $space-4;
}

.dialog-button,
.compact-button {
  border-radius: var(--radius-md);
  cursor: pointer;

  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: 2px;
  }

  &:disabled {
    cursor: not-allowed;
    opacity: var(--disabled-opacity);
  }
}

.dialog-button {
  height: var(--control-h-md);
  padding: $space-2 $space-4;
}

@media (prefers-reduced-motion: reduce) {
  .dialog-button,
  .dialog-input,
  .dialog-select,
  .input-textarea {
    transition-duration: 0.01ms;
  }
}
</style>

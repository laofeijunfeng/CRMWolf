<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'

import { Field, useForm } from 'vee-validate'
import { toTypedSchema } from '@vee-validate/zod'
import { z } from 'zod'
import { toast } from 'vue-sonner'
import { AlertCircle, Check } from 'lucide-vue-next'
import { FieldHelpTip, InputField, RefreshProgressBar, SelectField, StatusBadge } from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Card, CardHeader, CardTitle, CardContent, CardDescription } from '@/components/ui/card'
import { Alert, AlertDescription } from '@/components/ui/alert'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import { handleApiError } from '@/utils/errorHandler'
import { aiConfigApi } from '@/api/aiConfig'
import type {
  AIConfigResponse,
  SSEEvent,
  AssistantCapabilityResult,
  AssistantVerificationCode,
  AssistantVerificationStage,
  ThinkingPolicy,
} from '@/api/aiConfig'
import { useUserStore } from '@/stores/user'
import { useTeamStore } from '@/stores/team'
import { usePermissionStore } from '@/stores/permissions'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { useRouteLeaveGuard } from '@/composables/useRouteLeaveGuard'
import { getSettingsNavigationItem } from '@/settingsNavigation'
import { useHeaderStore } from '@/stores/header'

import { usePageTitle } from '@/composables/usePageTitle'
import { useMobileViewport } from '@/composables/useMobileViewport'
import SettingsContent from '@/views/settings/SettingsContent.vue'

usePageTitle()
const headerStore = useHeaderStore()
const isMobile = useMobileViewport()


const userStore = useUserStore()
const teamStore = useTeamStore()
const permissionStore = usePermissionStore()
const { canAccess, permissionsUnavailable, permissionsPending } = useSettingsAccess()
const aiSettings = getSettingsNavigationItem('ai')

const loading = ref(true)
const saving = ref(false)
const testing = ref(false)
const loadError = ref(false)
const hasLoaded = ref(false)
const configInfo = ref<AIConfigResponse | null>(null)
const streamingContent = ref('')
const testResult = ref<{ success: boolean; message: string } | null>(null)
const selectedProvider = ref('custom')
const providerOptions = [
  { value: 'deepseek', label: 'DeepSeek' },
  { value: 'openai', label: 'OpenAI' },
  { value: 'zhipu', label: '智谱 AI (GLM)' },
  { value: 'aliyun', label: '阿里云通义' },
  { value: 'baidu', label: '百度文心' },
  { value: 'custom', label: '自定义' },
] as const
const verifyingAssistant = ref(false)
const assistantResult = ref<AssistantCapabilityResult | null>(null)
let configurationRevision = 0
const savedForm = ref('')
const formSnapshot = (): string => JSON.stringify([values.api_host, values.api_key, values.model_name])
const hasUnsavedChanges = computed(() => formSnapshot() !== savedForm.value)
const assistantReady = computed(() => !hasUnsavedChanges.value && configInfo.value?.assistant_verification_state === 'VERIFIED')
const assistantStageLabels: Record<AssistantVerificationStage, string> = {
  CONFIGURATION: '配置检查',
  LOOP_NOMINATION: '问答提名',
  MEETING_STREAM: '会议流式结构化',
  QUALITY_STREAM: '质量流式评估',
  SAVE_VERIFICATION: '保存验证结果',
  COMPLETE: '全部完成',
}
const assistantCodeLabels: Record<AssistantVerificationCode, string> = {
  CONFIGURATION_ERROR: '服务未配置完成',
  AUTHENTICATION_ERROR: '认证失败（不自动降级）',
  REQUEST_PROTOCOL_ERROR: '协议或参数不兼容',
  UPSTREAM_TIMEOUT: '响应超时',
  UPSTREAM_UNAVAILABLE: '服务暂不可达',
  MODEL_OUTPUT_INVALID: '输出格式异常',
  INTERNAL_ERROR: '处理异常',
  CONFIGURATION_CHANGED: '配置已变化',
}
const assistantFailureTitles: Record<AssistantVerificationCode, string> = {
  CONFIGURATION_ERROR: '助手服务未配置完成，本次未写入 CRM',
  AUTHENTICATION_ERROR: '模型认证失败，本次未写入 CRM',
  REQUEST_PROTOCOL_ERROR: '模型协议或参数不兼容，本次未写入 CRM',
  UPSTREAM_TIMEOUT: '助手响应超时，本次未写入 CRM',
  UPSTREAM_UNAVAILABLE: '助手暂时没有响应，本次未写入 CRM',
  MODEL_OUTPUT_INVALID: '整理结果异常，本次未写入 CRM',
  INTERNAL_ERROR: '能力验证异常，本次未写入 CRM',
  CONFIGURATION_CHANGED: '验证期间配置已变化，未保存验证结果',
}
const verificationBadge = computed<{ status: 'inactive' | 'success' | 'danger'; label: string }>(() => {
  if (assistantReady.value) {
    return { status: 'success', label: '已验证' }
  }
  if (!hasUnsavedChanges.value && assistantResult.value !== null && !assistantResult.value.success) {
    return { status: 'danger', label: '未通过' }
  }
  return { status: 'inactive', label: '待验证' }
})
const thinkingPolicyDetail = (policy: ThinkingPolicy | null | undefined): string => (
  policy === 'disable_thinking'
    ? '已自动关闭思考以提速'
    : '当前模型不支持关闭思考，已自动保持兼容模式'
)
const thinkingPolicySummary = computed<string>(() => {
  if (!assistantReady.value) return '深度思考策略：默认兼容模式'
  return `深度思考策略：${thinkingPolicyDetail(configInfo.value?.thinking_policy)}`
})
const assistantFailureTitle = (code: AssistantVerificationCode | null): string => (
  code !== null ? assistantFailureTitles[code] : '销售助手能力验证未通过，本次未写入 CRM'
)
const formatVerifiedAt = (raw: string | null | undefined): string => {
  if (raw === null || raw === undefined || raw === '') return ''
  return raw.replace('T', ' ').slice(0, 16)
}

const hasAccess = computed(() => aiSettings !== undefined && canAccess(aiSettings))
const retryingPermissions = computed(() => permissionStore.loadState === 'loading')

const aiConfigSchema = toTypedSchema(
  z.object({
    api_host: z.string()
      .min(1, '请输入接口地址')
      .url('请输入有效的 URL 地址'),
    api_key: z.union([
      z.literal(''),
      z.string().min(8, 'API Key 长度至少 8 位'),
    ]),
    model_name: z.string()
      .min(1, '请输入模型名称'),
  }),
)

const { handleSubmit, resetForm, values, meta } = useForm({
  validationSchema: aiConfigSchema,
  initialValues: {
    api_host: '',
    api_key: '',
    model_name: '',
  },
})

useRouteLeaveGuard({
  isDirty: (): boolean => meta.value.dirty,
  isSubmitting: (): boolean => saving.value,
})

const testData = reactive({
  test_message: '帮我查询线索列表',
})

const providerDefaults: Record<string, { api_host: string; model_name: string }> = {
  deepseek: { api_host: 'https://api.deepseek.com/v1', model_name: 'deepseek-chat' },
  openai: { api_host: 'https://api.openai.com/v1', model_name: 'gpt-4o' },
  zhipu: { api_host: 'https://open.bigmodel.cn/api/paas/v4', model_name: 'glm-4' },
  aliyun: { api_host: 'https://dashscope.aliyuncs.com/api/v1', model_name: 'qwen-plus' },
  baidu: { api_host: 'https://aip.baidubce.com/rpc/2.0/ai_custom/v1', model_name: 'ernie-4.0-8k' },
  custom: { api_host: '', model_name: '' },
}

const retryPermissions = async (): Promise<void> => {
  await teamStore.retryPermissionSync()
}

const handleProviderChange = (provider: string | number | bigint | Record<string, unknown> | null): void => {
  if (typeof provider !== 'string') return
  const defaults = providerDefaults[provider]
  if (defaults === undefined) return
  resetForm({
    values: {
      api_host: defaults.api_host,
      api_key: values.api_key ?? '',
      model_name: defaults.model_name,
    },
  })
}

const fetchConfig = async (): Promise<void> => {
  if (!hasAccess.value) {
    loading.value = false
    return
  }

  loading.value = true
  loadError.value = false
  try {
    const response = await aiConfigApi.getConfig()
    configInfo.value = response.data
    if (response.data) {
      resetForm({
        values: {
          api_host: response.data.api_host,
          api_key: '',
          model_name: response.data.model_name,
        },
      })
    }
    savedForm.value = formSnapshot()
    hasLoaded.value = true
  } catch (error) {
    loadError.value = true
    handleApiError(error, '获取 AI 配置')
  } finally {
    loading.value = false
  }
}

const onSubmit = handleSubmit(async (formValues) => {
  saving.value = true
  try {
    if (!configInfo.value && !formValues.api_key) {
      toast.warning('首次配置必须提供 API Key')
      return
    }
    await aiConfigApi.saveConfig({
      api_host: formValues.api_host,
      api_key: formValues.api_key,
      model_name: formValues.model_name,
    })
    assistantResult.value = null
    toast.success('AI 配置保存成功')
    await fetchConfig()
  } catch (error) {
    handleApiError(error, '保存 AI 配置')
  } finally {
    saving.value = false
  }
})

const handleTest = async (): Promise<void> => {
  if (!testData.test_message) {
    toast.warning('请输入测试消息内容')
    return
  }

  if (hasUnsavedChanges.value) {
    toast.warning('请先保存配置后再测试')
    return
  }
  const revision = configurationRevision
  testing.value = true
  testResult.value = null
  streamingContent.value = ''

  try {
    const token = userStore.token
    if (!token) {
      toast.error('无认证令牌')
      testing.value = false
      return
    }

    await aiConfigApi.testConnectionSSE(
      { test_message: testData.test_message },
      (event: SSEEvent) => {
        if (revision !== configurationRevision) return
        if (event.event === 'start') {
          toast.info('正在连接 AI 服务...')
        } else if (event.event === 'content') {
          streamingContent.value += event.content ?? ''
        } else if (event.event === 'done') {
          testResult.value = {
            success: event.success ?? false,
            message: event.message ?? '',
          }
          toast.success('AI 服务连接成功')
          testing.value = false
        } else if (event.event === 'error') {
          testResult.value = {
            success: false,
            message: event.message ?? '连接失败',
          }
          toast.error(event.message ?? 'AI 连接测试失败')
          testing.value = false
        }
      },
      token,
    )
  } catch (error) {
    if (revision === configurationRevision) {
      testResult.value = { success: false, message: '连接测试失败' }
      handleApiError(error, 'AI 连接测试')
    }
  } finally {
    testing.value = false
  }
}

watch(() => [values.api_host, values.api_key, values.model_name], () => {
  configurationRevision += 1
  testResult.value = null
  streamingContent.value = ''
  assistantResult.value = null
}, { flush: 'sync' })

const handleAssistantVerification = async (): Promise<void> => {
  if (verifyingAssistant.value || !configInfo.value || hasUnsavedChanges.value) return
  const revision = configurationRevision
  verifyingAssistant.value = true
  assistantResult.value = null
  configInfo.value = {
    ...configInfo.value,
    thinking_policy: 'compatible',
    assistant_verification_state: 'UNVERIFIED',
    assistant_verified_at: null,
  }
  try {
    const result = await aiConfigApi.testAssistantCapability()
    if (revision !== configurationRevision) return
    const config = await aiConfigApi.getConfig()
    if (revision !== configurationRevision) return
    configInfo.value = config.data
    if (config.data) {
      resetForm({
        values: {
          api_host: config.data.api_host,
          api_key: '',
          model_name: config.data.model_name,
        },
      })
      savedForm.value = formSnapshot()
    }
    assistantResult.value = result
    if (result.success) toast.success('销售助手能力验证通过')
  } catch (error) {
    if (revision === configurationRevision) handleApiError(error, '销售助手能力验证')
  } finally {
    verifyingAssistant.value = false
  }
}
onMounted(() => {
  headerStore.clear()
})

watch(hasAccess, (ok) => {
  if (ok) void fetchConfig()
}, { immediate: true })

</script>

<template>
  <SettingsContent ariaLabel="AI 配置">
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
    <div v-else-if="permissionsPending" class="flex flex-col gap-4" role="status" aria-busy="true" aria-label="正在同步权限">
      <Card v-for="index in 2" :key="index">
        <CardHeader><Skeleton class="h-6 w-36" /></CardHeader>
        <CardContent class="space-y-3"><Skeleton class="h-10 w-full" /></CardContent>
      </Card>
    </div>
    <ErrorState
      v-else-if="!hasAccess"
      variant="forbidden"
      title="暂无访问权限"
      description="你没有访问 AI 配置的权限，请联系团队所有者或管理员。"
    />
    <template v-else>
      <RefreshProgressBar :active="loading && hasLoaded" label="正在刷新 AI 配置…" />
      <div v-if="loading && !hasLoaded" class="flex flex-col gap-4" aria-label="正在加载 AI 配置">
        <Card v-for="index in 2" :key="index">
          <CardHeader><Skeleton class="h-6 w-36" /></CardHeader>
          <CardContent class="space-y-3"><Skeleton class="h-10 w-full" /></CardContent>
        </Card>
      </div>
      <ErrorState
        v-else-if="loadError && !hasLoaded"
        variant="error"
        title="AI 配置加载失败"
        description="请检查网络后重试。"
      >
        <template #action><Button variant="outline" @click="fetchConfig">重试</Button></template>
      </ErrorState>
      <form v-else class="flex flex-col gap-4" @submit="onSubmit">
        <Card>
          <CardHeader>
            <CardTitle>服务配置</CardTitle>
            <CardDescription>供销售助手、自动化与数据看板 AI 配图共用</CardDescription>
          </CardHeader>
          <CardContent>
            <div class="settings-form-grid">
              <SelectField
                id="ai-provider"
                v-model="selectedProvider"
                label="供应商"
                placeholder="选择 AI 供应商"
                :options="providerOptions"
                @update:model-value="handleProviderChange"
              />

              <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" name="model_name">
                <InputField
                  id="ai-model-name"
                  label="模型名称"
                  required
                  :model-value="value as string"
                  placeholder="如 deepseek-chat"
                  :helper-text="isMobile ? '模型名称，如 deepseek-chat、gpt-4o、glm-4 等' : ''"
                  :error="errorMessage ?? ''"
                  @update:model-value="handleChange"
                  @blur="handleBlur"
                />
              </Field>

              <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" name="api_host">
                <InputField
                  id="ai-api-host"
                  class="settings-form-grid-full"
                  label="接口地址"
                  required
                  :model-value="value as string"
                  placeholder="如 https://api.deepseek.com/v1"
                  :helper-text="isMobile ? '兼容 OpenAI 格式的 API 基础地址' : ''"
                  :error="errorMessage ?? ''"
                  @update:model-value="handleChange"
                  @blur="handleBlur"
                />
              </Field>

              <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" name="api_key">
                <InputField
                  id="ai-api-key"
                  class="settings-form-grid-full"
                  label="API Key"
                  required
                  :model-value="value as string"
                  type="password"
                  placeholder="输入 API Key"
                  autocomplete="new-password"
                  :helper-text="configInfo?.api_key_masked ? `当前配置：${configInfo.api_key_masked}` : ''"
                  :error="errorMessage ?? ''"
                  @update:model-value="handleChange"
                  @blur="handleBlur"
                />
              </Field>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-1">
                <CardTitle>销售助手能力验证</CardTitle>
                <FieldHelpTip v-if="!isMobile" label="销售助手能力验证说明">使用固定无害样例验证问答提名、时间读取、会议整理与质量评估，并自动探测是否支持关闭深度思考；不会写入 CRM。</FieldHelpTip>
              </div>
              <StatusBadge
                type="generic"
                :status="verificationBadge.status"
                :label="verificationBadge.label"
                data-assistant-verification-badge
              />
            </div>
            <CardDescription class="sm:hidden">使用固定无害样例验证问答提名、完整会议流式输出与质量评估，自动探测关闭思考策略；不会写入 CRM。</CardDescription>
          </CardHeader>
          <CardContent class="space-y-4">
            <div class="text-sm" aria-live="polite">
              <p class="font-medium text-foreground">{{ assistantReady ? '当前已保存配置：销售助手能力已验证' : '当前配置尚未通过销售助手能力验证' }}</p>
              <p v-if="configInfo" class="mt-1 text-xs text-muted-foreground" data-assistant-thinking-policy>
                {{ thinkingPolicySummary }}
                <span v-if="assistantReady && configInfo.assistant_verified_at"> · 验证时间：{{ formatVerifiedAt(configInfo.assistant_verified_at) }}</span>
              </p>
              <p v-if="hasUnsavedChanges" class="mt-1 text-xs text-muted-foreground">配置已修改，请先保存，再验证已保存配置。</p>
            </div>
            <div v-if="assistantResult" role="status" aria-live="polite" data-assistant-verification-result>
              <Alert
                :variant="assistantResult.success ? 'default' : 'destructive'"
                :class="assistantResult.success ? 'tone-surface' : ''"
                :data-tone="assistantResult.success ? 'success' : undefined"
              >
                <Check v-if="assistantResult.success" class="size-4" />
                <AlertCircle v-else class="size-4" />
                <AlertDescription>
                  <p class="font-medium">{{ assistantResult.success ? '销售助手能力验证通过' : assistantFailureTitle(assistantResult.code) }}</p>
                  <p class="mt-1">{{ assistantResult.message }}</p>
                  <p class="mt-1 text-xs text-muted-foreground">
                    阶段：{{ assistantStageLabels[assistantResult.stage] }}
                    <span v-if="assistantResult.success"> · 深度思考策略：{{ thinkingPolicyDetail(assistantResult.thinking_policy) }}</span>
                    <span v-else-if="assistantResult.code"> · 原因：{{ assistantCodeLabels[assistantResult.code] }}</span>
                  </p>
                </AlertDescription>
              </Alert>
            </div>
            <div class="flex justify-end">
              <Button
                type="button"
                class="min-h-11"
                :loading="verifyingAssistant"
                :disabled="!configInfo || hasUnsavedChanges || saving || testing || verifyingAssistant"
                @click="handleAssistantVerification"
              >
                验证销售助手能力
              </Button>
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <div class="flex items-center gap-1">
              <CardTitle>连接测试</CardTitle>
              <FieldHelpTip v-if="!isMobile" label="连接测试说明">仅测接口连通性，不代表销售助手能力已就绪</FieldHelpTip>
            </div>
            <CardDescription class="sm:hidden">仅测接口连通性，不代表销售助手能力已就绪</CardDescription>
          </CardHeader>
          <CardContent class="space-y-4">
            <InputField
              id="ai-test-message"
              label="测试消息"
              :model-value="testData.test_message"
              placeholder="输入测试消息，如：帮我查询线索列表"
              @update:model-value="testData.test_message = String($event)"
            />
            <div class="flex justify-end">
              <Button type="button" variant="outline" class="min-h-11" :loading="testing" :disabled="hasUnsavedChanges || saving || verifyingAssistant" @click="handleTest">
                测试连接
              </Button>
            </div>
            <div v-if="streamingContent || testResult" class="space-y-4">
              <div v-if="testResult">
                <Alert :variant="testResult.success ? 'default' : 'destructive'">
                  <Check v-if="testResult.success" class="h-4 w-4" />
                  <AlertCircle v-else class="h-4 w-4" />
                  <AlertDescription>
                    {{ testResult.success ? '普通连接成功；请另行验证销售助手能力' : testResult.message }}
                  </AlertDescription>
                </Alert>
              </div>
              <div v-if="streamingContent" class="p-4 rounded-lg bg-muted">
                <div class="text-xs text-muted-foreground mb-2">
                  AI 回复{{ testing ? '（流式输出中...）' : '' }}：
                </div>
                <div class="text-sm whitespace-pre-wrap">{{ streamingContent }}</div>
              </div>
            </div>
          </CardContent>
        </Card>

        <div class="settings-form-actions flex flex-wrap items-center justify-between gap-3">
          <p class="m-0 text-xs text-muted-foreground">修改供应商、接口地址、模型名称或密钥后，需先点「保存配置」再重新验证。</p>
          <Button type="submit" class="min-h-11" :loading="saving" :disabled="verifyingAssistant || testing">保存配置</Button>
        </div>
      </form>
    </template>
  </SettingsContent>
</template>

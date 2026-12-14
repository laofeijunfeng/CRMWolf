<script setup lang="ts">
/**
 * LicensePanel.vue - 许可证面板组件
 *
 * 使用 ListCard 组件确保风格统一
 * 技术栈：shadcn-vue + base.css 设计令牌
 * 无障碍：所有图标按钮均有 aria-label
 */
import { ref } from 'vue'
import { Plus, Server, FileText, Download, Calendar, Hash, Loader2, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import ListCard from '@/components/crmwolf/ListCard.vue'
import type { ActionConfig } from '@/components/crmwolf/tableRowActionTypes'
import { StatusBadge } from '@/components/crmwolf'
import licenseApplicationApi, { type LicenseApplicationResponse, type LicenseType } from '@/api/licenseApplication'
import type { DeploymentInfoResponse } from '@/api/deployment'
import { toast } from 'vue-sonner'
import { handleApiError } from '@/utils/errorHandler'
import { getTodayLocalDate } from '@/utils/format'
import { LICENSE_PERMANENT_TEXT } from '@/utils/licenseStatus'
import type { StatusTone } from '@/utils/statusPresentation'

// ==================== Props & Emits ====================
interface Props {
  customerId: string
  customerName?: string | null
  licenseApplications: LicenseApplicationResponse[]
  deployments: DeploymentInfoResponse[]
  loadError?: boolean
  showDeployments?: boolean
  showLicenseApplications?: boolean
  showAddDeployment?: boolean
  canDeleteDeployment?: boolean
  canDeleteApplication?: boolean
  showApply?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  customerName: null,
  loadError: false,
  showDeployments: true,
  showLicenseApplications: true,
  showAddDeployment: true,
  canDeleteDeployment: true,
  canDeleteApplication: false,
  showApply: true
})

const emit = defineEmits<{
  'add-deployment': []
  'delete-deployment': [deploymentId: number]
  'delete-application': [applicationId: number]
  'apply': []
}>()

const downloadingApplicationId = ref<number | null>(null)

// ==================== Methods ====================
const handleAddDeployment = (): void => {
  emit('add-deployment')
}

const handleDeleteDeployment = (deploymentId: number): void => {
  emit('delete-deployment', deploymentId)
}

const handleDeleteApplication = (applicationId: number): void => {
  emit('delete-application', applicationId)
}

const handleApply = (): void => {
  emit('apply')
}

const formatCompactDate = (date: Date): string => {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}${month}${day}`
}

const sanitizeFileNamePart = (value: string): string => {
  return value.replace(/[\\/:*?"<>|]/g, '').trim()
}

const getDownloadFileName = (item: LicenseApplicationResponse): string => {
  const customerName = sanitizeFileNamePart(props.customerName ?? item.customer_name ?? '客户')
  return `私有化部署License-${customerName}_${formatCompactDate(new Date())}.docx`
}

const handleDownload = async (item: LicenseApplicationResponse): Promise<void> => {
  if (item.status !== 'ISSUED' || downloadingApplicationId.value !== null) {
    return
  }

  downloadingApplicationId.value = item.id
  try {
    const response = await licenseApplicationApi.exportDocument(item.id)
    const blob = response instanceof Blob ? response : new Blob([response])
    const url = window.URL.createObjectURL(blob)
    const link = window.document.createElement('a')

    link.href = url
    link.download = getDownloadFileName(item)
    window.document.body.appendChild(link)
    link.click()
    window.document.body.removeChild(link)
    window.URL.revokeObjectURL(url)
    toast.success('License 文件已开始下载')
  } catch (error) {
    handleApiError(error, '下载 License 文件')
  } finally {
    downloadingApplicationId.value = null
  }
}

const deploymentRowActions = (deployment: DeploymentInfoResponse): ActionConfig[] => [
  {
    id: 'delete',
    label: '删除',
    icon: Trash2,
    destructive: true,
    visible: props.canDeleteDeployment,
    handler: () => handleDeleteDeployment(deployment.id)
  }
]

const licenseApplicationRowActions = (application: LicenseApplicationResponse): ActionConfig[] => [
  {
    id: 'download',
    label: '下载 License',
    icon: Download,
    visible: application.status === 'ISSUED',
    disabled: downloadingApplicationId.value !== null,
    handler: (): void => { void handleDownload(application) }
  },
  {
    id: 'delete',
    label: '删除',
    icon: Trash2,
    destructive: true,
    separator: application.status === 'ISSUED',
    visible: props.canDeleteApplication && application.status === 'DRAFT',
    handler: () => handleDeleteApplication(application.id)
  }
]

// 永久 License 没有到期日期，不会过期。
const isExpired = (expiryDate: string | null): boolean => expiryDate !== null && expiryDate < getTodayLocalDate()

const formatExpiry = (item: LicenseApplicationResponse): string => {
  if (item.is_permanent) return LICENSE_PERMANENT_TEXT
  if (item.expiry_date === null || item.expiry_date === '') return '-'
  const date = new Date(`${item.expiry_date}T00:00:00`)
  if (Number.isNaN(date.getTime())) {
    return '-'
  }
  return date.toLocaleDateString('zh-CN')
}


// License types are categories, separate from the application workflow.
const getLicenseTypeInfo = (type: LicenseType | string): { label: string; tone: StatusTone } => {
  if (type === 'TRIAL') return { label: '试用', tone: 'info' }
  if (type === 'OFFICIAL') return { label: '正式', tone: 'info' }
  return { label: type, tone: 'neutral' }
}

// Get deployment name by ID
const getDeploymentName = (deploymentId: number | null, deployments: DeploymentInfoResponse[]): string => {
  if (deploymentId === null) {
    return '未关联'
  }
  const deployment = deployments.find(d => d.id === deploymentId)
  return deployment?.deployment_name ?? '未知部署'
}
</script>

<template>
  <div class="license-panel">
    <!-- Deployments Section -->
    <ListCard
      v-if="showDeployments"
      title="部署信息"
      :items="deployments"
      empty-text="暂无部署信息"
      :row-actions="deploymentRowActions"
    >
      <template #headerActions>
        <Button v-if="showAddDeployment" size="sm" variant="outline" @click="handleAddDeployment">
          <Plus class="w-4 h-4 mr-1" />
          新增部署
        </Button>
      </template>

      <template #itemMain="{ item }">
        <span class="font-medium text-foreground truncate">{{ item.deployment_name }}</span>
      </template>

      <template #itemMeta="{ item }">
        <span class="inline-flex items-center gap-1">
          <Server class="w-3 h-3" />
          {{ item.server_address || '-' }}
        </span>
      </template>

      <template #itemBadges="{ item }">
        <Badge
          v-if="item.is_default"
          variant="secondary"
          class="text-xs"
        >
          默认
        </Badge>
      </template>

      <template #itemActions="{ item }">
        <Button
          v-if="canDeleteDeployment"
          variant="ghost"
          size="sm"
          :aria-label="`删除部署信息 ${item.deployment_name}`"
          @click.stop="handleDeleteDeployment(item.id)"
        >
          <Trash2 class="w-4 h-4 text-danger" />
        </Button>
      </template>
    </ListCard>

    <!-- License Applications Section -->
    <ListCard
      v-if="showLicenseApplications"
      title="许可证申请"
      :items="licenseApplications"
      empty-text="该商机暂无许可证申请"
      :row-actions="licenseApplicationRowActions"
    >
      <template v-if="loadError" #empty>
        <div class="license-applications-error" role="alert">
          许可证申请加载失败
        </div>
      </template>
      <template #headerActions>
        <Button v-if="showApply" variant="outline" size="sm" @click="handleApply">
          <Plus class="w-4 h-4 mr-1" />
          新建申请
        </Button>
      </template>

      <template #itemMain="{ item }">
        <div class="flex items-center gap-2 min-w-0">
          <Hash class="w-3 h-3 shrink-0 text-muted-foreground" />
          <span class="font-medium text-foreground truncate">{{ item.application_number }}</span>
        </div>
      </template>

      <template #itemMeta="{ item }">
        <span class="inline-flex items-center gap-1">
          <Server class="w-3 h-3" />
          部署: {{ getDeploymentName(item.deployment_info_id, deployments) }}
        </span>
        <span> · </span>
        <span
          class="inline-flex items-center gap-1"
          :class="{ 'text-danger': isExpired(item.expiry_date) }"
        >
          <Calendar class="w-3 h-3" />
          到期: {{ formatExpiry(item) }}
        </span>
        <span> · 使用人数: {{ item.authorized_users }} 人</span>
        <span v-if="item.contract_name"> · </span>
        <span v-if="item.contract_name" class="inline-flex items-center gap-1">
          <FileText class="w-3 h-3" />
          合同: {{ item.contract_name }}
        </span>
        <span v-if="item.remark"> · 备注: {{ item.remark }}</span>
      </template>

      <template #itemBadges="{ item }">
        <Badge variant="status" :data-tone="getLicenseTypeInfo(item.license_type).tone" class="text-xs">
          {{ getLicenseTypeInfo(item.license_type).label }}
        </Badge>
        <StatusBadge type="licenseApplication" :status="item.status ?? ''" size="small" />
        <StatusBadge
          v-if="isExpired(item.expiry_date)"
          type="licenseStatus"
          status="expired"
          label="已过期"
          size="small"
        />
      </template>

      <template #itemActions="{ item }">
        <Tooltip v-if="item.status === 'ISSUED'">
          <TooltipTrigger as-child>
            <Button
              variant="ghost"
              size="icon"
              class="license-action-button license-action-button--primary"
              :aria-label="`下载申请 ${item.application_number} License 文件`"
              :disabled="downloadingApplicationId !== null"
              @click.stop="handleDownload(item)"
            >
              <Loader2 v-if="downloadingApplicationId === item.id" class="w-4 h-4 animate-spin" />
              <Download v-else class="w-4 h-4" />
            </Button>
          </TooltipTrigger>
          <TooltipContent side="top" align="center">下载 License</TooltipContent>
        </Tooltip>
        <Button
          v-if="canDeleteApplication && item.status === 'DRAFT'"
          variant="ghost"
          size="icon"
          class="license-action-button"
          :aria-label="`删除许可证申请 ${item.application_number}`"
          @click.stop="handleDeleteApplication(item.id)"
        >
          <Trash2 class="w-4 h-4 text-danger" />
        </Button>
      </template>
    </ListCard>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.license-panel {
  display: flex;
  flex-direction: column;
  gap: $space-4;

  @media (max-width: $bp-sm - 1) {
    gap: var(--mobile-section-gap);
  }
}

.license-action-button {
  width: 32px;
  height: 32px;
  color: hsl(var(--muted-foreground));
}

.license-action-button--primary {
  &:hover {
    color: hsl(var(--brand));
  }
}

.license-applications-error {
  width: 100%;
  font-size: var(--font-size-body);
  font-weight: 500;
  color: hsl(var(--muted-foreground));
  text-align: center;
}
</style>

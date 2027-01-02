<script setup lang="ts">
/**
 * LicensePanel.vue - 「部署环境」卡片（客户详情）与「授权」卡片（业务旅程）
 *
 * 桌面：一行一个部署环境——名称 + 默认徽标，第二行服务器地址点一下复制、授权人数；
 * 一行一份授权——申请单号 + 状态，第二行产品 · 到期日，已签发的行尾直接「下载授权」，草稿可删。
 * 移动端（< 768px）沿用分行皮肤与「···」行菜单。
 */
import { ref } from 'vue'
import { Server, FileText, Download, Calendar, Hash, KeyRound, Plus, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { DetailGroup, DetailIconButton, DetailRecordRow, DetailRowList, type DetailGroupState, type DetailTone } from '@/components/ui/detail-sheet'
import CopyableText from '@/components/crmwolf/CopyableText.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { ActionConfig } from '@/components/crmwolf/tableRowActionTypes'
import { StatusBadge } from '@/components/crmwolf'
import type { LicenseApplicationResponse, LicenseType } from '@/api/licenseApplication'
import { downloadLicenseApplication } from '@/utils/licenseDownload'
import type { DeploymentInfoResponse } from '@/api/deployment'
import { toast } from 'vue-sonner'
import { handleApiError } from '@/utils/errorHandler'
import { formatLocalDate, getTodayLocalDate } from '@/utils/format'
import { LICENSE_PERMANENT_TEXT } from '@/utils/licenseStatus'
import { getStatusPresentation, type StatusTone } from '@/utils/statusPresentation'

// ==================== Props & Emits ====================
interface Props {
  customerId: string
  customerName?: string | null
  licenseApplications: LicenseApplicationResponse[]
  deployments: DeploymentInfoResponse[]
  state?: DetailGroupState
  /** 右栏正打开的那份授权（桌面行高亮） */
  activeApplicationId?: number | string | null
  showDeployments?: boolean
  showLicenseApplications?: boolean
  showAddDeployment?: boolean
  canDeleteDeployment?: boolean
  canDeleteApplication?: boolean
  showApply?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  customerName: null,
  state: 'ready',
  activeApplicationId: null,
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
  'view-application': [application: LicenseApplicationResponse]
  'apply': []
  'retry': []
}>()

const isMobile = useMobileViewport()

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

const handleDownload = async (item: LicenseApplicationResponse): Promise<void> => {
  if (item.status !== 'ISSUED' || downloadingApplicationId.value !== null) {
    return
  }

  downloadingApplicationId.value = item.id
  try {
    await downloadLicenseApplication(item, { fallbackCustomerName: props.customerName })
    toast.success('授权文件已开始下载')
  } catch (error) {
    handleApiError(error, '下载授权文件')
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
    label: '下载授权',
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

// 永久授权没有到期日期，不会过期。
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

/** 桌面授权行次行：产品（没有就写部署）· 到期日 */
const applicationMeta = (item: LicenseApplicationResponse): string => {
  const subject = [item.product_name, item.deployment_name]
    .map(name => name?.trim() ?? '')
    .find(name => name !== '') ?? getDeploymentName(item.deployment_info_id, props.deployments)
  const expiry = item.expiry_date === null || item.expiry_date === '' ? null : new Date(`${item.expiry_date}T00:00:00`)
  const expiryText = item.is_permanent
    ? LICENSE_PERMANENT_TEXT
    : expiry === null || Number.isNaN(expiry.getTime()) ? '-' : formatLocalDate(expiry)
  return `${subject} · ${expiryText}`
}

const applicationTone = (item: LicenseApplicationResponse): DetailTone => {
  if (item.status === 'ISSUED' || item.status === 'APPROVED') return 'success'
  return getStatusPresentation('licenseApplication', item.status).tone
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
    <DetailGroup
      v-if="showDeployments"
      title="部署环境"
      :count="deployments.length"
      :icon="Server"
      tone="info"
      :state="state"
      mobile-card
      empty-text="还没有部署环境"
      :action-label="showAddDeployment ? '添加部署环境' : undefined"
      :action-icon="Plus"
      @action="handleAddDeployment"
      @retry="emit('retry')"
    >
      <DetailRowList
        :items="deployments"
        empty-text="还没有部署环境"
        unit="个部署环境"
        :row-actions="deploymentRowActions"
      >
        <template #itemMain="{ item }">
          <DetailRecordRow v-if="!isMobile" :name="item.deployment_name" :icon="Server" tone="info">
            <template #badges>
              <Badge v-if="item.is_default" variant="status" data-tone="neutral">默认</Badge>
            </template>
            <template v-if="item.server_address || item.authorized_users != null" #sub>
              <CopyableText v-if="item.server_address" variant="chip" :value="item.server_address" label="部署地址" />
              <span v-if="item.authorized_users != null">授权人数 {{ item.authorized_users }} 人</span>
            </template>
            <template v-if="canDeleteDeployment" #actions>
              <DetailIconButton
                :icon="Trash2"
                :label="`删除部署信息 ${item.deployment_name}`"
                tip="删除"
                @click="handleDeleteDeployment(item.id)"
              />
            </template>
          </DetailRecordRow>
          <span v-else class="font-medium text-foreground truncate">{{ item.deployment_name }}</span>
        </template>

        <!-- 移动端沿用分行皮肤 -->
        <template v-if="isMobile" #itemMeta="{ item }">
          <span class="inline-flex items-center gap-1">
            <Server class="w-3 h-3" aria-hidden="true" />
            {{ item.server_address || '-' }}
          </span>
        </template>

        <template v-if="isMobile" #itemBadges="{ item }">
          <Badge
            v-if="item.is_default"
            variant="secondary"
            class="text-xs"
          >
            默认
          </Badge>
        </template>
      </DetailRowList>
    </DetailGroup>

    <DetailGroup
      v-if="showLicenseApplications"
      title="授权"
      :count="licenseApplications.length"
      :icon="KeyRound"
      tone="success"
      :state="state"
      mobile-card
      empty-text="还没有授权"
      :action-label="showApply ? '添加授权' : undefined"
      :action-icon="Plus"
      @action="handleApply"
      @retry="emit('retry')"
    >
      <DetailRowList
        :items="licenseApplications"
        empty-text="还没有授权"
        unit="份授权"
        :row-interactive="!isMobile"
        :highlighted-item-id="activeApplicationId"
        :row-actions="licenseApplicationRowActions"
        @row-click="emit('view-application', $event)"
      >
        <template v-if="state === 'error'" #empty>
          <div class="license-applications-error" role="alert">
            授权加载失败
          </div>
        </template>

        <template #itemMain="{ item }">
          <DetailRecordRow
            v-if="!isMobile"
            :name="item.application_number"
            mono
            :icon="KeyRound"
            :tone="applicationTone(item)"
            :sub="applicationMeta(item)"
            chevron
          >
            <template #badges>
              <StatusBadge type="licenseApplication" :status="item.status ?? ''" size="small" />
              <StatusBadge v-if="isExpired(item.expiry_date)" type="licenseStatus" status="expired" label="已过期" size="small" />
            </template>
            <template v-if="item.status === 'ISSUED' || (canDeleteApplication && item.status === 'DRAFT')" #actions>
              <Button
                v-if="item.status === 'ISSUED'"
                type="button"
                variant="soft"
                size="sm"
                :aria-label="`下载授权 ${item.application_number}`"
                :loading="downloadingApplicationId === item.id"
                :disabled="downloadingApplicationId !== null"
                @click="handleDownload(item)"
              >
                <Download aria-hidden="true" />
                下载授权
              </Button>
              <DetailIconButton
                v-if="canDeleteApplication && item.status === 'DRAFT'"
                :icon="Trash2"
                :label="`删除授权申请 ${item.application_number}`"
                tip="删除"
                @click="handleDeleteApplication(item.id)"
              />
            </template>
          </DetailRecordRow>
          <div v-else class="flex items-center gap-2 min-w-0">
            <Hash class="w-3 h-3 shrink-0 text-muted-foreground" aria-hidden="true" />
            <span class="font-medium text-foreground truncate">{{ item.application_number }}</span>
          </div>
        </template>

        <!-- 移动端沿用分行皮肤 -->
        <template v-if="isMobile" #itemMeta="{ item }">
          <span class="inline-flex items-center gap-1">
            <Server class="w-3 h-3" aria-hidden="true" />
            部署: {{ getDeploymentName(item.deployment_info_id, deployments) }}
          </span>
          <span> · </span>
          <span
            class="inline-flex items-center gap-1"
            :class="{ 'text-danger': isExpired(item.expiry_date) }"
          >
            <Calendar class="w-3 h-3" aria-hidden="true" />
            到期: {{ formatExpiry(item) }}
          </span>
          <span> · 使用人数: {{ item.authorized_users }} 人</span>
          <span v-if="item.contract_name"> · </span>
          <span v-if="item.contract_name" class="inline-flex items-center gap-1">
            <FileText class="w-3 h-3" aria-hidden="true" />
            合同: {{ item.contract_name }}
          </span>
          <span v-if="item.remark"> · 备注: {{ item.remark }}</span>
        </template>

        <template v-if="isMobile" #itemBadges="{ item }">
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
      </DetailRowList>
    </DetailGroup>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

// 根元素只为承载宿主的 v-show：桌面不生成盒子，分组直接参与宿主列的排布；
// 移动端恢复成列容器，两张卡片之间保持原有的移动端分组间距
.license-panel {
  display: contents;

  @media (max-width: $bp-sm - 1) {
    display: flex;
    flex-direction: column;
    gap: var(--mobile-section-gap);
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

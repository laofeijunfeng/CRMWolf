<script setup lang="ts">
/**
 * LicenseApplicationDetailContent - 授权（License 申请）详情正文（旅程右栏内嵌）
 *
 * 与其它交易单据同一个纸面版面：抬头（申请单号 · 客户 · 部署 / 状态徽标 / 授权人数）→ 信息条四格 →
 * 字段网格（授权信息）→ 审批进度 → 档案 → 底栏（下载 License / 删除）。
 * 只从旅程详情的「授权」入口行进入（桌面）；手机端仍由 LicensePanel 的行内操作承担。
 */
import { computed, ref, watch } from 'vue'
import { Download, RefreshCw, Trash2 } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ScrollArea } from '@/components/ui/scroll-area'
import {
  DetailFieldTable,
  DetailGroup,
  DetailHero,
  DetailInfoStrip,
  DetailRecordMeta,
  DetailSheetFooter,
  DetailSheetHead,
  DetailSheetKpiBox,
  DetailSheetSkeleton,
  type DetailInfoItem,
  type SpecTableItem,
} from '@/components/ui/detail-sheet'
import CopyableText from '@/components/crmwolf/CopyableText.vue'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import { RefreshProgressBar } from '@/components/crmwolf'
import ApprovalProcessGeneric from '@/components/ApprovalProcessGeneric.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { useUserStore } from '@/stores/user'
import licenseApplicationApi, { type LicenseApplicationResponse } from '@/api/licenseApplication'
import { handleApiError } from '@/utils/errorHandler'
import { confirmDelete } from '@/utils/confirmDialog'
import { downloadBlob } from '@/utils/downloadBlob'
import { formatLocalDate } from '@/utils/format'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'

interface Props {
  applicationId: number | null
  /** 入口行点进来时已有一条记录：先用它铺版面，再按 id 取权威详情 */
  application?: LicenseApplicationResponse | null
  /** 财务权：草稿可删（与旅程详情里的删除门控同一个来源） */
  canDelete?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  application: null,
  canDelete: false,
})

const emit = defineEmits<{
  refresh: []
  close: []
  /** 删除成功：宿主退回旅程并刷新 */
  deleted: []
}>()

const userStore = useUserStore()
const isMobile = useMobileViewport()

const detail = ref<LicenseApplicationResponse | null>(props.application)
const loading = ref<boolean>(false)
const loadError = ref<FeedbackError | null>(null)
const downloading = ref<boolean>(false)
const deleting = ref<boolean>(false)
let requestSequence = 0

const fetchDetail = async (): Promise<void> => {
  const id = props.applicationId
  if (id === null) {
    detail.value = null
    return
  }
  const sequence = ++requestSequence
  loading.value = true
  loadError.value = null
  try {
    const data = await licenseApplicationApi.getApplication(id)
    if (sequence !== requestSequence) return
    detail.value = data
  } catch (error) {
    if (sequence !== requestSequence) return
    loadError.value = toFeedbackError(error, '授权详情')
  } finally {
    if (sequence === requestSequence) loading.value = false
  }
}

watch(() => props.applicationId, () => { void fetchDetail() }, { immediate: true })

const currentUserId = computed<string>(() => String(userStore.userInfo?.id ?? ''))

const title = computed<string>(() => {
  const current = detail.value
  if (current === null) return '授权详情'
  const product = current.product_name?.trim()
  return product !== undefined && product !== '' ? product : current.application_number
})

const typeLabel = computed<string>(() => (detail.value?.license_type === 'TRIAL' ? '试用' : '正式'))
const typeTone = 'info'

const expiryDate = computed<string>(() => {
  const current = detail.value
  if (current === null || current.is_permanent) return ''
  return current.expiry_date ?? ''
})

const isExpired = computed<boolean>(() => {
  const date = expiryDate.value
  return date !== '' && date < new Date().toISOString().slice(0, 10)
})

const formatExpiry = (value: string): string => {
  const date = new Date(`${value}T00:00:00`)
  return Number.isNaN(date.getTime()) ? value : formatLocalDate(date)
}

const infoItems = computed<DetailInfoItem[]>(() => {
  const current = detail.value
  if (current === null) return []
  return [
    { key: 'type', label: '授权类型', value: typeLabel.value },
    { key: 'users', label: '授权人数', value: `${current.authorized_users} 人` },
    {
      key: 'expiry',
      label: '到期',
      value: current.is_permanent ? '永久' : (expiryDate.value === '' ? '-' : formatExpiry(expiryDate.value)),
      sub: current.is_permanent || expiryDate.value === '' ? null : (isExpired.value ? '已过期' : '按到期日'),
      subTone: isExpired.value ? 'danger' : undefined,
    },
    { key: 'status', label: '审批', value: null },
  ]
})

const text = (value: string | null | undefined): string => {
  const trimmed = value?.trim()
  return trimmed === undefined || trimmed === '' ? '-' : trimmed
}

const fieldItems = computed<SpecTableItem[]>(() => {
  const current = detail.value
  if (current === null) return []
  return [
    { key: 'application_number', label: '申请单号', value: current.application_number, mono: true },
    { key: 'customer_name', label: '客户', value: text(current.customer_name) },
    { key: 'product_name', label: '产品', value: text(current.product_name) },
    { key: 'deployment_name', label: '部署环境', value: text(current.deployment_name) },
    { key: 'contract_name', label: '关联合同', value: text(current.contract_name) },
    { key: 'license_type', label: '授权类型', value: typeLabel.value },
    { key: 'authorized_users', label: '使用人数', value: `${current.authorized_users} 人` },
    {
      key: 'expiry_date',
      label: '到期日期',
      value: current.is_permanent ? '永久' : (expiryDate.value === '' ? '-' : formatExpiry(expiryDate.value)),
    },
    { key: 'enterprise_id', label: '企业标识', value: text(current.enterprise_id), mono: true },
    { key: 'supported_modules', label: '支持模块', value: text(current.supported_modules) },
    { key: 'server_license_code', label: '服务端授权码', value: text(current.server_license_code), mono: true, wide: true },
    { key: 'client_license_code', label: '客户端授权码', value: text(current.client_license_code), mono: true, wide: true },
    { key: 'license_code', label: 'License 授权码', value: text(current.license_code), mono: true, wide: true },
    { key: 'remark', label: '备注', value: text(current.remark), wide: true },
  ]
})

const formatDateTime = (value: string | null | undefined): string => {
  const trimmed = value?.trim()
  if (trimmed === undefined || trimmed === '') return '-'
  const date = new Date(trimmed)
  if (Number.isNaN(date.getTime())) return '-'
  const pad = (n: number): string => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

const canDownload = computed<boolean>(() => detail.value?.status === 'ISSUED')
const canRemove = computed<boolean>(() => detail.value?.status === 'DRAFT' && props.canDelete)
const isSubmitter = computed<boolean>(() => detail.value?.applicant_id === currentUserId.value)

const handleApprovalChange = (): void => {
  void fetchDetail()
  emit('refresh')
}

const fileName = computed<string>(() => `License-${detail.value?.application_number ?? ''}.docx`)

const handleDownload = async (): Promise<void> => {
  const current = detail.value
  if (current === null || downloading.value) return
  downloading.value = true
  try {
    const blob = await licenseApplicationApi.exportDocument(current.id)
    downloadBlob(blob instanceof Blob ? blob : new Blob([blob]), fileName.value)
    toast.success('License 文件已开始下载')
  } catch (error) {
    handleApiError(error, '下载 License 文件')
  } finally {
    downloading.value = false
  }
}

const handleDelete = async (): Promise<void> => {
  const current = detail.value
  if (current === null || deleting.value) return
  const confirmed = await confirmDelete(`授权"${current.application_number}"`)
  if (!confirmed) return
  deleting.value = true
  try {
    await licenseApplicationApi.deleteApplication(current.id)
    toast.success('授权已删除')
    emit('deleted')
  } catch (error) {
    handleApiError(error, '删除授权')
  } finally {
    deleting.value = false
  }
}
</script>

<template>
  <div class="license-detail-content flex min-h-0 flex-1 flex-col bg-card">
    <DetailSheetHead>
      <DetailHero :title="title" :initial="title.charAt(0)">
        <template v-if="detail" #facts>
          <span class="contents">
            <CopyableText :value="detail.application_number" label="申请单号" />
          </span>
          <span v-if="detail.customer_name">{{ detail.customer_name }}</span>
          <span v-if="detail.deployment_name">{{ detail.deployment_name }}</span>
        </template>
        <template v-if="detail" #badge>
          <StatusBadge type="licenseApplication" :status="detail.status" />
          <Badge variant="status" :data-tone="typeTone">{{ typeLabel }}</Badge>
        </template>
        <template v-if="detail" #kpi>
          <DetailSheetKpiBox label="授权人数" :value="`${detail.authorized_users} 人`" />
        </template>
      </DetailHero>
    </DetailSheetHead>

    <ScrollArea class="flex-1">
      <RefreshProgressBar :active="loading && Boolean(detail)" label="正在刷新授权详情…" />
      <div class="flex flex-col gap-space-6 max-sm:gap-space-4 p-space-6">
        <DetailSheetSkeleton v-if="loading && detail === null" :cards="2" />

        <ErrorState
          v-else-if="loadError !== null"
          :variant="loadError.variant ?? 'error'"
          :title="loadError.title"
          :description="loadError.description"
        >
          <template #action>
            <Button variant="outline" type="button" @click="fetchDetail">
              <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
              重新加载
            </Button>
          </template>
        </ErrorState>

        <template v-else-if="detail">
          <DetailInfoStrip :items="infoItems">
            <template #value-status>
              <StatusBadge type="licenseApplication" :status="detail.status" size="small" />
            </template>
          </DetailInfoStrip>

          <div class="flex min-w-0 flex-col">
            <DetailGroup title="授权信息" data-testid="license-info-fields">
              <DetailFieldTable :items="fieldItems" />
            </DetailGroup>

            <DetailGroup title="审批进度">
              <ApprovalProcessGeneric
                :compact="!isMobile"
                entity-type="LICENSE"
                :entity-id="detail.id"
                :is-submitter="isSubmitter"
                @submitted="handleApprovalChange"
                @approved="handleApprovalChange"
                @rejected="handleApprovalChange"
                @withdrawn="handleApprovalChange"
                @resubmit="handleApprovalChange"
              />
            </DetailGroup>

            <!-- 档案：什么时候建、改、批——字段表底下一行，不再单独成组 -->
            <DetailRecordMeta v-if="detail">
              <span>创建 · {{ formatDateTime(detail.created_time) }}</span>
              <span class="record-meta__sep" aria-hidden="true">·</span>
              <span>最后修改 {{ formatDateTime(detail.last_modified_time) }}</span>
              <template v-if="detail.approved_time !== null && detail.approved_time.trim() !== ''">
                <span class="record-meta__sep" aria-hidden="true">·</span>
                <span>审批 {{ formatDateTime(detail.approved_time) }}</span>
              </template>
            </DetailRecordMeta>
          </div>
        </template>
      </div>
    </ScrollArea>

    <DetailSheetFooter
      v-if="canDownload || canRemove"
      class="license-sheet-footer gap-space-2 border-t border-hairline bg-card px-space-6 py-space-4"
    >
      <Button v-if="canDownload" variant="outline" type="button" :disabled="downloading" @click="handleDownload">
        <Download class="h-3.5 w-3.5" aria-hidden="true" />
        {{ downloading ? '下载中...' : '下载 License' }}
      </Button>
      <Button v-if="canRemove" variant="outline-danger" type="button" :disabled="deleting" @click="handleDelete">
        <Trash2 class="h-3.5 w-3.5" aria-hidden="true" />
        删除
      </Button>
    </DetailSheetFooter>
  </div>
</template>

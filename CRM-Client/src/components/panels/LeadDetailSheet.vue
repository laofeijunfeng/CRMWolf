<script setup lang="ts">
/**
 * LeadDetailSheet.vue - 线索详情抽屉组件
 *
 * 基于 MASTER.md §6.6 布局架构：
 * - 使用 shadcn-vue Sheet 组件
 * - 宽度：右侧 2/3（66.67%）
 * - V2 Design Tokens
 *
 * 包含：
 * - 基本信息卡片
 * - 跟进记录列表
 * - 添加跟进记录 Dialog
 * - 编辑线索 Dialog
 */
import { computed, nextTick, ref, reactive, watch, type ComponentPublicInstance } from 'vue'
import { handleApiError } from '@/utils/errorHandler'
import { formatProductIntentName } from '@/utils/productIntent'
import { toast } from 'vue-sonner'
import {
  Box,
  Building2,
  Compass,
  ListFilter,
  ListChecks,
  MoreHorizontal,
  MapPin,
  MessageSquare,
  Phone,
  Plus,
  RefreshCw,
  User,
} from 'lucide-vue-next'
import LeadFormDialog from '@/components/LeadFormDialog.vue'
import { getAcquisitionSourceDisplayName } from '@/schemas/acquisition-source'
import LeadConvertDialog from '@/components/LeadConvertDialog.vue'
import {
  DetailFieldTable,
  DetailGroup,
  DetailHero,
  DetailInfoStrip,
  DetailSheetAddMenu,
  DetailSheetBar,
  DetailRecordMeta,
  DetailSheetFooter,
  DetailSheetHead,
  DetailSheetKpiBox,
  DetailSheetSkeleton,
  DetailSheetSurface,
  MobileDetailBar,
  PersonRow,
  type DetailInfoItem,
  type DetailSheetAddMenuItem,
  type SpecTableItem,
} from '@/components/ui/detail-sheet'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { ScrollArea } from '@/components/ui/scroll-area'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter
} from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import AddToCampaignDialog from '@/components/campaigns/AddToCampaignDialog.vue'
import EntityCampaignBacklinkBar from '@/components/campaigns/EntityCampaignBacklinkBar.vue'
import EntityCollaborationTodosGroup from '@/components/todo/EntityCollaborationTodosGroup.vue'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import CopyableText from '@/components/crmwolf/CopyableText.vue'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import {
  DateField,
  PersonAvatar,
  RefreshProgressBar,
  SegmentedChoiceControl,
  TextareaField,
} from '@/components/crmwolf'
import MobileAttributeCard, {
  type MobileAttributeAudit,
  type MobileAttributeItem,
  type MobileAttributeTile,
} from '@/components/crmwolf/MobileAttributeCard.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import FollowUpList from '@/components/FollowUpList.vue'
import { leadApi, type LeadDetail, type LeadFollowUp, type LeadFollowUpCreate } from '@/api/lead'
import { useUserStore } from '@/stores/user'
import { formatDateRelative, formatLocalDate } from '@/utils/format'

// ==================== Props & Emits ====================
interface Props {
  leadId: string | null
  visible: boolean
  elevated?: boolean
}

const props = defineProps<Props>()
const emit = defineEmits<{
  'update:visible': [value: boolean]
  'refresh': []
}>()

const userStore = useUserStore()
const isMobile = useMobileViewport()
const addToCampaignOpen = ref(false)
const campaignBacklinkRef = ref<{ refresh: () => Promise<void> } | null>(null)
const leadTodosGroupRef = ref<{ refresh: () => Promise<void>; openMobileCreate: () => void } | null>(null)
const mobileAddItems: DetailSheetAddMenuItem[] = [
  { id: 'follow-up', label: '跟进', icon: MessageSquare },
  { id: 'collaboration-todo', label: '协作待办', icon: ListChecks },
]
const handleMobileAddSelect = (id: string): void => {
  if (id === 'collaboration-todo') {
    leadTodosGroupRef.value?.openMobileCreate()
    return
  }
  showFollowUpDialog()
}
const leadMobileTiles = computed<MobileAttributeTile[]>(() => {
  if (!leadData.value) return []
  return [
    { key: 'source', label: '线索来源', value: getAcquisitionSourceDisplayName(leadData.value), icon: Compass, emphasis: true },
    { key: 'owner', label: '负责人', value: leadData.value.owner_info?.name, icon: User, emphasis: true },
    { key: 'product', label: '产品', value: formatProductIntentName(leadData.value), icon: Box },
    { key: 'city', label: '所在城市', value: leadData.value.city, icon: MapPin },
  ]
})

const leadMobileItems = computed<MobileAttributeItem[]>(() => {
  if (!leadData.value) return []
  const rawPhone = leadData.value.contact_phone?.trim() ?? ''
  const telHref = rawPhone ? `tel:${rawPhone.replace(/\s+/g, '')}` : undefined
  return [
    { key: 'contact_name', label: '联系人', value: leadData.value.contact_name, icon: User },
    { key: 'contact_phone', label: '联系电话', value: leadData.value.contact_phone, icon: Phone, mono: true, href: telHref },
    { key: 'company_scale', label: '公司规模', value: leadData.value.company_scale, icon: Building2 },
  ]
})

const leadMobileAudit = computed<MobileAttributeAudit | null>(() => {
  if (!leadData.value) return null
  return {
    creator: leadData.value.creator_info?.name,
    createdAt: formatDate(leadData.value.created_time),
  }
})

// ==================== 纸面抽屉（桌面）====================
const leadFacts = computed<string[]>(() => {
  if (!leadData.value) return []
  const ownerName = leadData.value.owner_info?.name
  return [
    getAcquisitionSourceDisplayName(leadData.value),
    leadData.value.city ?? '',
    ownerName !== undefined && ownerName !== '' ? ownerName : '待分配',
  ]
})

const leadInfoItems = computed<DetailInfoItem[]>(() => {
  if (!leadData.value) return []
  const latestFollowUp = followUps.value[followUps.value.length - 1]
  const nextFollowTime = latestFollowUp?.next_follow_time ?? ''
  const nextFollowAt = nextFollowTime !== '' ? new Date(nextFollowTime) : null
  const nextFollowDisplay = nextFollowAt !== null && !Number.isNaN(nextFollowAt.getTime())
    ? formatLocalDate(nextFollowAt)
    : '-'
  return [
    {
      key: 'recent_follow',
      label: '最近跟进',
      value: latestFollowUp ? formatDateRelative(latestFollowUp.created_time) : '-',
      sub: latestFollowUp?.method,
    },
    { key: 'next_follow', label: '下次跟进', value: nextFollowDisplay, sub: latestFollowUp?.next_action },
    { key: 'contact', label: '联系人', value: leadData.value.contact_name },
    { key: 'company_scale', label: '公司规模', value: leadData.value.company_scale },
  ]
})

/** 档案 = 基本信息之外的属性；创建人 / 时间收成字段表底下的记录信息行 */
const leadArchiveItems = computed<SpecTableItem[]>(() => {
  if (!leadData.value) return []
  return [
    { key: 'source', label: '线索来源', value: getAcquisitionSourceDisplayName(leadData.value) },
    { key: 'product', label: '产品', value: formatProductIntentName(leadData.value) },
    { key: 'city', label: '所在城市', value: leadData.value.city },
    { key: 'owner', label: '负责人' },
    { key: 'version', label: '版本', value: `v${leadData.value.version}` },
  ]
})

// ==================== State ====================
const loading = ref(false)
const leadData = ref<LeadDetail | null>(null)
const followUps = ref<LeadFollowUp[]>([])
const followUpListContainerRef = ref<ComponentPublicInstance | HTMLElement | null>(null)
let latestFetchRequestId = 0

// 添加跟进弹窗
const followUpDialogOpen = ref(false)
const followUpSubmitting = ref(false)
const followUpForm = reactive({
  method: '电话',
  content: '',
  next_follow_time: '',
  next_action: ''
})
const followUpMethodOptions: { value: string; label: string }[] = [
  { value: '电话', label: '电话' },
  { value: '微信', label: '微信' },
  { value: '拜访', label: '拜访' },
  { value: '邮件', label: '邮件' },
  { value: '其他', label: '其他' }
]

// 编辑弹窗
const showEditDialog = ref(false)

// 转化为客户弹窗
const showConvertDialog = ref(false)

const handleEditSuccess = (): void => {
  // 刷新 Sheet 内部数据（遵循 UX Feedback: Submit Feedback）
  fetchLeadDetail()
  // 同时通知父组件刷新列表（保持一致性）
  emit('refresh')
}

// ==================== Methods ====================
const scrollFollowUpsToBottom = async (): Promise<void> => {
  await nextTick()
  const target = followUpListContainerRef.value
  const container = target instanceof HTMLElement
    ? target
    : target?.$el instanceof HTMLElement
      ? target.$el
      : null
  if (container !== null) {
    container.scrollTop = container.scrollHeight
  }
}

const fetchLeadDetail = async (options: { scrollToBottom?: boolean } = {}): Promise<void> => {
  const leadId = props.leadId
  if (leadId == null) return

  const requestId = latestFetchRequestId + 1
  latestFetchRequestId = requestId
  const showSkeleton = leadData.value === null || leadData.value.id !== leadId
  if (showSkeleton) {
    loading.value = true
  }
  let succeeded = false
  try {
    const res = await leadApi.getLeadDetail(leadId)
    if (requestId !== latestFetchRequestId) return
    leadData.value = res
    followUps.value = res.follow_ups ?? []
    succeeded = true
  } catch (error) {
    if (requestId !== latestFetchRequestId) return
    handleApiError(error, '获取线索详情')
  } finally {
    if (requestId === latestFetchRequestId) {
      loading.value = false
    }
  }
  if (succeeded && options.scrollToBottom === true && requestId === latestFetchRequestId) {
    await scrollFollowUpsToBottom()
  }
}

// ==================== 操作方法 ====================
const handleConvert = (): void => {
  if (!leadData.value) return
  showConvertDialog.value = true
}

const handleConvertSuccess = (): void => {
  // 关闭 Sheet
  closeSheet()
  // 通知父组件刷新列表
  emit('refresh')
}

// ==================== 添加跟进 ====================
const showFollowUpDialog = (): void => {
  // 设置默认下次跟进时间（3天后）
  const threeDaysLater = new Date()
  threeDaysLater.setDate(threeDaysLater.getDate() + 3)

  Object.assign(followUpForm, {
    method: '电话',
    content: '',
    next_follow_time: formatDateForInput(threeDaysLater),
    next_action: ''
  })
  followUpDialogOpen.value = true
}

const handleFollowUpSubmit = async (): Promise<void> => {
  const leadId = props.leadId
  const content = followUpForm.content.trim()
  if (leadId == null || content.length === 0) {
    toast.error('请输入跟进内容')
    return
  }

  followUpSubmitting.value = true
  try {
    const data: LeadFollowUpCreate = {
      content,
      method: followUpForm.method,
      next_follow_time: followUpForm.next_follow_time.length > 0 ? followUpForm.next_follow_time : null,
      next_action: followUpForm.next_action.length > 0 ? followUpForm.next_action : null
    }
    await leadApi.addFollowUp(leadId, data)
    toast.success('跟进记录添加成功')
    followUpDialogOpen.value = false
    await fetchLeadDetail({ scrollToBottom: true })
  } catch (error) {
    handleApiError(error, '添加跟进')
  } finally {
    followUpSubmitting.value = false
  }
}

// ==================== 删除跟进 ====================
const handleFollowUpDelete = async (followUp: { id: number }): Promise<void> => {
  const leadId = props.leadId
  if (leadId == null) return

  try {
    await leadApi.deleteFollowUp(leadId, followUp.id)
    toast.success('跟进记录删除成功')
    await fetchLeadDetail()
  } catch (error) {
    handleApiError(error, '删除跟进')
  }
}

const closeSheet = (): void => {
  emit('update:visible', false)
}

// ==================== 格式化函数 ====================
const formatDate = (dateStr: string | undefined): string => {
  if (dateStr == null || dateStr.length === 0) return '-'
  const date = new Date(dateStr)
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  const hours = String(date.getHours()).padStart(2, '0')
  const minutes = String(date.getMinutes()).padStart(2, '0')
  return `${year}-${month}-${day} ${hours}:${minutes}`
}

const formatDateForInput = (date: Date): string => {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

const mapLeadStatus = (status: number): string => {
  const map: Record<number, 'new' | 'following' | 'converted' | 'invalid'> = {
    0: 'new',
    1: 'following',
    2: 'converted',
    3: 'invalid'
  }
  return map[status] ?? String(status)
}

// ==================== Watch ====================
watch(
  () => [props.visible, props.leadId] as const,
  ([visible, leadId], previous): void => {
    const wasVisible = previous?.[0] ?? false
    const previousLeadId = previous?.[1] ?? null
    if (visible && leadId != null && (!wasVisible || leadId !== previousLeadId)) {
      void fetchLeadDetail({ scrollToBottom: true })
    }
  },
  { immediate: true }
)
</script>

<template>
  <!-- 线索详情抽屉 -->
  <DetailSheetSurface :open="visible" v-bind="elevated ? { elevated: true } : {}" @update:open="$emit('update:visible', $event)">
      <!-- 移动端统一详情顶栏（仅 < 768px 展示） -->
      <MobileDetailBar
        title="线索详情"
        @back="$emit('update:visible', false)"
      >
        <template v-if="leadData" #right>
          <DetailSheetAddMenu :items="mobileAddItems" @select="handleMobileAddSelect" />
        </template>
      </MobileDetailBar>

      <!-- 桌面关闭行：行首「×」+ 发丝线，所有一级抽屉同一格 -->
      <DetailSheetBar close-label="关闭线索详情" @close="$emit('update:visible', false)">
        <template v-if="leadData" #extra>
          <DropdownMenu>
            <DropdownMenuTrigger as-child>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                class="size-control-sm rounded-pill text-muted-foreground hover:text-foreground"
                aria-label="更多操作"
                data-testid="lead-detail-more-btn"
              >
                <MoreHorizontal class="size-4" aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" class="min-w-menu">
              <DropdownMenuItem data-testid="lead-detail-add-campaign" @select="addToCampaignOpen = true">
                <ListFilter class="size-4 text-brand" aria-hidden="true" />
                加入专题清单
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </template>
      </DetailSheetBar>

      <!-- 桌面顶栏：抽屉本体即唯一白卡，顶栏不再叠卡（< 768px 由移动顶栏与移动摘要卡承担） -->
      <DetailSheetHead>
        <DetailHero
          :title="leadData?.lead_name || '线索详情'"
          :initial="leadData?.lead_name?.charAt(0) || '线'"
          :facts="leadFacts"
        >
          <template v-if="leadData" #badge>
            <StatusBadge type="lead" :status="mapLeadStatus(leadData.status)" />
          </template>
          <template v-if="leadData" #kpi>
            <DetailSheetKpiBox label="跟进次数" :value="followUps.length" />
          </template>
        </DetailHero>
      </DetailSheetHead>

      <!-- Content -->
      <ScrollArea class="flex-1">
        <!-- 刷新条挂在滚动区最外层：高 0 的锚点不进主体的 flex gap，抬头与信息条之间不留空 -->
        <RefreshProgressBar :active="loading && Boolean(leadData)" label="正在刷新线索详情…" />
        <div class="lead-detail-sheet__body relative flex h-full flex-col gap-space-6 max-sm:gap-space-4 p-space-6">
          <!-- 加载骨架屏 -->
          <template v-if="loading && !leadData">
            <DetailSheetSkeleton :cards="2" />
          </template>
          <template v-else-if="leadData">
            <!-- 进行中专题清单反显条 -->
            <EntityCampaignBacklinkBar
              ref="campaignBacklinkRef"
              entity-type="LEAD"
              :entity-id="leadData.public_id || leadId"
              @navigate="closeSheet"
            />
            <!-- 移动端 v2 统一 Hero 摘要卡（仅 < 768px 展示） -->
            <section class="lead-mobile-hero mobile-detail-hero" aria-label="线索摘要">
              <div class="mobile-detail-hero__head">
                <Avatar class="mobile-detail-hero__avatar" aria-hidden="true">
                  <AvatarFallback>{{ leadData.lead_name?.charAt(0) || '线' }}</AvatarFallback>
                </Avatar>
                <div class="mobile-detail-hero__heading">
                  <h2 class="mobile-detail-hero__title">
                    {{ leadData.lead_name || '线索详情' }}
                  </h2>
                  <div class="mobile-detail-hero__meta">
                    <StatusBadge type="lead" :status="mapLeadStatus(leadData.status)" />
                    <span v-if="leadData.city">{{ leadData.city }}</span>
                  </div>
                </div>
              </div>
              <div class="mobile-detail-hero__kpis mobile-detail-hero__kpis--two">
                <div class="mobile-detail-hero__kpi">
                  <span class="mobile-detail-hero__kpi-label">跟进次数</span>
                  <span class="mobile-detail-hero__kpi-value">
                    {{ followUps.length }}
                  </span>
                </div>
                <div class="mobile-detail-hero__kpi">
                  <span class="mobile-detail-hero__kpi-label">负责人</span>
                  <span class="mobile-detail-hero__kpi-value">
                    {{ leadData.owner_info?.name || '待分配' }}
                  </span>
                </div>
              </div>
            </section>

            <!-- 移动端属性卡（桌面由信息条与档案分组承担） -->
            <MobileAttributeCard
              v-if="isMobile"
              title="基本信息"
              :tiles="leadMobileTiles"
              :items="leadMobileItems"
              :audit="leadMobileAudit"
            />

            <!-- 桌面纸面骨架：信息条 + 单栏分组（联系人 → 跟进记录 → 档案） -->
            <template v-if="!isMobile">
              <DetailInfoStrip :items="leadInfoItems" />

              <div class="flex min-w-0 flex-col">
                <DetailGroup title="联系人">
                  <PersonRow
                    :name="leadData.contact_name"
                    :initial="leadData.contact_name?.charAt(0)"
                  >
                    <template v-if="leadData.contact_phone" #trailing>
                      <CopyableText :value="leadData.contact_phone" label="联系电话" />
                    </template>
                  </PersonRow>
                </DetailGroup>

                <DetailGroup
                  title="跟进记录"
                  :count="followUps.length"
                >
                  <template #action>
                    <Tooltip>
                      <TooltipTrigger as-child>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-sm"
                          aria-label="添加跟进"
                          @click="showFollowUpDialog"
                        >
                          <Plus class="h-4 w-4" aria-hidden="true" />
                        </Button>
                      </TooltipTrigger>
                      <TooltipContent>添加跟进</TooltipContent>
                    </Tooltip>
                  </template>
                  <div ref="followUpListContainerRef" class="lead-follow-ups max-h-[400px] overflow-y-auto">
                    <FollowUpList
                      :follow-ups="followUps"
                      :loading="false"
                      :current-user-id="String(userStore.userInfo?.id)"
                      @delete="handleFollowUpDelete"
                    />
                  </div>
                </DetailGroup>

                <EntityCollaborationTodosGroup
                  ref="leadTodosGroupRef"
                  entity-type="LEAD"
                  :entity-id="leadData.public_id || String(leadId ?? '')"
                  :entity-label="leadData.lead_name || '线索'"
                  @changed="emit('refresh')"
                />

                <DetailGroup title="档案">
                  <DetailFieldTable :items="leadArchiveItems">
                    <template #value-owner>
                      <PersonAvatar
                        :name="leadData.owner_info?.name"
                        :avatar-url="leadData.owner_info?.avatar_url"
                        :seed="leadData.owner_info?.id ?? leadData.owner_id"
                      />
                    </template>
                  </DetailFieldTable>
                  <!-- 记录信息：谁创建、什么时候 -->
                  <DetailRecordMeta v-if="leadData" offset>
                    <span class="record-meta__who">
                      <PersonAvatar
                        :name="leadData.creator_info?.name"
                        :avatar-url="leadData.creator_info?.avatar_url"
                        :seed="leadData.creator_info?.id ?? leadData.creator_id"
                      />
                    </span>
                    <span>创建 · {{ formatDate(leadData.created_time) }}</span>
                    <span class="record-meta__sep" aria-hidden="true">·</span>
                    <span>最后修改 {{ formatDate(leadData.last_modified_time) }}</span>
                  </DetailRecordMeta>
                </DetailGroup>
              </div>
            </template>

            <!-- 移动端跟进记录卡（桌面由「跟进记录」分组承担） -->
            <section v-else class="lead-followup-card">
              <header class="flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3">
                <h3 class="m-0 text-body font-semibold text-foreground">跟进记录</h3>
                <Button variant="outline" size="sm" @click="showFollowUpDialog">
                  <Plus class="h-3.5 w-3.5" aria-hidden="true" />
                  添加跟进
                </Button>
              </header>
              <div ref="followUpListContainerRef" class="max-h-[400px] overflow-y-auto">
                <FollowUpList
                  :follow-ups="followUps"
                  :loading="false"
                  :current-user-id="String(userStore.userInfo?.id)"
                  @delete="handleFollowUpDelete"
                />
              </div>
            </section>
            <EntityCollaborationTodosGroup
              v-if="isMobile && leadData"
              ref="leadTodosGroupRef"
              entity-type="LEAD"
              :entity-id="leadData.public_id || String(leadId ?? '')"
              :entity-label="leadData.lead_name || '线索'"
              @changed="emit('refresh')"
            />
          </template>

          <!-- 错误状态 -->
          <div v-else class="flex flex-col min-h-[280px] items-center justify-center overflow-hidden rounded-lg border border-hairline bg-card p-space-6 shadow-1">
            <ErrorState
              variant="error"
              title="线索信息加载失败"
              description="请稍后重试"
            >
              <template #action>
                <Button variant="outline" type="button" @click="fetchLeadDetail({ scrollToBottom: true })">
                  <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
                  重新加载
                </Button>
              </template>
            </ErrorState>
          </div>
        </div>
      </ScrollArea>

      <!-- Footer -->
      <DetailSheetFooter class="lead-detail-sheet__footer mobile-detail-sheet-footer px-space-6 py-space-4 border-t border-hairline flex flex-row justify-end gap-space-2">
        <Button
          v-if="leadData?.status === 0 || leadData?.status === 1"
          variant="default"
          class="max-sm:order-last sm:mr-auto"
          @click="handleConvert"
        >
          转化为客户
        </Button>
        <Button variant="outline" :disabled="leadData === null || loading" @click="showEditDialog = true">
          编辑
        </Button>
      </DetailSheetFooter>
  </DetailSheetSurface>

  <!-- 添加跟进记录弹窗 -->
  <Dialog v-model:open="followUpDialogOpen">
    <DialogContent>
      <DialogHeader>
        <DialogTitle>添加跟进记录</DialogTitle>
        <DialogDescription class="sr-only">记录本次跟进的详细信息</DialogDescription>
      </DialogHeader>

      <form class="space-y-4" @submit.prevent="handleFollowUpSubmit">
        <div class="space-y-2">
          <p id="lead-follow-up-method-label" class="text-caption font-medium text-foreground">
            跟进方式 <span class="text-danger" aria-hidden="true">*</span>
          </p>
          <SegmentedChoiceControl
            v-model="followUpForm.method"
            :options="followUpMethodOptions"
            labelled-by="lead-follow-up-method-label"
            id-prefix="lead-follow-up-method"
            style="--segmented-choice-columns: 5;"
          />
        </div>

        <TextareaField
          id="lead-follow-up-content"
          v-model="followUpForm.content"
          label="跟进内容"
          required
          :rows="4"
          :maxlength="500"
          placeholder="请输入跟进内容"
          control-class="resize-none"
        />

        <DateField
          id="lead-follow-up-next-time"
          :model-value="followUpForm.next_follow_time ? new Date(followUpForm.next_follow_time) : null"
          label="下次跟进时间"
          placeholder="请选择下次跟进时间"
          @update:model-value="(date: Date | null) => followUpForm.next_follow_time = date ? formatLocalDate(date) : ''"
        />

        <TextareaField
          id="lead-follow-up-next-action"
          v-model="followUpForm.next_action"
          label="下一步动作"
          :rows="3"
          :maxlength="200"
          placeholder="请输入下一步动作（可选）"
          control-class="resize-none"
        />

        <DialogFooter class="mt-6 pt-4 border-t">
          <Button variant="outline" type="button" @click="followUpDialogOpen = false">取消</Button>
          <Button type="submit" :loading="followUpSubmitting">
            提交
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  </Dialog>

  <!-- 编辑线索弹窗 -->
  <LeadFormDialog
    v-if="leadData !== null"
    :key="leadData.id"
    v-model:open="showEditDialog"
    mode="edit"
    :lead-id="leadId ?? undefined"
    :lead="leadData"
    @success="handleEditSuccess"
  />

  <!-- 转化为客户弹窗 -->
  <LeadConvertDialog
    v-model:open="showConvertDialog"
    :lead-id="leadId"
    @success="handleConvertSuccess"
  />

  <!-- 单条加入专题清单弹窗 -->
  <AddToCampaignDialog
    v-if="leadData !== null"
    v-model:open="addToCampaignOpen"
    entity-type="LEAD"
    :entity-ids="[leadData.public_id || String(leadId ?? '')]"
    elevated
    @added="void campaignBacklinkRef?.refresh()"
  />
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.lead-mobile-hero {
  display: none;
}

@media (max-width: $bp-sm - 1) {
  .lead-detail-sheet__body {
    display: flex;
    flex-direction: column;
    gap: var(--mobile-section-gap);
    padding: var(--mobile-body-top) var(--mobile-page-x) calc(var(--mobile-body-bottom) + var(--safe-bottom));
    min-height: 0;
    overflow-x: hidden;
  }

  .lead-mobile-hero {
    display: flex;
  }

  .lead-followup-card {
    border: none;
    border-radius: var(--mobile-card-radius);
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow);
    overflow: hidden;
  }

  .lead-detail-sheet__footer {
    position: sticky;
    bottom: 0;
    z-index: 10;
    background: hsl(var(--card));
    padding: 10px 16px calc(10px + var(--safe-bottom));
    border-top-color: hsl(var(--border) / 0.6);
    flex-wrap: wrap;
    justify-content: stretch;
    gap: 10px;

    :deep(button) {
      min-height: var(--touch-target);
      flex: 1 1 0;
    }
  }
}


// 跟进记录：最多 400px 高，超过在组内滚动（打开 / 切换 / 新增时滚到最新一条）；
// 左右各向外伸 8px 让悬停带和分组发丝线同宽，正文仍和分组内容同一条左边线；滚动条细且不占位
.lead-follow-ups {
  margin: 0 -8px;
  padding: 0 0 8px;
  scrollbar-width: thin;
}
</style>

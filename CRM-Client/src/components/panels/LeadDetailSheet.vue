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
import { Box, Building2, CheckCircle, Compass, MapPin, Pencil, Phone, Plus, TrendingUp, User } from 'lucide-vue-next'
import LeadFormDialog from '@/components/LeadFormDialog.vue'
import { getAcquisitionSourceDisplayName } from '@/schemas/acquisition-source'
import LeadConvertDialog from '@/components/LeadConvertDialog.vue'
import { DetailSheetContent, DetailSheet, DetailSheetHeader, DetailSheetTitle, DetailSheetDescription, DetailSheetFooter, MobileDetailBar } from '@/components/ui/detail-sheet'
import { Card, CardHeader, CardContent } from '@/components/ui/card'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import { Button } from '@/components/ui/button'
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
  Empty,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
  EmptyDescription
} from '@/components/ui/empty'
import { Skeleton } from '@/components/ui/skeleton'
import {
  DateField,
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
import { formatLocalDate } from '@/utils/format'

// ==================== Props & Emits ====================
interface Props {
  leadId: string | null
  visible: boolean
}

const props = defineProps<Props>()
const emit = defineEmits<{
  'update:visible': [value: boolean]
  'refresh': []
}>()

const userStore = useUserStore()
const isMobile = useMobileViewport()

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
  <DetailSheet :open="visible" @update:open="$emit('update:visible', $event)">
    <DetailSheetContent>
      <!-- 移动端统一详情顶栏（仅 < 768px 展示） -->
      <MobileDetailBar
        title="线索详情"
        @back="$emit('update:visible', false)"
      />

      <!-- Header -->
      <DetailSheetHeader class="lead-detail-sheet__header p-6 pb-4 border-b border-border">
        <div class="flex items-center gap-4">
          <div v-if="leadData" class="title-avatar">
            {{ leadData.lead_name?.charAt(0) || '线' }}
          </div>
          <div class="flex-1 min-w-0">
            <DetailSheetTitle class="text-lg font-semibold truncate">
              {{ leadData?.lead_name || '线索详情' }}
            </DetailSheetTitle>
            <DetailSheetDescription class="flex items-center gap-2 mt-1">
              <StatusBadge v-if="leadData" type="lead" :status="mapLeadStatus(leadData.status)" />
            </DetailSheetDescription>
          </div>
          <div v-if="leadData" class="lead-detail-sheet__header-metric text-right">
            <div class="text-xs text-muted-foreground">跟进次数</div>
            <div class="text-lg font-semibold text-foreground">
              {{ followUps.length }}
            </div>
          </div>
        </div>
      </DetailSheetHeader>

      <!-- Content -->
      <ScrollArea class="flex-1">
        <div class="lead-detail-sheet__body p-6 sm:space-y-6 min-h-[600px] transition-opacity duration-200">
          <!-- 加载骨架屏（保持与实际内容相近的高度，避免加载时抖动）-->
          <template v-if="loading">
            <div class="space-y-4">
              <Skeleton class="h-32 w-full" />
              <Skeleton class="h-24 w-full" />
              <Skeleton class="h-48 w-full" />
            </div>
          </template>

          <template v-else-if="leadData">
            <!-- 移动端 v2 统一 Hero 摘要卡（仅 < 768px 展示） -->
            <section class="lead-mobile-hero mobile-detail-hero" aria-label="线索摘要">
              <div class="mobile-detail-hero__head">
                <div class="mobile-detail-hero__avatar">
                  {{ leadData.lead_name?.charAt(0) || '线' }}
                </div>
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

            <!-- 基本信息卡片 -->
            <MobileAttributeCard
              v-if="isMobile"
              title="基本信息"
              :tiles="leadMobileTiles"
              :items="leadMobileItems"
              :audit="leadMobileAudit"
            />
            <Card v-else class="info-card">
              <CardContent class="p-0">
                <div class="p-4 border-b border-border">
                  <h3 class="text-sm font-semibold text-foreground">基本信息</h3>
                </div>
                <div class="p-4">
                  <div class="attributes-grid">
                    <div class="attribute-item">
                      <div class="attribute-label">线索来源</div>
                      <div class="attribute-value">{{ getAcquisitionSourceDisplayName(leadData) }}</div>
                    </div>
                    <div class="attribute-item">
                      <div class="attribute-label">产品</div>
                      <div class="attribute-value">{{ formatProductIntentName(leadData) }}</div>
                    </div>
                    <div class="attribute-item">
                      <div class="attribute-label">所在城市</div>
                      <div class="attribute-value">{{ leadData.city || '-' }}</div>
                    </div>
                    <div class="attribute-item">
                      <div class="attribute-label">联系人</div>
                      <div class="attribute-value">{{ leadData.contact_name || '-' }}</div>
                    </div>
                    <div class="attribute-item">
                      <div class="attribute-label">联系电话</div>
                      <div class="attribute-value">{{ leadData.contact_phone || '-' }}</div>
                    </div>
                    <div class="attribute-item">
                      <div class="attribute-label">公司规模</div>
                      <div class="attribute-value">{{ leadData.company_scale || '-' }}</div>
                    </div>
                    <div class="attribute-item">
                      <div class="attribute-label">负责人</div>
                      <div class="attribute-value">{{ leadData.owner_info?.name || '-' }}</div>
                    </div>
                    <div class="attribute-item">
                      <div class="attribute-label">创建时间</div>
                      <div class="attribute-value">{{ formatDate(leadData.created_time) }}</div>
                    </div>
                    <div class="attribute-item">
                      <div class="attribute-label">创建人</div>
                      <div class="attribute-value">{{ leadData.creator_info?.name || '-' }}</div>
                    </div>
                  </div>
                </div>
              </CardContent>
            </Card>

            <!-- 跟进记录卡片 -->
            <Card class="follow-up-card">
              <CardHeader class="p-4 border-b border-border flex flex-row items-center justify-between">
                <h3 class="text-sm font-semibold text-foreground">跟进记录</h3>
                <Button size="sm" @click="showFollowUpDialog">
                  <Plus class="w-4 h-4 mr-1" />
                  添加跟进
                </Button>
              </CardHeader>
              <CardContent ref="followUpListContainerRef" class="p-0 max-h-[400px] overflow-y-auto">
                <FollowUpList
                  :follow-ups="followUps"
                  :loading="false"
                  :current-user-id="String(userStore.userInfo?.id)"
                  @delete="handleFollowUpDelete"
                />
              </CardContent>
            </Card>
          </template>

          <!-- 空状态 -->
          <Empty v-else>
            <EmptyHeader>
              <EmptyMedia variant="icon">
                <TrendingUp class="w-10 h-10" />
              </EmptyMedia>
            </EmptyHeader>
            <EmptyTitle>线索信息加载失败</EmptyTitle>
            <EmptyDescription>请稍后重试</EmptyDescription>
          </Empty>
        </div>
      </ScrollArea>

      <!-- Footer -->
      <DetailSheetFooter class="lead-detail-sheet__footer mobile-detail-sheet-footer p-4 border-t border-border flex flex-row gap-2">
        <Button
          v-if="leadData?.status === 0 || leadData?.status === 1"
          variant="default"
          @click="handleConvert"
        >
          <CheckCircle class="w-4 h-4 mr-2" />
          转化为客户
        </Button>
        <Button variant="outline" :disabled="leadData === null || loading" @click="showEditDialog = true">
          <Pencil class="w-4 h-4 mr-2" />
          编辑
        </Button>
      </DetailSheetFooter>
    </DetailSheetContent>
  </DetailSheet>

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
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.title-avatar {
  width: 48px;
  height: 48px;
  border-radius: 9999px;
  background: var(--wash-hover);
  color: hsl(var(--brand));
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 20px;
  font-weight: 600;
  flex-shrink: 0;
}

.attributes-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: $space-3 $space-4;

  @media (max-width: $bp-md - 1) {
    grid-template-columns: repeat(2, 1fr);
  }

  @media (max-width: $bp-sm - 1) {
    grid-template-columns: 1fr;
  }
}

.attribute-item {
  display: flex;
  flex-direction: column;
  gap: $space-1;
}

.attribute-label {
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
  font-weight: 500;
}

.attribute-value {
  font-size: var(--font-size-body);
  color: hsl(var(--muted-foreground));
  font-weight: 500;
  word-break: break-all;
}

// 跟进记录卡片
.follow-up-card {
  :deep(.follow-up-list-container) {
    padding: 0;
    background: transparent;
  }
}

.lead-mobile-hero {
  display: none;
}

@media (max-width: $bp-sm - 1) {
  .lead-detail-sheet__header {
    display: none;
  }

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
  .info-card,
  .follow-up-card {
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

// Reduced Motion 支持
@media (prefers-reduced-motion: reduce) {
  * {
    transition-duration: 0.01ms;
  }
}
</style>

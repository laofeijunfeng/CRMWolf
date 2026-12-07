<script setup lang="ts">
/**
 * FollowUpPanel.vue - 客户活动面板组件
 *
 * 用于 CustomerDetailSheet 中的客户活动面板
 * 包装 FollowUpList 组件，提供标题和添加按钮
 *
 * 技术栈：shadcn-vue + base.css 设计令牌
 */
import { CircleHelp, Plus } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { HoverInfo } from '@/components/crmwolf'
import FollowUpList from '@/components/FollowUpList.vue'

// ==================== Props & Emits ====================
interface FollowUp {
  id: number
  customer_id?: string | null
  original_lead_id?: string | null
  processing_status?: string | null
  content: string
  method: string
  next_follow_time?: string | null
  next_action?: string | null
  creator_id: string
  creator_info?: { id: string; name: string; avatar_url?: string | null }
  customer_info?: { id: string; account_name: string }
  created_time: string
  effectiveness_score?: number | null
  effectiveness_is_valid?: boolean | null
  effectiveness_reason?: string | null
  effectiveness_detail_json?: string | null
  effectiveness_status?: string | null
  effectiveness_evaluated_time?: string | null
  effectiveness_error_message?: string | null
}

interface Props {
  followUps: FollowUp[]
  loading?: boolean | undefined
  currentUserId?: string | undefined
  showHeader?: boolean
  showAdd?: boolean
  renderMarkdown?: boolean
  retryingIds?: number[]
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  currentUserId: undefined,
  showHeader: true,
  showAdd: true,
  renderMarkdown: true,
  retryingIds: () => []
})

const emit = defineEmits<{
  'add': []
  'delete': [followUp: FollowUp]
  'process': [followUp: FollowUp]
}>()

// ==================== Methods ====================
const handleAdd = (): void => {
  emit('add')
}

const handleDelete = (followUp: FollowUp): void => {
  emit('delete', followUp)
}

const handleProcess = (followUp: FollowUp): void => {
  emit('process', followUp)
}
</script>

<template>
  <div class="follow-up-panel">
    <!-- Panel Header -->
    <div v-if="showHeader" class="panel-header">
      <div class="panel-title-group">
        <h3 class="panel-title">客户活动</h3>
        <HoverInfo side="bottom" align="start" content-class="principle-hover-card">
          <template #trigger>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              class="principle-trigger"
              aria-label="有效跟进评估原则"
            >
              <CircleHelp class="principle-icon" />
            </Button>
          </template>
          <div class="principle-tooltip">
            <div class="principle-tooltip-title">有效跟进评估 6 大原则</div>
            <div>事实优先：记录客观事实，避免主观感受。</div>
            <div>动作闭环：明确时间、责任人和下一步。</div>
            <div>决策穿透：识别决策链和关键角色。</div>
            <div>阶段推进：体现销售阶段或关键节点变化。</div>
            <div>异议具象：写清异议原因和影响。</div>
            <div>信息可接力：他人可直接接手跟进。</div>
          </div>
        </HoverInfo>
      </div>
      <Button v-if="showAdd" variant="outline" size="sm" class="max-sm:hidden" @click="handleAdd">
        <Plus class="w-4 h-4 mr-1" />
        添加活动
      </Button>
    </div>

    <!-- Panel Content -->
    <div class="panel-content">
      <FollowUpList
        :follow-ups="props.followUps"
        :loading="props.loading"
        v-bind="props.currentUserId !== undefined ? { currentUserId: props.currentUserId } : {}"
        record-label="客户活动"
        allow-process
        :render-markdown="props.renderMarkdown"
        :retrying-ids="props.retryingIds"
        @delete="handleDelete"
        @process="handleProcess"
      />
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.follow-up-panel {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.panel-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: $space-3 $space-4;
  border-bottom: 1px solid hsl(var(--border));
}

.panel-title-group {
  display: inline-flex;
  align-items: center;
  gap: $space-1;
  min-width: 0;
}

.panel-title {
  font-size: var(--font-size-body);
  font-weight: 600;
  color: hsl(var(--foreground));
}

.principle-trigger {
  width: 24px !important;
  height: 24px !important;
  min-width: 24px !important;
  color: hsl(var(--muted-foreground));
}

.principle-icon {
  width: 14px;
  height: 14px;
}

:global(.principle-hover-card) {
  width: 300px;
  padding: $space-2 $space-3;
}

.principle-tooltip {
  max-width: 300px;
  display: grid;
  gap: $space-1;
  font-size: var(--font-size-caption);
  line-height: 18px;
}

.principle-tooltip-title {
  color: hsl(var(--foreground));
  font-weight: 600;
}

.panel-content {
  flex: 1;
  overflow: auto;
}

// Override FollowUpList container styles to fit panel layout
:deep(.follow-up-list-container) {
  padding: 0;
  background: transparent;
}

:deep(.follow-up-item) {
  padding-inline: 0;
}
</style>

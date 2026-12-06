<!--
  ApprovalIcon — Header 审批轻量入口

  设计规范依据:
  - approval-center.md §2: Header icon entry + Badge 样式
  - MASTER.md §5.1: Button 视觉规范
  - MASTER.md §2: Design Token 强制规范（base.css 设计令牌）
  - UI/UX Pro Max §2: Touch Target ≥ 44×44pt
  - UI/UX Pro Max §1: aria-label 含待办数量
  - §3.0: shadcn-vue 强制使用规则

  交互说明:
  - 点击直接跳转 /approvals（无下拉预览）
  - 权限门控：包含审批人权限与提交/查看审批相关业务权限
  - Badge 显示 pendingCount（红色圆形，右上角定位）
-->
<template>
  <!-- 响应式权限检查 -->
  <Tooltip v-if="canAccessApprovalCenter">
    <TooltipTrigger as-child>
      <Button
        variant="ghost"
        size="icon-sm"
        class="approval-icon"
        :aria-label="ariaLabel"
        data-testid="approval-button"
        @click="handleClick"
      >
        <!-- 审批中心入口图标 -->
        <ClipboardCheck class="approval-action-icon" aria-hidden="true" />

        <!-- Badge（approval-center.md §2.2） -->
        <span
          v-if="pendingCount > 0"
          class="approval-badge"
          data-testid="approval-badge"
        >
          {{ displayCount }}
        </span>
      </Button>
    </TooltipTrigger>
    <TooltipContent>{{ tooltipText }}</TooltipContent>
  </Tooltip>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { ClipboardCheck } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useApprovalStore } from '@/stores/approval'
import { usePermissionStore } from '@/stores/permissions'
import { APPROVAL_ENTRY_PERMISSIONS } from '@/businessNavigation'

const router = useRouter()
const store = useApprovalStore()
const permissionStore = usePermissionStore()
const { pendingCount } = storeToRefs(store)

// Do not expose the entry while the current team's permissions are still
// loading or unavailable. The explicit state check documents the fail-closed
// contract for this high-sensitivity navigation entry.
const canAccessApprovalCenter = computed(() =>
  permissionStore.loadState === 'ready' &&
  permissionStore.hasAnyPermission([...APPROVAL_ENTRY_PERMISSIONS]),
)

/**
 * aria-label（UI/UX Pro Max §1 Accessibility）
 */
const ariaLabel = computed<string>(() => {
  const count = pendingCount.value
  if (count === 0) {
    return '审批中心，无待办'
  }
  return `审批中心，待办 ${count} 条`
})

const tooltipText = computed<string>(() =>
  pendingCount.value > 0 ? `审批中心（${pendingCount.value} 条待办）` : '审批中心'
)

/**
 * Badge 显示数量（max 99）
 * approval-center.md §2.2: Badge 样式
 */
const displayCount = computed<string>(() => {
  const count = pendingCount.value
  return count > 99 ? '99+' : String(count)
})

/**
 * 点击跳转审批中心
 */
const handleClick = (): void => {
  router.push('/approvals')
}
</script>

<style scoped lang="scss">
/**
 * ApprovalIcon Styles - V2 Design Tokens
 * 规范依据: approval-center.md §2 + MASTER.md §5.1
 * 导入: base.css 设计令牌（CRITICAL）
 */

// ==================== 审批按钮容器 ====================
// 与 shadcn sidebar trigger 的 32px icon button 对齐
.approval-icon {
  position: relative;
  flex-shrink: 0;

  // Hover 背景（使用 shadcn-vue Button 原生 ghost hover 效果）
  // 此处仅定义入口图标的颜色变化
}

// ==================== 审批入口图标 ====================
.approval-action-icon {
  width: 16px;
  height: 16px;
  color: hsl(var(--muted-foreground));

  // Hover 时颜色变化（MASTER.md §7.1）
  .approval-icon:hover & {
    color: hsl(var(--brand));
  }

  // 过渡动画：使用 shadcn-vue Button 原生 transition
  // 不覆盖 transition-duration（§3.5 组件封装原则）
}

// ==================== Badge（待办数量）====================
// approval-center.md §2.2: 红色圆形 Badge
.approval-badge {
  position: absolute;
  top: 3px;
  right: 3px;

  // 尺寸（approval-center.md §2.2）
  min-width: 16px;
  height: 16px;
  padding: 0 4px;

  // 颜色（approval-center.md §2.2）
  background: hsl(var(--status-danger));
  color: hsl(var(--primary-foreground));

  // 字体
  font-size: var(--font-size-caption);
  font-weight: 600;  // 600
  line-height: 1;

  // 圆角（approval-center.md §2.2: 圆形）
  border-radius: 9999px;  // 9999px

  // 布局
  display: flex;
  align-items: center;
  justify-content: center;

  // 过渡动画：使用 shadcn-vue Button 原生 transition
}

// ==================== Focus 状态 ====================
// MASTER.md §8.2 + UI/UX Pro Max §1 focus-states
// 使用 shadcn-vue Button 原生 focus ring
// 不自定义 focus 样式（§3.5 组件封装原则）
</style>

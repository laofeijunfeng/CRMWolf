<script setup lang="ts">
/**
 * 审批下钻主体详情顶部：返回审批详情入口 + 来源审批只读提示。
 * 关闭按钮由 SheetContent 自带的右上角关闭提供。
 */
import { ArrowLeft, ChevronLeft } from 'lucide-vue-next'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import type { ApprovalSourceContext } from '@/types/approvalSource'

defineProps<{
  source: ApprovalSourceContext
  /** 当前主体详情名称，如「回款详情」 */
  subjectLabel: string
}>()

const emit = defineEmits<{
  back: []
}>()
</script>

<template>
  <div class="approval-source-header">
    <nav class="approval-source-header__nav" aria-label="审批下钻路径">
      <Button
        type="button"
        variant="ghost"
        size="icon"
        class="approval-source-header__back"
        aria-label="返回审批详情"
        data-testid="approval-source-back-top"
        @click="emit('back')"
      >
        <ArrowLeft class="h-4 w-4 approval-source-header__desktop-icon" aria-hidden="true" />
        <ChevronLeft class="approval-source-header__mobile-icon" aria-hidden="true" />
      </Button>
      <h2 class="approval-source-header__mobile-title">{{ subjectLabel }}</h2>
      <span class="approval-source-header__mobile-spacer" aria-hidden="true" />
      <div class="approval-source-header__breadcrumb">
        <Button
          type="button"
          variant="ghost"
          class="approval-source-header__breadcrumb-back"
          data-testid="approval-source-back-breadcrumb"
          @click="emit('back')"
        >
          审批详情
        </Button>
        <span class="approval-source-header__sep" aria-hidden="true">/</span>
        <span class="approval-source-header__current" aria-current="page">{{ subjectLabel }}</span>
      </div>
    </nav>
    <Alert variant="info" class="approval-source-header__banner" data-testid="approval-source-banner">
      <AlertDescription>
        来自{{ source.approvalLabel }} {{ source.applicationNumber }} · <span class="whitespace-nowrap">只读查看</span>
      </AlertDescription>
    </Alert>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.approval-source-header {
  display: flex;
  flex-direction: column;
  gap: $space-3;
  padding: $space-4 $space-6 0;
  padding-right: calc(#{$space-6} + 32px);
  min-width: 0;
}

.approval-source-header__nav {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: $space-2;
  min-width: 0;
  font-size: var(--font-size-body);
  color: hsl(var(--muted-foreground));
}

.approval-source-header__back,
.approval-source-header__breadcrumb-back {
  display: inline-flex;
  align-items: center;
  gap: $space-1;
  flex-shrink: 0;
  min-height: var(--touch-target);
  height: auto;
  border: 0;
  background: transparent;
  padding: 0;
  color: hsl(var(--brand));
  font-weight: 500;
  cursor: pointer;
  &:focus-visible {
    outline: 2px solid hsl(var(--brand));
    outline-offset: 2px;
    border-radius: var(--radius-sm);
  }
}

.approval-source-header__current {
  overflow-wrap: anywhere;
  min-width: 0;
}

.approval-source-header__back {
  justify-content: center;
  width: var(--touch-target);
}

.approval-source-header__breadcrumb {
  display: flex;
  flex: 1;
  flex-wrap: wrap;
  align-items: center;
  gap: $space-2;
  min-width: 0;
}

.approval-source-header__banner {
  overflow-wrap: anywhere;
}

.approval-source-header__mobile-icon,
.approval-source-header__mobile-title,
.approval-source-header__mobile-spacer {
  display: none;
}

@media (max-width: $bp-sm - 1) {
  .approval-source-header {
    padding: 0;
    gap: 0;
    background: hsl(var(--background));
  }

  .approval-source-header__nav {
    position: sticky;
    top: 0;
    z-index: 20;
    flex-wrap: nowrap;
    gap: 10px;
    min-height: 52px;
    padding: 6px 16px;
    background: color-mix(in srgb, hsl(var(--background)) 92%, transparent);
    backdrop-filter: blur(14px);
    -webkit-backdrop-filter: blur(14px);
  }

  .approval-source-header__breadcrumb,
  .approval-source-header__desktop-icon {
    display: none;
  }

  .approval-source-header__back {
    position: relative;
    width: 38px;
    height: 38px;
    min-width: 38px;
    min-height: 38px;
    border-radius: 9999px;
    border: 1px solid hsl(var(--border) / 0.72);
    background: hsl(var(--card));
    color: hsl(var(--foreground));
    box-shadow: var(--shadow-1);

    &::after {
      content: '';
      position: absolute;
      inset: -3px;
    }
  }

  .approval-source-header__mobile-icon {
    display: block;
    width: 18px;
    height: 18px;
    stroke-width: 2;
  }

  .approval-source-header__mobile-title {
    display: block;
    flex: 1;
    min-width: 0;
    margin: 0;
    text-align: center;
    font-size: var(--font-size-title);
    line-height: 1.3;
    font-weight: 600;
    color: hsl(var(--foreground));
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .approval-source-header__mobile-spacer {
    display: block;
    width: 38px;
    flex-shrink: 0;
  }

  .approval-source-header__banner {
    margin: 4px var(--mobile-page-x) 4px;
  }
}
</style>

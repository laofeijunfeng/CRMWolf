<script setup lang="ts">
/**
 * DialogContent - Modal Dialog Component
 *
 * z-index: z-[1000] (Modal 层，最高层级)
 *
 * 层级关系（详见 docs/LAYOUT.md）：
 * - Dialog (z-1000) > Sheet (z-200) > TopBar (z-90)
 * - Modal 层遮挡一切，包括 Drawer 和 Navigation
 *
 * Portal: 通过 DialogPortal 渲染到 <body>，避免 stacking context 冲突
 *
 * 规范依据：
 * - docs/LAYOUT.md - z-index 层级管理
 * - UI/UX Pro Max §5: z-index-management
 * - AppLayout.vue $z-index-modal: 1000
 */
import type { DialogContentEmits, DialogContentProps } from "reka-ui"
import type { HTMLAttributes } from "vue"
import { reactiveOmit } from "@vueuse/core"
import { X } from "lucide-vue-next"
import {
  DialogClose,
  DialogContent,
  DialogOverlay,
  DialogPortal,
  useForwardPropsEmits,
} from "reka-ui"
import { cn, omitUndefined } from "@/lib/utils"


defineOptions({
  inheritAttrs: false,
})
type DialogSize = "sm" | "md" | "lg" | "xl" | "full"

// 宽度只取 5 档 --dialog-w-*（D-5）；页面不再写 max-w-[Npx]。
const SIZE_CLASS: Record<DialogSize, string> = {
  sm: "max-w-[var(--dialog-w-sm)]",
  md: "max-w-[var(--dialog-w-md)]",
  lg: "max-w-[var(--dialog-w-lg)]",
  xl: "max-w-[var(--dialog-w-xl)]",
  full: "max-w-[var(--dialog-w-full)]",
}

const props = withDefaults(
  defineProps<DialogContentProps & { class?: HTMLAttributes["class"], elevated?: boolean, hideClose?: boolean, size?: DialogSize }>(),
  { size: "md" },
)
const emits = defineEmits<DialogContentEmits>()

const delegatedProps = reactiveOmit(props, "class", "elevated", "hideClose", "size")

const forwarded = useForwardPropsEmits(delegatedProps, emits)
</script>

<template>
  <!-- DialogPortal: 渲染到 <body>，避免 stacking context -->
  <DialogPortal>
    <!-- DialogOverlay: Scrim (遮罩层) z-[1000] -->
    <DialogOverlay
      :class="props.elevated
        ? 'fixed inset-0 z-[1200] bg-[var(--scrim-modal)] backdrop-blur-sm duration-overlay ease-standard data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0'
        : 'fixed inset-0 z-[1000] bg-[var(--scrim-modal)] backdrop-blur-sm duration-overlay ease-standard data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0'"
    />
    <!-- DialogContent: Modal 主体 z-[1000]（最高层级） -->
    <DialogContent
      v-bind="omitUndefined({ ...forwarded, ...$attrs })"
      :class="
        cn(
          'crm-dialog-content',
          props.size === 'full' ? 'crm-dialog-content--full' : '',
          props.elevated
            ? 'fixed left-1/2 top-1/2 z-[1201] grid w-[calc(100vw-2rem)] -translate-x-1/2 -translate-y-1/2 gap-4 rounded-xl border bg-card p-6 shadow-3 duration-overlay ease-standard data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95 data-[state=closed]:slide-out-to-left-1/2 data-[state=closed]:slide-out-to-top-[48%] data-[state=open]:slide-in-from-left-1/2 data-[state=open]:slide-in-from-top-[48%]'
            : 'fixed left-1/2 top-1/2 z-[1000] grid w-[calc(100vw-2rem)] -translate-x-1/2 -translate-y-1/2 gap-4 rounded-xl border bg-card p-6 shadow-3 duration-overlay ease-standard data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95 data-[state=closed]:slide-out-to-left-1/2 data-[state=closed]:slide-out-to-top-[48%] data-[state=open]:slide-in-from-left-1/2 data-[state=open]:slide-in-from-top-[48%]',
          SIZE_CLASS[props.size],
          props.class,
        )"
    >
      <div class="crm-dialog-mobile-handle" aria-hidden="true" />
      <slot />
      <DialogClose
        v-if="!props.hideClose"
        aria-label="关闭"
        class="absolute right-4 top-4 inline-flex items-center justify-center rounded-sm opacity-70 ring-offset-background transition-opacity hover:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:pointer-events-none data-[state=open]:bg-accent data-[state=open]:text-muted-foreground"
      >
        <X class="w-4 h-4" aria-hidden="true" />
        <span class="sr-only">关闭</span>
      </DialogClose>
    </DialogContent>
  </DialogPortal>
</template>

<style>
.crm-dialog-mobile-handle {
  display: none;
}

@media (max-width: 767px) {
  .crm-dialog-content {
    top: auto !important;
    bottom: 0 !important;
    left: 0 !important;
    right: 0 !important;
    transform: none !important;
    width: 100% !important;
    max-width: 100% !important;
    max-height: var(--mobile-sheet-max-h, 90dvh);
    overflow-y: auto;
    overscroll-behavior: contain;
    border-bottom: 0;
    border-radius: var(--mobile-sheet-radius, 26px) var(--mobile-sheet-radius, 26px) 0 0 !important;
    background: hsl(var(--card));
    padding: 12px var(--page-padding) calc(16px + var(--safe-bottom));
  }

  .crm-dialog-content--full {
    height: 100dvh;
    max-height: 100dvh;
    border-radius: 0 !important;
    padding-top: calc(12px + var(--safe-top));
  }

  .crm-dialog-mobile-handle {
    display: block;
    width: var(--mobile-sheet-handle-w, 36px);
    height: var(--mobile-sheet-handle-h, 4px);
    margin: 0 auto 4px;
    border-radius: 9999px;
    background: hsl(var(--border));
    flex-shrink: 0;
  }

  .crm-dialog-content--full .crm-dialog-mobile-handle {
    display: none;
  }
}
</style>

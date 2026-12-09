<script setup lang="ts">
/**
 * SheetContent - Drawer Component
 *
 * z-index: z-[200] (Drawer 层，介于 Navigation 和 Modal)
 *
 * 层级关系（详见 docs/LAYOUT.md）：
 * - Dialog (z-1000) > Sheet (z-200) > TopBar (z-90)
 * - Drawer 遮挡导航，但允许 Modal 在其上方打开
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
import type { SheetVariants } from "."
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
import { sheetVariants } from "."

interface SheetContentProps extends DialogContentProps {
  class?: HTMLAttributes["class"]
  side?: SheetVariants["side"]
  elevated?: boolean
}

defineOptions({
  inheritAttrs: false,
})

const props = defineProps<SheetContentProps>()

const emits = defineEmits<DialogContentEmits>()

const delegatedProps = reactiveOmit(props, "class", "side", "elevated")

const forwarded = useForwardPropsEmits(delegatedProps, emits)
</script>

<template>
  <!-- DialogPortal: 渲染到 <body>，避免 stacking context -->
  <DialogPortal>
    <!-- DialogOverlay: Scrim (遮罩层) z-[200] -->
    <DialogOverlay
      :class="props.elevated
        ? 'fixed inset-0 z-[1100] bg-[var(--scrim-sheet)] backdrop-blur-sm duration-overlay ease-standard data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0'
        : 'fixed inset-0 z-[200] bg-[var(--scrim-sheet)] backdrop-blur-sm duration-overlay ease-standard data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0'"
    />
    <!-- DialogContent: Sheet 主体 z-[201]（在 Overlay 之上） -->
    <DialogContent
      :class="cn(sheetVariants({ side }), props.elevated && 'z-[1101]', props.class)"
      v-bind="omitUndefined({ ...forwarded, ...$attrs })"
    >
      <slot />

      <DialogClose
        aria-label="关闭"
        class="absolute right-4 top-[calc(1rem+env(safe-area-inset-top,0px))] inline-flex items-center justify-center rounded-sm opacity-70 ring-offset-background transition-opacity hover:opacity-100 focus:outline-none focus:ring-2 focus:ring-ring focus:ring-offset-2 disabled:pointer-events-none data-[state=open]:bg-secondary sm:top-4"
      >
        <X class="w-4 h-4 text-muted-foreground" />
      </DialogClose>
    </DialogContent>
  </DialogPortal>
</template>

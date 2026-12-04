import type { VariantProps } from "class-variance-authority"
import { cva } from "class-variance-authority"

export { default as Empty } from "./Empty.vue"
export { default as EmptyContent } from "./EmptyContent.vue"
export { default as EmptyDescription } from "./EmptyDescription.vue"
export { default as EmptyHeader } from "./EmptyHeader.vue"
export { default as EmptyMedia } from "./EmptyMedia.vue"
export { default as EmptyTitle } from "./EmptyTitle.vue"

export const emptyVariants = cva(
  "group/empty flex min-w-0 flex-1 flex-col items-center justify-center text-balance rounded-lg text-center",
  {
    variants: {
      density: {
        default: "gap-4 px-6 py-9",
        compact: "min-h-[76px] gap-2 px-4 py-4",
      },
      variant: {
        plain: "",
        dashed: "border border-dashed border-border",
      },
    },
    defaultVariants: {
      density: "default",
      variant: "plain",
    },
  },
)

export type EmptyVariants = VariantProps<typeof emptyVariants>

export const emptyMediaVariants = cva(
  "mb-1 flex shrink-0 items-center justify-center [&_svg]:pointer-events-none [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default: "bg-transparent",
        icon: "bg-muted/70 text-muted-foreground flex size-9 shrink-0 items-center justify-center rounded-lg [&_svg:not([class*='size-'])]:size-[18px] group-data-[density=compact]/empty:mb-0 group-data-[density=compact]/empty:size-auto group-data-[density=compact]/empty:bg-transparent group-data-[density=compact]/empty:[&_svg:not([class*='size-'])]:size-[15px]",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  },
)

export type EmptyMediaVariants = VariantProps<typeof emptyMediaVariants>

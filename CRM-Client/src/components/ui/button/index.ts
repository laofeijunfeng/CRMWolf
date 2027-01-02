import type { VariantProps } from "class-variance-authority"
import { cva } from "class-variance-authority"

export { default as Button } from "./Button.vue"

export const buttonVariants = cva(
  "inline-flex items-center justify-center gap-control whitespace-nowrap rounded-md text-body font-medium transition-colors disabled:pointer-events-none disabled:opacity-disabled [&_svg]:pointer-events-none [&_svg]:size-icon-sm [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default: "rounded-pill bg-primary text-primary-foreground hover:bg-primary/90",
        destructive:
          "bg-destructive text-destructive-foreground hover:bg-destructive/90",
        outline:
            "border border-input bg-background hover:bg-accent hover:text-accent-foreground",
        "outline-danger":
            "border border-destructive/50 bg-background text-tone-danger hover:bg-destructive/10 hover:text-tone-danger",
        soft:
            "border border-brand/25 bg-brand/10 text-tone-brand hover:bg-brand/15",
        secondary:
          "bg-secondary text-secondary-foreground hover:bg-secondary/80",
        ghost: "hover:bg-accent hover:text-accent-foreground",
        link: "text-brand underline-offset-4 hover:underline",
      },
      size: {
        "default": "h-control px-control",
        "sm": "h-control-sm gap-control-sm px-control-sm text-control-sm",
        "lg": "h-control-lg px-control-lg",
        "icon": "size-control",
        "icon-sm": "size-control-sm",
        "icon-lg": "size-control-lg",
      },
    },
    compoundVariants: [
      {
        variant: "default",
        size: ["icon", "icon-sm", "icon-lg"],
        class: "rounded-md",
      },
    ],
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  },
)

export type ButtonVariants = VariantProps<typeof buttonVariants>

import { cva, type VariantProps } from "class-variance-authority";
import { Slot } from "radix-ui";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

const button = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 rounded-full font-medium whitespace-nowrap transition-colors select-none disabled:opacity-50 [&_svg]:size-5 [&_svg]:shrink-0",
  {
    variants: {
      look: {
        brand: "bg-brand text-on-brand hover:bg-brand-strong",
        plain: "bg-surface text-ink hover:bg-surface-strong",
        outline: "border border-line text-ink hover:bg-surface",
        ghost: "text-ink hover:bg-surface",
        danger: "border border-line text-danger hover:bg-surface",
      },
      size: {
        md: "min-h-11 px-5 text-base",
        sm: "min-h-9 px-4 text-sm",
        icon: "size-11",
        big: "size-16 [&_svg]:size-7",
      },
    },
    defaultVariants: { look: "plain", size: "md" },
  },
);

type Props = ComponentProps<"button"> & VariantProps<typeof button> & { asChild?: boolean };

export function Button({ className, look, size, asChild, type, ...props }: Props) {
  const Tag = asChild ? Slot.Root : "button";
  return <Tag type={asChild ? undefined : (type ?? "button")} className={cn(button({ look, size }), className)} {...props} />;
}

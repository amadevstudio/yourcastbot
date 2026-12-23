import { cva, type VariantProps } from "class-variance-authority";
import { LoaderCircle } from "lucide-react";
import { Slot } from "radix-ui";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

const button = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 rounded-full font-medium whitespace-nowrap transition duration-150 select-none not-disabled:active:scale-95 disabled:opacity-50 [&_svg]:size-5 [&_svg]:shrink-0",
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

/** `aria-busy`: what it was asked for is on its way, a ring stands in place of its icon. */
export function Button({ className, look, size, asChild, type, children, ...props }: Props) {
  const classes = cn(button({ look, size }), className);
  if (asChild)
    return (
      <Slot.Root className={classes} {...props}>
        {children}
      </Slot.Root>
    );
  const busy = props["aria-busy"] === true;
  return (
    <button type={type ?? "button"} className={cn(classes, busy && "[&_svg:not(.animate-spin)]:hidden")} {...props}>
      {busy ? <LoaderCircle aria-hidden className="animate-spin" /> : null}
      {children}
    </button>
  );
}

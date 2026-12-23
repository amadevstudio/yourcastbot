import { X } from "lucide-react";
import { Dialog as Radix } from "radix-ui";
import type { ReactNode } from "react";
import { useText } from "@/i18n";
import { cn } from "@/lib/utils";
import { Button } from "./button";

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  text?: ReactNode;
  children?: ReactNode;
  className?: string;
}

/** A card in the middle; on a phone a sheet at the bottom edge, where the thumb is. */
export function Dialog({ open, onOpenChange, title, text, children, className }: Props) {
  const { t } = useText();
  return (
    <Radix.Root open={open} onOpenChange={onOpenChange}>
      <Radix.Portal>
        <Radix.Overlay className="fixed inset-0 z-50 bg-overlay data-[state=closed]:animate-fade-out data-[state=open]:animate-fade-in" />
        <Radix.Content
          aria-describedby={text ? undefined : ""}
          className={cn(
            "fixed inset-x-0 bottom-0 z-50 max-h-[90dvh] overflow-y-auto rounded-t-lg bg-paper p-6 pb-[max(1.5rem,var(--bottom-inset))]",
            "sm:inset-x-auto sm:start-1/2 sm:top-1/2 sm:bottom-auto sm:w-full sm:max-w-md sm:-translate-1/2 sm:rounded-lg sm:pb-6 rtl:sm:translate-x-1/2",
            "data-[state=closed]:animate-sheet-out data-[state=open]:animate-sheet-in sm:data-[state=closed]:animate-pop-out sm:data-[state=open]:animate-pop-in",
            className,
          )}
        >
          <Radix.Title className="pe-12 text-xl font-semibold">{title}</Radix.Title>
          {text ? <Radix.Description className="mt-2 text-ink-soft">{text}</Radix.Description> : null}
          {children}
          <Radix.Close asChild>
            <Button look="ghost" size="icon" aria-label={t("close")} className="absolute end-3 top-3">
              <X />
            </Button>
          </Radix.Close>
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  );
}

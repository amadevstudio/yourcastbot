import { Check, ChevronDown, TriangleAlert } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Button } from "./button";

interface Props<Value extends string> {
  label: string;
  value: Value;
  /** `trouble`: what is wrong with it now; it may be chosen all the same */
  options: { value: Value; text: string; trouble?: string }[];
  onChange: (value: Value) => void;
  icon?: ReactNode;
  /** what the button says when it is not the chosen text */
  shown?: string;
  className?: string;
}

export function Choice<Value extends string>({ label, value, options, onChange, icon, shown, className }: Props<Value>) {
  const chosen = options.find((option) => option.value === value);
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <Button size="sm" className={className} aria-label={[`${label}: ${chosen?.text ?? value}`, chosen?.trouble].filter(Boolean).join(", ")}>
          {chosen?.trouble ? <TriangleAlert className="text-danger" /> : icon}
          {shown ?? chosen?.text ?? value}
          <ChevronDown />
        </Button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          sideOffset={6}
          collisionPadding={12}
          className="origin-(--radix-dropdown-menu-content-transform-origin) data-[state=closed]:animate-pop-out data-[state=open]:animate-pop-in z-50 max-h-80 min-w-44 overflow-y-auto rounded-md border border-line bg-paper p-1"
        >
          <DropdownMenu.RadioGroup value={value} onValueChange={(next) => onChange(next as Value)}>
            {options.map((option) => (
              <DropdownMenu.RadioItem
                key={option.value}
                value={option.value}
                className="flex min-h-11 cursor-pointer items-center justify-between gap-4 rounded-sm px-3 py-1 outline-none data-highlighted:bg-surface"
              >
                <span className={cn(option.trouble && "text-ink-soft")}>
                  {option.text}
                  {option.trouble ? (
                    <span className="flex items-center gap-1 text-sm text-danger">
                      <TriangleAlert aria-hidden className="size-4 shrink-0" /> {option.trouble}
                    </span>
                  ) : null}
                </span>
                <DropdownMenu.ItemIndicator>
                  <Check className="size-4" />
                </DropdownMenu.ItemIndicator>
              </DropdownMenu.RadioItem>
            ))}
          </DropdownMenu.RadioGroup>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

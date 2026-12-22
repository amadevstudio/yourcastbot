import { Slider as Radix } from "radix-ui";
import { useState } from "react";
import { cn } from "@/lib/utils";

interface Props {
  value: number;
  max: number;
  label: string;
  valueText: string;
  onCommit: (value: number) => void;
  onDrag?: (value: number | null) => void;
  className?: string;
}

/** Always left to right, as time runs on every player. While it is dragged the playing time does not move it. */
export function Slider({ value, max, label, valueText, onCommit, onDrag, className }: Props) {
  const [dragged, setDragged] = useState<number | null>(null);
  const drag = (next: number | null) => {
    setDragged(next);
    onDrag?.(next);
  };
  return (
    <Radix.Root
      dir="ltr"
      min={0}
      max={Math.max(1, max)}
      step={1}
      disabled={!max}
      value={[max ? Math.min(dragged ?? value, max) : 0]}
      onValueChange={([next]) => drag(next)}
      onValueCommit={([next]) => {
        onCommit(next);
        drag(null);
      }}
      className={cn("relative flex h-6 w-full touch-none items-center select-none", className)}
    >
      <Radix.Track className="relative h-1.5 grow overflow-hidden rounded-full bg-surface-strong">
        <Radix.Range className="absolute h-full bg-brand" />
      </Radix.Track>
      <Radix.Thumb aria-label={label} aria-valuetext={valueText} className="block size-4 rounded-full bg-ink" />
    </Radix.Root>
  );
}

import { useEffect, useRef } from "react";
import { useText } from "@/i18n";
import { useKept } from "@/lib/back";
import { Button } from "./ui/button";

/** The end of a list: the rest comes before it is reached. A button too, where nothing scrolls it into sight. */
export function More({ busy, onMore }: { busy?: boolean; onMore: () => void }) {
  const { t } = useText();
  const end = useRef<HTMLDivElement>(null);
  const more = useRef(onMore);
  useEffect(() => {
    more.current = onMore;
  });
  useEffect(() => {
    if (busy || !end.current) return;
    const watcher = new IntersectionObserver(([entry]) => entry.isIntersecting && more.current(), { rootMargin: "800px" });
    watcher.observe(end.current);
    return () => watcher.disconnect();
  }, [busy]);
  return (
    <div ref={end} className="mt-6 flex justify-center">
      <Button disabled={busy} aria-busy={busy} onClick={onMore}>
        {busy ? t("loading") : t("showMore")}
      </Button>
    </div>
  );
}

/** A list that is here whole, drawn a part at a time. One on a page. */
export function useParts<Item>(items: Item[], step: number): { shown: Item[]; more: (() => void) | null } {
  const [count, setCount] = useKept("parts", step);
  return { shown: items.slice(0, count), more: count < items.length ? () => setCount(count + step) : null };
}

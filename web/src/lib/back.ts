import { useCallback, useLayoutEffect, useState } from "react";
import { useLocation } from "react-router-dom";

/**
 * A page left and come back to stands as it was. The router brings back how far the page itself was scrolled; here is
 * the rest of it: what was opened, typed or chosen, and how far a row was scrolled sideways. Kept by the entry of the
 * browser's history, as the router does: Back finds it, the same page opened anew starts from the beginning.
 */
const left = new Map<string, unknown>();

const usePlace = (name: string) => `${useLocation().key} ${name}`;

/** useState that Back finds as it was. `name`: one of its own on the page. */
export function useKept<Value>(name: string, first: Value) {
  const place = usePlace(name);
  const [value, setValue] = useState<Value>(() => (left.has(place) ? (left.get(place) as Value) : first));
  useLayoutEffect(() => {
    left.set(place, value); // a new place too: the address may change under a page that stays (a search, a chart's topic)
  }, [place, value]);
  return [value, setValue] as const;
}

/** A ref for a row that scrolls sideways. */
export function useKeptScroll(name: string) {
  const place = usePlace(name);
  return useCallback(
    (row: HTMLElement | null) => {
      if (!row) return;
      const was = left.get(place);
      if (typeof was === "number") row.scrollLeft = was;
      return () => void left.set(place, row.scrollLeft);
    },
    [place],
  );
}

import { queryOptions, useQueries, type QueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { create } from "zustand";
import { settingsQuery, useSettings } from "./session";
import { local } from "./utils";

/**
 * The app has more than one address, and some networks do not open one of them. From inside Telegram the person is sent
 * to one that answers here and now.
 */
const ANSWER_IN = 4000;
const ASK_AGAIN = 10_000;

async function answers(site: string): Promise<boolean> {
  try {
    // another address does not let this page read its answer; that there is one is enough. Never a kept copy: `?`
    await fetch(`${site}icon.png?${Date.now()}`, {
      method: "HEAD",
      mode: "no-cors",
      cache: "no-store",
      credentials: "omit",
      signal: AbortSignal.timeout(ANSWER_IN),
    });
    return true;
  } catch {
    return false;
  }
}

const answerQuery = (site: string) => queryOptions({ queryKey: ["site", site], queryFn: () => answers(site), staleTime: 0 });

const useOwn = create<{ site: string | null }>(() => ({ site: local.get<string | null>("site", null) }));
function setOwn(site: string) {
  local.set("site", site);
  useOwn.setState({ site });
}

/** Asked when the app opens: by the time an address is shown it is known which one opens from here. */
export async function lookForSite(queries: QueryClient) {
  const settings = await queries.fetchQuery(settingsQuery).catch(() => null);
  await Promise.all((settings?.sites ?? []).map((site) => queries.prefetchQuery(answerQuery(site))));
}

/**
 * The address to open: the person's own, or the first one that answers in its place, for that time only. Null: none
 * answers. Undefined: not known yet and there is no own one to show meanwhile.
 */
export function siteToOpen(sites: string[], own: string | null, answered: Record<string, boolean | undefined>) {
  const order = own === null ? sites : [own, ...sites.filter((site) => site !== own)];
  const first = order.find((site) => answered[site] !== false);
  if (first === undefined) return null;
  return answered[first] || first === own ? first : own === null ? undefined : own;
}

/**
 * The addresses to show: the person's own at once, where there is none yet a placeholder until one answers (`checking`).
 * The check goes on for as long as it is shown (the network may be another one by then). `closed`: none answers from
 * here, so all of them. A browser may still open one, it has its own way out.
 */
export function useSites() {
  const sites = useSettings().data?.sites ?? [];
  const asked = useQueries({
    queries: sites.map((site) => ({ ...answerQuery(site), refetchInterval: ASK_AGAIN, refetchOnReconnect: "always" as const })),
  });
  const saved = useOwn(({ site }) => site);
  const own = saved !== null && sites.includes(saved) ? saved : null; // the settings may have it no more
  const answered = Object.fromEntries(sites.map((site, index) => [site, asked[index].data]));
  const open = sites.length ? siteToOpen(sites, own, answered) : undefined;
  useEffect(() => {
    if (own === null && open) setOwn(open); // the first that answered stays the person's own, until they choose another
  }, [own, open]);
  return {
    sites,
    /** null: not known before the first answer */
    own: own ?? (open === null ? sites[0] : (open ?? null)),
    open,
    silent: sites.filter((site) => answered[site] === false),
    checking: sites.length > 0 && open === undefined,
    shown: open === null ? sites : open ? [open] : [],
    closed: open === null,
    choose: setOwn,
  };
}

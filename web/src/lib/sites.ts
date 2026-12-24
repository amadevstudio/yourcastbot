import { queryOptions, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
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

export interface Way {
  /** the person's own address: what they keep in a browser is there */
  own: string | null;
  /** the one that opens from here now; null: none answers */
  open: string | null;
}

const ownOf = (sites: string[]) => {
  const saved = local.get<string | null>("site", null);
  return saved !== null && sites.includes(saved) ? saved : null; // the settings may have it no more
};

/**
 * The first address that answered stays the person's own, until they choose another. Where it does not answer another
 * one stands in for it, for that time only.
 */
export async function findWay(sites: string[]): Promise<Way> {
  const own = ownOf(sites);
  const order = own === null ? sites : [own, ...sites.filter((site) => site !== own)];
  const tries = order.map(answers); // all at once: a closed one takes its whole time
  for (const [index, site] of order.entries()) {
    if (!(await tries[index])) continue;
    const now = ownOf(sites); // chosen while the addresses were asked
    if (now === null) local.set("site", site);
    return { own: now ?? site, open: site };
  }
  return { own: ownOf(sites), open: null };
}

const wayQuery = (sites: string[]) =>
  queryOptions({ queryKey: ["site", sites], queryFn: () => findWay(sites), staleTime: 0, gcTime: Infinity });

/** Asked when the app opens: by the time an address is shown it is known which one opens from here. */
export async function lookForSite(queries: QueryClient) {
  const settings = await queries.fetchQuery(settingsQuery).catch(() => null);
  if (settings?.sites.length) await queries.prefetchQuery(wayQuery(settings.sites));
}

/** What is shown before the first answer: this very address opens here for sure, the others may not. */
export const firstGuess = (sites: string[]) =>
  ownOf(sites) ?? sites.find((site) => site === document.baseURI) ?? sites[0] ?? null;

/**
 * The addresses to show: one at once, the check goes on behind it for as long as it is shown (the network may be another
 * one by then). `closed`: none answers from here, so all of them. A browser may still open one, it has its own way out.
 */
export function useSites() {
  const queries = useQueryClient();
  const sites = useSettings().data?.sites ?? [];
  const query = wayQuery(sites);
  const { data } = useQuery({
    ...query,
    enabled: sites.length > 0,
    refetchInterval: ASK_AGAIN,
    refetchOnReconnect: "always",
  });
  const guess = firstGuess(sites);
  const { own, open } = data ?? { own: guess, open: guess };
  const closed = data?.open === null;
  return {
    sites,
    own: own ?? guess,
    open,
    shown: closed ? sites : open ? [open] : [],
    closed,
    choose: async (site: string) => {
      local.set("site", site);
      await queries.cancelQueries(query); // its answer would be about the one before
      queries.setQueryData(query.queryKey, { own: site, open: site });
      await queries.invalidateQueries(query);
    },
  };
}

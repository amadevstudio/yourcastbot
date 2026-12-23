import { useQuery } from "@tanstack/react-query";
import { useSettings } from "./session";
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

/** The person's own address first: the one shown before, unless the settings have it no more. */
function inOrder(sites: string[]): { own: boolean; order: string[] } {
  const saved = local.get<string | null>("site", null);
  if (saved === null || !sites.includes(saved)) return { own: false, order: sites };
  return { own: true, order: [saved, ...sites.filter((site) => site !== saved)] };
}

/**
 * The first address that answered stays the person's own: what they keep in a browser is there. Where it does not
 * answer another one stands in for it, for that time only. Null: none answers.
 */
export async function siteThatAnswers(sites: string[]): Promise<string | null> {
  const { own, order } = inOrder(sites);
  const tries = order.map(answers); // all at once: a closed one takes its whole time
  for (const [index, site] of order.entries()) {
    if (!(await tries[index])) continue;
    if (!own) local.set("site", site);
    return site;
  }
  return null;
}

/**
 * The addresses to show: one at once, the check goes on behind it for as long as it is shown (the network may be another
 * one by then). `closed`: none answers from here, so all of them. A browser may still open one, it has its own way out.
 */
export function useSites(): { shown: string[]; closed: boolean } {
  const sites = useSettings().data?.sites ?? [];
  const { data } = useQuery({
    queryKey: ["site", sites],
    queryFn: () => siteThatAnswers(sites),
    enabled: sites.length > 0,
    staleTime: 0,
    refetchInterval: ASK_AGAIN,
    refetchOnReconnect: "always",
  });
  if (data === null) return { shown: sites, closed: true };
  return { shown: data ? [data] : inOrder(sites).order.slice(0, 1), closed: false };
}

import { useQuery } from "@tanstack/react-query";
import { useSettings } from "./session";
import { local } from "./utils";

/**
 * The app has more than one address, and some networks do not open one of them. From inside Telegram the person is sent
 * to one that answers here and now.
 */
const ANSWER_IN = 4000;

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

/**
 * The first address that was shown stays the person's own: what they keep in a browser is there. Where it does not
 * answer another one stands in for it, for that time only. When none answers, the best guess.
 */
export async function siteThatAnswers(sites: string[]): Promise<string> {
  const saved = local.get<string | null>("site", null);
  const own = saved !== null && sites.includes(saved) ? saved : null; // one the settings do not have any more is nobody's
  const order = own ? [own, ...sites.filter((site) => site !== own)] : sites;
  const tries = order.map(answers); // all at once: a closed one takes its whole time
  for (const [index, site] of order.entries()) {
    if (!(await tries[index])) continue;
    if (!own) local.set("site", site);
    return site;
  }
  return order[0];
}

/** Undefined while it is being found out. Asked anew each time it is shown: the network may be another one by then. */
export function useSite(): string | undefined {
  const sites = useSettings().data?.sites ?? [];
  return useQuery({
    queryKey: ["site", sites],
    queryFn: () => siteThatAnswers(sites),
    enabled: sites.length > 0,
    staleTime: 0,
  }).data;
}

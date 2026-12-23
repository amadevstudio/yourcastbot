import { useQuery } from "@tanstack/react-query";
import { useSettings } from "./session";
import { local } from "./utils";

/**
 * The app has more than one address, and some networks do not open one of them. From inside Telegram the person is sent
 * to one that answers here and now. It is remembered: what a browser keeps, it keeps for one address.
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

/** The one shown the last time while it answers, else the first that does; when none does, the best guess. */
export async function siteThatAnswers(sites: string[]): Promise<string> {
  const last = local.get<string | null>("site", null);
  const order = [...sites].sort((one, other) => Number(other === last) - Number(one === last));
  const tries = order.map(answers); // all at once: a closed one takes its whole time
  for (const [index, site] of order.entries()) {
    if (!(await tries[index])) continue;
    local.set("site", site);
    return site;
  }
  return order[0];
}

/** Undefined while it is being found out. */
export function useSite(): string | undefined {
  const sites = useSettings().data?.sites ?? [];
  return useQuery({
    queryKey: ["site", sites],
    queryFn: () => siteThatAnswers(sites),
    enabled: sites.length > 0,
    staleTime: 10 * 60_000,
  }).data;
}

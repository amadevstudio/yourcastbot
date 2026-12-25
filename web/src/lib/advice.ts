import { useQuery, type QueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { api, type Advised, type ForYou } from "./api";
import type { Track } from "./player";
import { useMe } from "./session";

const KEY = ["advice"];
const LOOKED = 1000; // on the screen for so long is seen; scrolled past is not
const TOGETHER = 400; // cards seen at once are told in one request

async function ask() {
  told.clear(); // a new answer may be another person's; what is told twice the server counts once
  return api.forYou();
}

/** Podcasts advised to the person: the bot's own list (app/service/recommend), new ones first, seen ones after. */
export function useAdvice() {
  const { data: me } = useMe();
  return useQuery({ queryKey: KEY, queryFn: ask, enabled: me?.signed_in === true });
}

/** What to play; nothing while the server does not know the episode's audio yet: its page plays it. */
export const trackOfAdvice = ({ show, episode, title, image, audio }: Advised): Track | null =>
  audio ? { showKey: show.show_key, episode, title, showTitle: show.title, image, audio } : null;

/** The list without this show, wherever it stood. */
export const without = (list: ForYou, show: string): ForYou => {
  const others = (items: Advised[]) => items.filter((item) => item.show.show_key !== show);
  return { ...list, new: others(list.new), seen: others(list.seen) };
};

export async function notInterested(queries: QueryClient, show: string) {
  await queries.cancelQueries({ queryKey: KEY }); // an answer on its way still has it
  queries.setQueryData<ForYou>(KEY, (list) => list && without(list, show));
  try {
    await api.notInterested(show);
  } finally {
    void queries.invalidateQueries({ queryKey: KEY });
  }
}

export async function pickMore(queries: QueryClient): Promise<number> {
  const { added } = await api.pickMore();
  if (added) await queries.invalidateQueries({ queryKey: KEY });
  return added;
}

const told = new Set<string>();
let waiting: string[] = [];
let telling: ReturnType<typeof setTimeout> | null = null;

/** The list on the screen is left as it is: a card seen today stays where it stands until tomorrow. */
function tell(show: string) {
  if (told.has(show)) return;
  told.add(show);
  waiting.push(show);
  telling ??= setTimeout(() => {
    const shows = waiting;
    waiting = [];
    telling = null;
    api.adviceSeen(shows).catch(() => shows.forEach((one) => told.delete(one))); // told when it is seen again
  }, TOGETHER);
}

/** For a card's element: tells the server once it has stood on the screen for a moment. */
export function useSeen<Element extends HTMLElement>(show: string, on: boolean) {
  const card = useRef<Element>(null);
  useEffect(() => {
    if (!on || !card.current) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const watcher = new IntersectionObserver(
      ([entry]) => {
        clearTimeout(timer);
        if (entry.isIntersecting) timer = setTimeout(() => tell(show), LOOKED);
      },
      { threshold: 0.6 },
    );
    watcher.observe(card.current);
    return () => {
      clearTimeout(timer);
      watcher.disconnect();
    };
  }, [show, on]);
  return card;
}

import type { QueryClient } from "@tanstack/react-query";
import type { ShowCard } from "./api";

const isCard = (value: object, key: string): value is ShowCard =>
  "show_key" in value && value.show_key === key && "title" in value && "image" in value && !("episode" in value);

/** A show's card anywhere in an answer: in a list, on a page of a list, under an advised episode. */
export function cardIn(answer: unknown, key: string, depth = 4): ShowCard | null {
  if (typeof answer !== "object" || answer === null || !depth) return null;
  if (isCard(answer, key)) return answer;
  for (const part of Object.values(answer)) {
    const found = cardIn(part, key, depth - (Array.isArray(answer) ? 0 : 1));
    if (found) return found;
  }
  return null;
}

/** The lists a show is opened from. */
const LISTS = ["search", "popular", "library", "top", "advice", "similar"];

/** What the list a person came from says of the show: its name and cover stand there while its host is slow. */
export function knownShow(queries: QueryClient, key: string): ShowCard | null {
  for (const { queryKey, state } of queries.getQueryCache().getAll()) {
    const found = LISTS.includes(String(queryKey[0])) ? cardIn(state.data, key) : null;
    if (found) return found;
  }
  return null;
}

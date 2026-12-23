import { beforeEach, expect, it, vi } from "vitest";
import { local } from "./utils";

vi.mock("./session", () => ({ useSettings: () => ({}) }));
const { siteThatAnswers } = await import("./sites");

const [one, two] = ["https://one.example/", "https://two.example/"];
let open: string[] = [];

beforeEach(() => {
  const kept = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => kept.get(key) ?? null,
    setItem: (key: string, value: string) => kept.set(key, value),
  });
  vi.stubGlobal("fetch", async (url: string) => {
    if (!open.some((site) => url.startsWith(site))) throw new TypeError("closed");
  });
});

it("stays with the first address it showed, another only stands in for it", async () => {
  open = [two];
  expect(await siteThatAnswers([one, two])).toBe(two); // the first one that answered here
  open = [one, two];
  expect(await siteThatAnswers([one, two])).toBe(two);
  open = [one];
  expect(await siteThatAnswers([one, two])).toBe(one); // another network
  open = [one, two];
  expect(await siteThatAnswers([one, two])).toBe(two); // back: what the browser keeps is there
  expect(await siteThatAnswers([one])).toBe(one); // the settings have it no more
});

it("guesses when none answers, and does not remember a guess", async () => {
  open = [];
  expect(await siteThatAnswers([one, two])).toBe(one);
  expect(local.get("site", null)).toBe(null);
});

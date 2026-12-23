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

it("shows the first address, or the one that answers, and stays with it", async () => {
  open = [one, two];
  expect(await siteThatAnswers([one, two])).toBe(one);
  open = [two];
  expect(await siteThatAnswers([one, two])).toBe(two);
  open = [one, two];
  expect(await siteThatAnswers([one, two])).toBe(two); // remembered: what the browser keeps is there
});

it("guesses when none answers, and does not remember a guess", async () => {
  open = [];
  expect(await siteThatAnswers([one, two])).toBe(one);
  expect(local.get("site", null)).toBe(null);
});

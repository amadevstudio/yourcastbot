import { beforeEach, expect, it, vi } from "vitest";
import { local } from "./utils";

vi.mock("./session", () => ({ useSettings: () => ({}), settingsQuery: {} }));
const { findWay, firstGuess } = await import("./sites");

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

it("stays with the first address that answered, another only stands in for it", async () => {
  open = [two];
  expect(await findWay([one, two])).toEqual({ own: two, open: two }); // the first one that answered here
  open = [one, two];
  expect(await findWay([one, two])).toEqual({ own: two, open: two });
  open = [one];
  expect(await findWay([one, two])).toEqual({ own: two, open: one }); // another network
  open = [one, two];
  expect(await findWay([one, two])).toEqual({ own: two, open: two }); // back: what the browser keeps is there
  expect(await findWay([one])).toEqual({ own: one, open: one }); // the settings have it no more
});

it("says when none answers, and remembers none of them", async () => {
  open = [];
  expect(await findWay([one, two])).toEqual({ own: null, open: null });
  expect(local.get("site", null)).toBe(null);
});

it("keeps the address chosen while the others were asked", async () => {
  open = [one, two];
  const way = findWay([one, two]);
  local.set("site", two);
  expect((await way).own).toBe(two);
  expect(local.get("site", null)).toBe(two);
});

it("shows the address the app is open at before any has answered", () => {
  vi.stubGlobal("document", { baseURI: two });
  expect(firstGuess([one, two])).toBe(two);
  local.set("site", one);
  expect(firstGuess([one, two])).toBe(one); // the person's own
  vi.stubGlobal("document", { baseURI: "https://three.example/" });
  local.set("site", null);
  expect(firstGuess([one, two])).toBe(one);
  expect(firstGuess([])).toBe(null);
});

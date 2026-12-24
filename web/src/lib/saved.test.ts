import { describe, expect, it, vi } from "vitest";

vi.hoisted(() => vi.stubGlobal("window", new EventTarget()));
import { chosen, isPersonal, MOST } from "./saved";

type Entry = Parameters<typeof chosen>[0][number];
const entry = (queryKey: string[], dataUpdatedAt: number, data: unknown = 1, status = "success") =>
  ({ queryKey, queryHash: queryKey.join(), state: { data, dataUpdatedAt, status, error: null } }) as unknown as Entry;
const keys = (entries: Entry[]) => entries.map(({ queryHash }) => queryHash);

describe("the answers kept in the browser", () => {
  it("are the newest ones, but always the person's own and the downloaded episodes'", () => {
    const shows = Array.from({ length: MOST + 10 }, (_, at) => entry(["show", `i${at}`], 100 + at));
    const kept = keys(chosen([entry(["me"], 1), entry(["library"], 1), entry(["episode", "i1", "a"], 1), entry(["episode", "i1", "b"], 1), ...shows], { "i1/a": {} }));
    expect(kept).toHaveLength(MOST);
    expect(kept).toEqual(expect.arrayContaining(["me", "library", "episode,i1,a", `show,i${MOST + 9}`]));
    expect(kept).not.toContain("episode,i1,b");
    expect(kept).not.toContain("show,i0");
  });
  it("are what came before a failure, and the start of a long list", () => {
    const [one] = chosen([entry(["episodes", "i1", ""], 1, { pages: [1, 2, 3, 4, 5], pageParams: [1, 2, 3, 4, 5] }, "error")], {});
    expect(one.state).toMatchObject({ status: "success", data: { pages: [1, 2, 3], pageParams: [1, 2, 3] } });
  });
  it("leave with the person, but for what is everyone's", () => {
    expect(["library", "progress", "show", "episode", "ai", "questions"].every((kind) => isPersonal({ queryKey: [kind] }))).toBe(true);
    expect(["me", "settings", "popular", "top"].some((kind) => isPersonal({ queryKey: [kind] }))).toBe(false);
  });
});

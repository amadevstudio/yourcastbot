import { beforeEach, describe, expect, it, vi } from "vitest";
import { downloads, taken, useDownloads, type Kept } from "./downloads";
import type { Track } from "./player";

vi.stubGlobal("fetch", () => new Promise(() => {})); // every download stays on its way

const track = (episode: string) => ({ showKey: "i1", episode, title: episode, audio: "https://host.example/a.mp3" }) as Track;
const kept = (...names: string[]) => Object.fromEntries(names.map((name) => [`i1/${name}`, { ...track(name), size: 1, at: 1 } as Kept]));

describe("the plan's limit of downloads", () => {
  beforeEach(() => useDownloads.setState({ kept: {}, loading: {} }));

  it("counts what is kept and what is on its way, an episode once", () => {
    useDownloads.setState({ kept: kept("a", "b") });
    expect(downloads.keep(track("c"), 3)).toBe(true);
    expect(taken(useDownloads.getState())).toBe(3);
    expect(downloads.keep(track("d"), 3)).toBe(false);
    expect(downloads.keep(track("a"), 3)).toBe(true); // here already
    expect(taken(useDownloads.getState())).toBe(3);
  });
  it("gives the place of a broken one to another, and asks for one to try again", () => {
    useDownloads.setState({ kept: kept("a", "b"), loading: { "i1/c": { track: track("c"), done: 0, size: 0, trouble: "network" } } });
    expect(downloads.keep(track("d"), 3)).toBe(true);
    expect(downloads.keep(track("c"), 3)).toBe(false);
  });
  it("leaves what is kept past the limit, and takes any number without one", () => {
    useDownloads.setState({ kept: kept("a", "b", "c", "d") });
    expect(downloads.keep(track("e"), 3)).toBe(false);
    expect(Object.keys(useDownloads.getState().kept)).toHaveLength(4);
    expect(downloads.keep(track("e"), null)).toBe(true);
    expect(downloads.keep(track("f"), 0)).toBe(false);
  });
});

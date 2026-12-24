import { beforeEach, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ saveProgress: vi.fn(), progress: vi.fn() }));
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
vi.mock("./downloads", () => ({ audioOf: () => undefined }));

class FakeAudio extends EventTarget {
  src = "";
  paused = true;
  ended = false;
  readyState = 4;
  currentTime = 0;
  duration = 3600;
  buffered = { length: 0 };
  removeAttribute() {
    this.src = "";
    this.currentTime = 0;
  }
  play() {
    this.paused = false;
    this.dispatchEvent(new Event("play"));
    return Promise.resolve();
  }
  pause() {
    this.paused = true;
    this.dispatchEvent(new Event("pause"));
  }
}
const audio = new FakeAudio();
const page = Object.assign(new EventTarget(), { visibilityState: "visible" });
const kept = new Map<string, string>();
vi.stubGlobal("Audio", function () { return audio; });
vi.stubGlobal("HTMLMediaElement", { HAVE_METADATA: 1 });
vi.stubGlobal("window", new EventTarget());
vi.stubGlobal("document", page);
vi.stubGlobal("navigator", {});
vi.stubGlobal("localStorage", {
  getItem: (key: string) => kept.get(key) ?? null,
  setItem: (key: string, value: string) => kept.set(key, value),
  removeItem: (key: string) => kept.delete(key),
});
const { player, setListener, usePlayer, guestPlace } = await import("./player");
const { ApiError } = await import("./api");

const track = { showKey: "i1", episode: "a", title: "", showTitle: "", image: "", audio: "https://a.example/a.mp3" };
const elsewhere = (position: number) => api.progress.mockResolvedValue([{ show_key: "i1", episode: "a", position }]);
const plays = (seconds: number) => {
  audio.currentTime += seconds;
  audio.dispatchEvent(new Event("timeupdate"));
};
const settled = () => vi.advanceTimersByTimeAsync(0);
const saved = () => api.saveProgress.mock.calls.map(([, , place]) => place.position);

beforeEach(async () => {
  vi.useFakeTimers();
  kept.clear();
  api.saveProgress.mockReset().mockResolvedValue(undefined);
  api.progress.mockReset().mockResolvedValue([]);
  await setListener(true, true);
  player.forget();
  // ten minutes in, paused here; an hour later another device is at the fortieth
  player.play(track, 600);
  audio.dispatchEvent(new Event("loadedmetadata"));
  plays(1);
  audio.pause();
  await settled();
  api.saveProgress.mockClear();
  await vi.advanceTimersByTimeAsync(3600_000);
});

it("goes on from where the other device stopped, and never saves the old place over it", async () => {
  elsewhere(2400);
  player.toggle();
  plays(0.3); // before the answer
  await settled();
  expect(audio.currentTime).toBe(2400);
  await vi.advanceTimersByTimeAsync(16_000);
  plays(1);
  expect(saved()).toEqual([2401]);
});

it("shows it once the page is looked at again", async () => {
  elsewhere(2400);
  window.dispatchEvent(new Event("focus"));
  await settled();
  expect(usePlayer.getState()).toMatchObject({ time: 2400, playing: false });
  expect(saved()).toEqual([]);
});

it("does not save an episode nobody touched when another one starts", async () => {
  player.play({ ...track, episode: "b" }, 0);
  await settled();
  expect(saved()).toEqual([]);
});

it("stays where the listener put it", async () => {
  elsewhere(2400);
  player.seek(100);
  player.toggle();
  plays(1);
  await settled();
  expect(audio.currentTime).toBe(101);
  player.play(track, 50); // a time in the text
  await settled();
  expect(audio.currentTime).toBe(50);
});

it("goes on without a network, and says later when it was heard", async () => {
  api.progress.mockRejectedValue(new ApiError(0));
  api.saveProgress.mockRejectedValue(new ApiError(0));
  player.toggle();
  await settled();
  plays(30);
  await settled();
  expect(guestPlace("i1", "a")?.position).toBe(631);
  audio.pause();
  await settled();
  await vi.advanceTimersByTimeAsync(600_000);
  api.saveProgress.mockReset().mockResolvedValue(undefined);
  await setListener(true, true);
  expect(api.saveProgress).toHaveBeenCalledWith("i1", "a", expect.objectContaining({ ago: expect.closeTo(600, 0), guest: false }));
  expect(guestPlace("i1", "a")).toBe(null);
});

it("tells what a guest heard from what the account did", async () => {
  await setListener(false);
  player.seek(700);
  player.toggle();
  plays(1);
  expect(guestPlace("i1", "a")?.position).toBe(701);
  await setListener(true, false);
  expect(api.saveProgress).toHaveBeenCalledWith("i1", "a", expect.objectContaining({ position: 701, guest: true }));
});

it("says that a file is slow to come only after a while, and takes it back once it plays", () => {
  vi.useFakeTimers();
  usePlayer.setState({ waiting: true });
  vi.advanceTimersByTime(11_000);
  expect(usePlayer.getState().slow).toBe(false);
  vi.advanceTimersByTime(2000);
  expect(usePlayer.getState().slow).toBe(true);
  audio.dispatchEvent(new Event("playing"));
  expect(usePlayer.getState().slow).toBe(false);
  vi.advanceTimersByTime(60_000);
  expect(usePlayer.getState().slow).toBe(false);
  vi.useRealTimers();
});

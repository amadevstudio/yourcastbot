import { beforeEach, expect, it, vi } from "vitest";

const browser = { onLine: true };
let answers = true;
const fetched = vi.fn(async () => {
  if (!answers) throw new TypeError("no network");
});

async function opened() {
  vi.resetModules();
  vi.stubGlobal("window", new EventTarget());
  return import("./offline");
}
async function browserSays(onLine: boolean) {
  browser.onLine = onLine;
  window.dispatchEvent(new Event(onLine ? "online" : "offline"));
  await vi.advanceTimersByTimeAsync(0);
}

beforeEach(() => {
  vi.useFakeTimers();
  fetched.mockClear();
  answers = browser.onLine = true;
  vi.stubGlobal("navigator", browser);
  vi.stubGlobal("document", { baseURI: "https://one.example/" });
  vi.stubGlobal("fetch", fetched);
});

it("does not believe a browser that says there is no network while the server answers", async () => {
  const { isOnline } = await opened();
  await browserSays(false);
  expect(fetched).toHaveBeenCalledOnce();
  expect(isOnline()).toBe(true);
});

it("says so when the network is gone, and finds it back though the browser never tells", async () => {
  const { isOnline, whenBack } = await opened();
  const back = vi.fn();
  whenBack(back);
  answers = false;
  await browserSays(false);
  expect(isOnline()).toBe(false);
  await vi.advanceTimersByTimeAsync(11_000);
  expect(isOnline()).toBe(false);
  answers = true;
  await vi.advanceTimersByTimeAsync(5000);
  expect(isOnline()).toBe(true);
  expect(back).toHaveBeenCalledOnce();
  fetched.mockClear();
  await vi.advanceTimersByTimeAsync(60_000);
  expect(fetched).not.toHaveBeenCalled();
});

it("learns from the app's own requests", async () => {
  browser.onLine = false;
  const { isOnline, heardOf } = await opened();
  expect(isOnline()).toBe(false);
  heardOf(true); // the browser was wrong
  expect(isOnline()).toBe(true);
  heardOf(false); // and now it is right, without an event of its own
  expect(isOnline()).toBe(false);
  browser.onLine = true;
  heardOf(false); // one request lost with a network there
  expect(isOnline()).toBe(true);
});

import { expect, it, vi } from "vitest";

/** A Telegram that writes down what the app asks of it. */
it("what opens in Telegram folds the Mini App away, after it was asked for", async () => {
  const asked: string[] = [];
  vi.stubGlobal("location", { hash: "#tgWebAppData=user%3D%257B%257D" });
  vi.useFakeTimers();
  vi.doMock("@tma.js/sdk", () => {
    const part = new Proxy({}, { get: () => () => ({ then: () => {} }) });
    return {
      init: () => {},
      backButton: part,
      viewport: part,
      swipeBehavior: part,
      miniApp: { mount: () => {}, ready: () => {}, close: () => asked.push("close") },
      openTelegramLink: () => asked.push("link"),
      shareURL: () => asked.push("share"),
    };
  });
  const telegram = await import("./telegram");
  await telegram.startTelegram();
  await telegram.share("An episode", "https://t.me/bot?start=x");
  expect(asked).toEqual(["share"]);
  vi.runAllTimers();
  telegram.openTelegram("https://t.me/bot");
  vi.runAllTimers();
  expect(asked).toEqual(["share", "close", "link", "close"]);
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

import { expect, it, vi } from "vitest";

vi.mock("./session", () => ({ useSettings: () => ({}), settingsQuery: {} }));
const { siteToOpen } = await import("./sites");

const [one, two] = ["https://one.example/", "https://two.example/"];
const sites = [one, two];

it("stays with the person's own address, another only stands in while it does not answer", () => {
  expect(siteToOpen(sites, two, { [one]: true, [two]: true })).toBe(two);
  expect(siteToOpen(sites, two, { [one]: true, [two]: false })).toBe(one);
  expect(siteToOpen(sites, two, {})).toBe(two); // shown at once, not asked yet
  expect(siteToOpen(sites, two, { [two]: false })).toBe(two); // nothing to put in its place yet
});

it("shows no address that has not answered to a person without their own", () => {
  expect(siteToOpen(sites, null, {})).toBe(undefined);
  expect(siteToOpen(sites, null, { [two]: true })).toBe(undefined); // the first in the settings is still asked
  expect(siteToOpen(sites, null, { [one]: false, [two]: true })).toBe(two);
  expect(siteToOpen(sites, null, { [one]: true })).toBe(one);
});

it("says when none answers", () => {
  expect(siteToOpen(sites, null, { [one]: false, [two]: false })).toBe(null);
  expect(siteToOpen(sites, one, { [one]: false, [two]: false })).toBe(null);
});

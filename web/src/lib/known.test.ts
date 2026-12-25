import { expect, it } from "vitest";
import { cardIn } from "./known";

const card = (show_key: string) => ({ show_key, title: "Show " + show_key, author: "", image: "https://a/1.jpg" });

it("a show's card is found wherever a list keeps it, an episode of it is not the show", () => {
  expect(cardIn({ shows: [card("i1"), card("i2")], episodes: [] }, "i2")?.title).toBe("Show i2");
  expect(cardIn([card("i1")], "i1")?.title).toBe("Show i1");
  expect(cardIn({ pages: [{ shows: [card("i1")], more: false }, { shows: [card("i3")] }] }, "i3")?.title).toBe("Show i3");
  expect(cardIn({ open: true, new: [{ show: card("i4"), title: "An episode" }], seen: [] }, "i4")?.title).toBe("Show i4");
  expect(cardIn({ episodes: [{ ...card("i5"), episode: "abc" }] }, "i5")).toBeNull();
  expect(cardIn(undefined, "i1")).toBeNull();
});

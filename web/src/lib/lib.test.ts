import { describe, expect, it } from "vitest";
import { languages, pickLanguage, translator } from "@/i18n";
import { en } from "@/i18n/en";
import { clock, cues, pieces } from "./time";

describe("time", () => {
  it("writes a clock", () => {
    expect([clock(0), clock(65), clock(3725), clock(NaN)]).toEqual(["0:00", "1:05", "1:02:05", "0:00"]);
  });
  it("finds the times in a text, not past the end and not inside a number", () => {
    expect(pieces("at 1:05 and 1:02:05, 23:59, 1.2:30", 3800)).toEqual([
      { text: "at " },
      { text: "1:05", at: 65 },
      { text: " and " },
      { text: "1:02:05", at: 3725 },
      { text: ", " },
      { text: "23:59", at: 1439 },
      { text: ", 1.2:30" },
    ]);
    expect(pieces("we met at 18:30", 600)).toEqual([{ text: "we met at 18:30" }]);
  });
  it("cuts a transcript at its marks", () => {
    expect(cues("Hi. [0:30] Tea [1:02:05] and [1:03:00] ")).toEqual([
      { at: null, text: "Hi." },
      { at: 30, text: "Tea" },
      { at: 3725, text: "and" },
    ]);
    expect(cues("no marks")).toEqual([{ at: null, text: "no marks" }]);
  });
});

describe("languages", () => {
  const slots = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();
  it.each(Object.entries(languages))("%s has every text with the same slots", (_, { messages }) => {
    for (const [key, text] of Object.entries(en)) {
      const own = messages[key as keyof typeof en];
      if (typeof text === "string") {
        expect((own as string).trim(), key).not.toBe("");
        expect(slots(own as string), key).toEqual(slots(text));
      } else for (const form of Object.values(own)) expect(slots(form as string), key).toEqual(["{count}"]);
      expect(JSON.stringify(own), key).not.toMatch(/[«»—]/);
    }
  });
  it("picks one by the browser's and Telegram's codes", () => {
    expect([pickLanguage(["fr", "pt-PT"]), pickLanguage([null, "ru-RU"]), pickLanguage(["zh"])]).toEqual(["pt-BR", "ru", "en"]);
  });
  it("counts and measures", () => {
    const ru = translator("ru");
    expect([1, 3, 5].map((n) => ru.count("episodeCount", n))).toEqual(["1 выпуск", "3 выпуска", "5 выпусков"]);
    expect(translator("en").length(3900)).toBe("1 hr 5 min");
    expect(translator("fa").length(300)).toContain("5");
    expect(ru.date("nonsense")).toBe("");
  });
});

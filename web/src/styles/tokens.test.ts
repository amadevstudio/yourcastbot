import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, it } from "vitest";

const files = (folder: string): string[] =>
  readdirSync(folder, { withFileTypes: true }).flatMap((entry) =>
    entry.isDirectory() ? files(join(folder, entry.name)) : [join(folder, entry.name)],
  );

it("only tokens.css names a colour, a font or a corner", () => {
  const raw = /#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|oklch)\(|font-family:\s*["']|(?:bg|text|border|font|rounded)-\[/i;
  const found = files("src")
    .filter((file) => /\.(tsx?|css)$/.test(file) && !/tokens\.|\.test\.|i18n|api-schema/.test(file))
    .flatMap((file) =>
      readFileSync(file, "utf8")
        .split("\n")
        .flatMap((line, index) => (raw.test(line) ? [`${file}:${index + 1}: ${line.trim()}`] : [])),
    );
  expect(found).toEqual([]);
});

it("a grid says its columns on a phone too: an unsaid one is as wide as its longest title", () => {
  const found = files("src")
    .filter((file) => file.endsWith(".tsx"))
    .flatMap((file) => readFileSync(file, "utf8").match(/"[^"\n]*\bgrid\b[^"\n]*"/g) ?? [])
    .filter((classes) => /(?:sm|md|lg|xl):grid-cols-/.test(classes) && !/(?:^"|\s)grid-cols-/.test(classes));
  // the frame of the page and of the bar are grids on a wide screen only
  expect(found.filter((classes) => !/\blg:grid\b/.test(classes))).toEqual([]);
});

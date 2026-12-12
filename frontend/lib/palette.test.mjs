import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { CHART, withAlpha } from "./palette.ts";

test("Recharts and the SVG kit share Afterburn colors and transparent fills", () => {
  const css = readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");
  const token = name => css.match(new RegExp("--" + name + ":\\s*([^;]+);"))?.[1];
  for (const [name, actual] of Object.entries({
    bg: CHART.bg, card: CHART.surface, "chart-grid": CHART.grid,
    "series-1": CHART.line, "series-2": CHART.atl, "text-faint": CHART.axis,
  })) assert.equal(actual, token(name), name);
  assert.equal(CHART.band, token("series-3") + "29");
  assert.equal(withAlpha(CHART.line, 0), CHART.line + "00");
  assert.equal(withAlpha(CHART.line, 1), CHART.line + "ff");
  assert.match(withAlpha(CHART.ok, 0.5), /^oklch\(.+ \/ 0\.5\)$/);
});

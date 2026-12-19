// Run: node --test lib/insights.test.ts   (Node >= 22.18 strips the types)
import { test } from "node:test";
import assert from "node:assert/strict";
import { bullets, figures, group, MACRO_THEMES, PIPELINE_THEMES, sentences } from "./insights.ts";

test("sentences keep abbreviations and decimals whole", () => {
  const s = sentences("U.S. officials examine cloud providers. Revenue hit $198.3 B in 2022. **Bold** works.");
  assert.deepEqual(s, ["U.S. officials examine cloud providers.", "Revenue hit $198.3 B in 2022.", "Bold works."]);
});

test("bullets read lists and fall back to sentences", () => {
  assert.deepEqual(bullets("- Launch A.\n* Buy B\n1. Build C"), ["Launch A.", "Buy B", "Build C"]);
  assert.deepEqual(bullets("One thing. Another thing."), ["One thing.", "Another thing."]);
  assert.deepEqual(bullets(null), []);
});

test("group puts every item in exactly one theme, biggest first", () => {
  const items = [
    "Export controls to China triggered congressional investigations.",
    "Regulatory scrutiny adds compliance risk.",
    "Investor sentiment is volatile as the stock swings.",
    "Nothing here matches.",
  ];
  const g = group(items, MACRO_THEMES, "Broader outlook");
  assert.equal(g.reduce((n, x) => n + x.items.length, 0), items.length);
  assert.equal(g[0].theme.key, "reg");
  assert.ok(g.some((x) => x.theme.key === "other"));
});

test("pipeline themes", () => {
  const g = group(["Pursue strategic acquisitions in AI inference.", "Accelerate next-generation GPU architectures."], PIPELINE_THEMES, "Other");
  assert.deepEqual(g.map((x) => x.theme.key).sort(), ["deal", "hw"]);
});

test("figures marks money, percents and multiples, and nothing else", () => {
  const f = figures("Revenue grew to $331.8 B (≈67% CAGR), leverage 1.3× and D/E ~0.71x in 2026.");
  assert.deepEqual(f.filter((p) => p.fig).map((p) => p.t), ["$331.8 B", "67%", "1.3×", "0.71x"]);
  assert.equal(f.map((p) => p.t).join(""), "Revenue grew to $331.8 B (≈67% CAGR), leverage 1.3× and D/E ~0.71x in 2026.");
});

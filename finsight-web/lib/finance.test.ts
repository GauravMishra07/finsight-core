// Run: node --test lib/finance.test.ts   (Node >= 22.18 strips the types)
import { test } from "node:test";
import assert from "node:assert/strict";
import { apportion, avgCost, byYear, cagr, costUsd, latest, markFigures, monthsToShow, parseMoney, peerRow, ratios, trend, UNTRACED, verdictFromMemo, yoy, type Metrics } from "./finance.ts";

test("monthly costs always show this month and the last, across a new year", () => {
  const row = (month: string, memos: number, cost_usd: number) => ({ month, memos, cost_usd, tokens: 0 });
  const got = monthsToShow({ month: "2027-01", months: [row("2027-01", 10, 0.08), row("2026-11", 4, 0.02)] });
  assert.deepEqual(got.map((m) => [m.month, m.memos]), [["2027-01", 10], ["2026-12", 0], ["2026-11", 4]]);
  assert.equal(avgCost(got[0]), 0.008);
  assert.equal(avgCost(got[1]), 0);
  assert.equal(costUsd(0.0138), "$0.0138");
  assert.equal(costUsd(80000), "$80,000.00");
});

test("parseMoney handles Python's formats", () => {
  assert.equal(parseMoney("$1,234"), 1234);
  assert.equal(parseMoney("$-5,000"), -5000);
  assert.equal(parseMoney("N/A"), null);
  assert.equal(parseMoney(""), null);
});

test("latest prefers history, falls back to the formatted value", () => {
  assert.equal(latest({ value: "$9", source: "", history: [{ fy: "2024", end: "", val: 7 }] }), 7);
  assert.equal(latest({ value: "$9", source: "", history: [] }), 9);
});

test("yoy uses the absolute previous value so a smaller loss reads as improvement", () => {
  const h = (a: number, b: number) => [{ fy: "1", end: "", val: a }, { fy: "2", end: "", val: b }];
  assert.equal(yoy(h(100, 110)), 0.1);
  assert.equal(yoy(h(-100, -50)), 0.5);
  assert.equal(yoy(h(0, 5)), null);
});

test("byYear merges series on fiscal year", () => {
  const m: Metrics = {
    Revenue: { value: "", source: "", history: [{ fy: "2023", end: "", val: 1 }, { fy: "2024", end: "", val: 2 }] },
    "Net Income": { value: "", source: "", history: [{ fy: "2024", end: "", val: 3 }] },
  };
  assert.deepEqual(byYear(m, ["Revenue", "Net Income"]), [{ fy: "2023", Revenue: 1 }, { fy: "2024", Revenue: 2, "Net Income": 3 }]);
});

test("ratios skip negative equity and band leverage", () => {
  const v = (n: number) => ({ value: `$${n}`, source: "" });
  const r = ratios({ Revenue: v(100), "Net Income": v(20), "Total Assets": v(300), "Total Liabilities": v(200), "Stockholders Equity": v(100) });
  assert.equal(r[0].value, 2);
  assert.equal(r[0].band, "Moderate leverage");
  assert.equal(r[1].level, "good");
  const neg = ratios({ "Total Liabilities": v(200), "Stockholders Equity": { value: "$-10", source: "" } });
  assert.equal(neg[0].value, null);
});

test("verdict ignores the heading's option list", () => {
  const memo = "# Memo\n## Final Underwriting Recommendation (Approve, Review, or Decline with justification)\n**Decline** due to leverage. We may review later.";
  assert.equal(verdictFromMemo(memo), "Decline");
  assert.equal(verdictFromMemo("## Final Underwriting Recommendation\nRecommendation: **Approved**"), "Approve");
  assert.equal(verdictFromMemo("no section"), null);
  assert.equal(verdictFromMemo("## 4. Final Underwriting Recommendation\n**Review** with conditions."), "Review");
});

const pts = (...v: [string, number][]) => v.map(([fy, val]) => ({ fy, end: "", val }));

test("cagr compounds over fiscal years and refuses sign changes", () => {
  assert.equal(cagr(pts(["2020", 100], ["2022", 121]))?.toFixed(4), "0.1000");
  assert.equal(cagr(pts(["2020", -100], ["2022", 121])), null);
  assert.equal(cagr(pts(["2020", 100])), null);
});

test("trend derives per-year ratios and growth; liabilities fall back to assets − equity", () => {
  const m: Metrics = {
    Revenue: { value: "", source: "", history: pts(["2023", 100], ["2024", 125]) },
    "Net Income": { value: "", source: "", history: pts(["2023", 10], ["2024", 25]) },
    "Total Assets": { value: "", source: "", history: pts(["2024", 200]) },
    "Stockholders Equity": { value: "", source: "", history: pts(["2024", 50]) },
  };
  const [a, b] = trend(m);
  assert.equal(a.growth, null);
  assert.equal(b.growth, 0.25);
  assert.equal(b.margin, 0.2);
  assert.equal(b.de, 3); // (200 − 50) / 50
  const p = peerRow("X", "X", m);
  assert.equal(p.fy, "2024");
  assert.equal(p.de, 3);
});

test("EBITDA margin per year and in peer rows; market cap reads the live value", () => {
  const m: Metrics = {
    Revenue: { value: "", source: "", history: pts(["2023", 100], ["2024", 200]) },
    EBITDA: { value: "", source: "", history: pts(["2024", 50]) },
    "Market Cap": { value: "$1,000", source: "", history: [], as_of: "2026-10-23" },
  };
  const [a, b] = trend(m);
  assert.equal(a.ebitdaMargin, null);
  assert.equal(b.ebitdaMargin, 0.25);
  const p = peerRow("X", "X", m);
  assert.equal(p.ebitda, 50);
  assert.equal(p.ebitdaMargin, 0.25);
  assert.equal(p.mcap, 1000);
  assert.equal(peerRow("Y", "Y", {}).mcap, null); // old cached reports have neither field
});

test("apportion makes rounded parts add up to the rounded total", () => {
  // 3 x 3.33 s shown in tenths would be 3.3 + 3.3 + 3.3 = 9.9, not 10.0
  assert.deepEqual(apportion([33.3, 33.3, 33.4], 100), [33, 33, 34]);
  const parts = apportion([2.26, 2.26, 2.26, 2.22], 9);
  assert.equal(parts.reduce((a, b) => a + b, 0), 9);
  assert.equal(apportion([60, 60], 100).reduce((a, b) => a + b, 0), 100); // overlapping parts are scaled down
  assert.deepEqual(apportion([], 0), []);
});

test("markFigures highlights exact figures only", () => {
  const nb = " "; // the critic returns figures exactly as the memo wrote them, narrow no-break spaces included
  const memo = `Revenue $12.0${nb}B, buyback $2.0${nb}B (2.0${nb}B again: $2.0${nb}B). Margin 155${nb}% vs 55${nb}%. $2.0${nb}Billion, $2.05${nb}B.`;
  const out = markFigures(memo, [`$2.0${nb}B`, `55${nb}%`, `$2.0${nb}B`]);
  assert.equal(out.split(UNTRACED).length - 1, 3); // two $2.0 B + one 55 %
  assert.ok(out.includes(`$12.0${nb}B,`)); // not inside $12.0 B
  assert.ok(out.includes(`155${nb}% vs [55${nb}%](${UNTRACED})`)); // not inside 155 %
  assert.ok(out.includes(`$2.0${nb}Billion, $2.05${nb}B.`)); // not a prefix of a longer word or number
  assert.equal(markFigures(memo, []), memo);
  assert.equal(markFigures("a (b) [c]", ["(b)"]), `a [(b)](${UNTRACED}) [c]`); // regex characters are escaped
});

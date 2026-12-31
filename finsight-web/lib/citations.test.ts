import { test } from "node:test";
import assert from "node:assert/strict";
import { citedIn, linkMarkers, sourceUrl, splitMarkers, stripMarkers, withSources } from "./citations.ts";

const filing = { url: "https://www.sec.gov/a.htm", viewer: "https://www.sec.gov/v" };
const sources = {
  F3: { id: "F3", title: "10-K passage", quote: "● We ended 2025 with $44.06 billion in cash and cash-equivalents today", url: null },
  X1: { id: "X1", title: "Revenue", quote: "FY2025 $1.0B", url: null },
  N1: { id: "N1", title: "News", quote: "q", url: "https://x.test/a" },
};

test("markers split, strip and link", () => {
  assert.deepEqual(splitMarkers("Costs rose [F3] [N1]."), ["Costs rose", { id: "F3" }, { id: "N1" }, "."]);
  assert.equal(stripMarkers("Costs rose [F3] [N1]."), "Costs rose.");
  assert.equal(linkMarkers("A [F3]. B [F9].", sources), "A [F3](#cite-F3). B."); // unknown marker goes
  assert.equal(linkMarkers("See [note] and [2024].", sources), "See [note] and [2024].");
});

test("sources open the right page", () => {
  const url = sourceUrl(sources.F3, filing)!;
  assert.ok(url.startsWith("https://www.sec.gov/a.htm#:~:text=We%20ended%202025"), url); // no leading bullet
  assert.ok(!url.split("text=")[1].includes("-"), url); // a bare "-" has a meaning in text fragments
  assert.equal(sourceUrl(sources.X1, filing), filing.viewer);
  assert.equal(sourceUrl(sources.X1, undefined), null);
  assert.equal(sourceUrl({ ...sources.N1, url: "javascript:alert(1)" }, filing), null);
});

test("exports list each cited source once", () => {
  assert.deepEqual(citedIn("a [X1] b [F3] c [X1]", sources).map((s) => s.id), ["X1", "F3"]);
  const out = withSources("Revenue $1.0B [X1].", { sources, filing });
  assert.ok(out.endsWith("## Sources\n- [X1] Revenue: FY2025 $1.0B <https://www.sec.gov/v>\n"), out);
  assert.equal(withSources("Old memo.", {}), "Old memo.");
});

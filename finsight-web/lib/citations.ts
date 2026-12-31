import type { Filing, Report, Source, Sources } from "./finance";

// Source markers the backend leaves in text (src/agents/citations.py): [F3] 10-K passage, [N2] news, [X4] SEC metric.
const MARK = / ?\[([FNPX]\d+)\]/g;

export const stripMarkers = (text: string) => text.replace(MARK, "");

/** Text split into plain parts and marker ids: "Costs rose [F3]." -> ["Costs rose", {id: "F3"}, "."]. */
export function splitMarkers(text: string): (string | { id: string })[] {
  return text.split(MARK).map((t, i) => (i % 2 ? { id: t } : t)).filter((t) => t !== "");
}

/** Turns markers into Markdown links that components/Markdown.tsx renders as source chips. Markers with no source go. */
export const linkMarkers = (text: string, sources: Sources) =>
  text.replace(MARK, (_, id: string) => (sources[id] ? ` [${id}](${CITE}${id})` : ""));
export const CITE = "#cite-";

/** Where a source opens: the 10-K scrolled to the quoted words, SEC's page of tagged figures, or the news article. */
export function sourceUrl(s: Source, filing: Filing | undefined): string | null {
  if (s.id[0] === "F" && filing) {
    // A text fragment (#:~:text=) makes the browser find and highlight the passage; short, so inline tags don't break it.
    const words = s.quote.replace(/^\W+/, "").split(/\s+/).slice(0, 8).join(" ");
    return `${filing.url}#:~:text=${encodeURIComponent(words).replace(/-/g, "%2D")}`;
  }
  if (s.id[0] === "X") return filing && s.title !== "Market Cap" ? filing.viewer : null;
  return s.url && /^https?:\/\//.test(s.url) ? s.url : null;
}

/** The sources a text cites, in order of first use. */
export function citedIn(text: string, sources: Sources | undefined): Source[] {
  const ids = new Set([...text.matchAll(MARK)].map((m) => m[1]));
  return [...ids].flatMap((id) => sources?.[id] ?? []);
}

/** The memo with its source list, for copying and downloading. */
export function withSources(text: string, r: Pick<Report, "sources" | "filing">): string {
  const cited = citedIn(text, r.sources);
  if (!cited.length) return text;
  const lines = cited.map((s) => {
    const url = sourceUrl(s, r.filing);
    return `- [${s.id}] ${s.title}: ${s.quote}${url ? ` <${url}>` : ""}`;
  });
  return `${text.trimEnd()}\n\n## Sources\n${lines.join("\n")}\n`;
}

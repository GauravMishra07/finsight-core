"use client";
import { createContext, useContext, useState } from "react";
import { createPortal } from "react-dom";
import { ExternalLink } from "lucide-react";
import { citedIn, sourceUrl, splitMarkers } from "@/lib/citations";
import type { Filing, Source, Sources } from "@/lib/finance";

/** Sources for every marker below: the report's by default, an answer's own inside the copilot. */
export const CiteContext = createContext<{ sources?: Sources; filing?: Filing }>({});

const KIND: Record<string, string> = { F: "SEC 10-K", N: "News", X: "SEC XBRL data", P: "Peer's SEC data" };
const CARD = 300;

/** A small marker after a statement; hover or focus shows the source, click opens it. */
export function Cite({ id }: { id: string }) {
  const { sources, filing } = useContext(CiteContext);
  const [at, setAt] = useState<{ left: number; top: number; up: boolean } | null>(null);
  const s = sources?.[id];
  if (!s) return null;
  const url = sourceUrl(s, filing);
  // Fixed and in a portal: tables and the chat panel scroll, and would clip it.
  const show = (e: React.SyntheticEvent<HTMLElement>) => {
    const r = e.currentTarget.getBoundingClientRect(), up = r.bottom > window.innerHeight - 200;
    setAt({ left: Math.max(8, Math.min(r.left, window.innerWidth - CARD - 8)), top: up ? r.top - 6 : r.bottom + 6, up });
  };
  const props = {
    className: "cite", onMouseEnter: show, onFocus: show, onMouseLeave: () => setAt(null), onBlur: () => setAt(null),
    "aria-label": `Source ${id}: ${KIND[id[0]]}, ${s.title}`,
  };
  return (
    <>
      {url ? <a {...props} href={url} target="_blank" rel="noreferrer">{id}</a> : <span {...props} role="note" tabIndex={0}>{id}</span>}
      {at && createPortal(
        <div
          role="tooltip"
          className="no-print pointer-events-none fixed z-50 rounded-md border border-line bg-surface p-3 text-xs shadow-lg"
          style={{ left: at.left, top: at.top, width: CARD, transform: at.up ? "translateY(-100%)" : undefined }}
        >
          <SourceBody s={s} />
          {url && <div className="mt-1.5 text-muted">Click to open the source</div>}
        </div>,
        document.body,
      )}
    </>
  );
}

function SourceBody({ s }: { s: Source }) {
  return (
    <>
      <div className="font-semibold text-ink">{KIND[s.id[0]]}{s.id[0] === "F" ? "" : ` · ${s.title}`}</div>
      <div className="mt-1 text-ink-2">{s.id[0] === "F" ? `“${s.quote}”` : s.quote}</div>
    </>
  );
}

/** Plain text with its markers as chips. */
export function Cited({ text }: { text: string }) {
  return <>{splitMarkers(text).map((p, i) => (typeof p === "string" ? p : <Cite key={i} id={p.id} />))}</>;
}

/** The numbered sources a text uses, listed under it (also printed in the PDF). */
export function SourceList({ text }: { text: string }) {
  const { sources, filing } = useContext(CiteContext);
  const cited = citedIn(text, sources);
  if (!cited.length) return null;
  return (
    <section className="mt-8 border-t border-line pt-4 text-xs">
      <h2 className="text-sm font-semibold">Sources</h2>
      <p className="mt-0.5 text-muted">
        X = audited SEC figures, matched by code. F = 10-K passages and N = news, chosen by the AI and checked for a match.
        Statements without a marker are the AI&apos;s own judgement.
      </p>
      <ul className="mt-3 space-y-2">
        {cited.map((s) => {
          const url = sourceUrl(s, filing);
          return (
            <li key={s.id} className="flex gap-2">
              <span className="num w-7 shrink-0 font-semibold text-accent">{s.id}</span>
              <span className="min-w-0">
                <SourceBody s={s} />
                {url && (
                  <a href={url} target="_blank" rel="noreferrer" className="mt-0.5 inline-flex items-center gap-1 text-accent underline">
                    Open source <ExternalLink size={11} aria-hidden />
                  </a>
                )}
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

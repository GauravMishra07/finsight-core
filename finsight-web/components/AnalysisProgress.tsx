"use client";
import { useEffect, useState } from "react";
import { Check, Loader2 } from "lucide-react";
import type { Progress } from "@/lib/api";

export type ProgressEvent = Progress & { at: number }; // at: when the browser received it (ms)

// The graph's levels (src/agents/graph.py); agents in one level run side by side.
// optional: shown only once it starts (the critic sends the memo back only when it finds a problem).
const ROUNDS: { label: string; agents: [string, string, string][]; optional?: boolean }[] = [
  { label: "Level 1", agents: [["extractor", "Filing ingest", "Reads the latest 10-K"], ["news", "News", "Recent headlines"]] },
  {
    label: "Level 2",
    agents: [["risk_analyst", "Risk analyst", "Financial figures from SEC, then a risk summary"], ["macro_reviewer", "Macro reviewer", "Industry, competitors and upcoming projects"]],
  },
  { label: "Level 3", agents: [["underwriter", "Underwriter", "Writes the credit memo"]] },
  { label: "Level 4", agents: [["critic", "Critic", "Checks every $ and % figure against the SEC data and analyst notes"]] },
  { label: "Level 5", agents: [["revision", "Revision", "The underwriter rewrites the figures the critic couldn't trace"]], optional: true },
];
// What the filing ingest is doing right now (telemetry.STREAM_STEPS).
const STEP_TEXT: Record<string, string> = {
  "pinecone.cache_check": "Checking whether this 10-K is already processed",
  "sec.filing_text": "Downloading the 10-K from SEC",
  chunk: "Splitting it into chunks",
  "ingest.embed_and_store": "Embedding the chunks into Pinecone (the slow part of a first run)",
  filing_search: "Searching the filing for the macro reviewer",
};

const sec = (ms: number) => `${(ms / 1000).toFixed(1)} s`;

export default function AnalysisProgress({ ticker, events }: { ticker: string; events: ProgressEvent[] }) {
  const [now, setNow] = useState(() => Date.now());
  const [t0] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(id);
  }, []);

  // Latest event: the underwriter starts again when the critic sends its memo back for a revision.
  const find = (name: string, status: "start" | "end") => [...events].reverse().find((e) => e.name === name && e.status === status);
  const steps = events.filter((e) => e.kind === "step");
  const current = [...steps].reverse().find((e) => e.status === "start" && !find(e.name, "end"));
  const embedded = !!find("chunk", "end");

  const detail = (key: string, fallback: string) => {
    if (key !== "extractor") return fallback;
    const end = find("extractor", "end");
    if (end) return embedded ? "Downloaded, split into chunks and embedded" : "Already in Pinecone, so it was reused";
    return current ? STEP_TEXT[current.name] : fallback;
  };

  return (
    <div className="mx-auto max-w-xl px-4 py-16">
      <h1 className="text-2xl font-semibold tracking-tight">Analysing {ticker}</h1>
      <p className="mt-1 text-sm text-ink-2">
        Usually under a minute; a company&apos;s first run takes longer while its 10-K is embedded.{" "}
        <span className="num whitespace-nowrap">{Math.floor((now - t0) / 1000)} s elapsed</span>.
      </p>
      {!events.length && (
        <p role="status" className="mt-4 text-sm text-muted">
          {now - t0 < 8000 ? "Finding the latest 10-K on SEC…" : "Waking the server. After a quiet spell the free server takes up to a minute to start."}
        </p>
      )}
      <ol className="mt-6 space-y-4" aria-live="polite">
        {ROUNDS.filter((r) => !r.optional || r.agents.some(([k]) => find(k, "start"))).map((r) => (
          <li key={r.label}>
            <div className="text-xs font-semibold uppercase tracking-wide text-muted">
              {r.label}
              {r.agents.length > 1 && <span className="ml-2 font-normal normal-case tracking-normal">side by side</span>}
            </div>
            <ul className="mt-1 space-y-1">
              {r.agents.map(([key, name, what]) => {
                const start = find(key, "start");
                const last = find(key, "end");
                const end = last && start && last.at >= start.at ? last : undefined;
                const active = !!start && !end;
                return (
                  <li key={key} className={`flex gap-3 rounded-lg p-3 ${active ? "border border-line bg-surface" : ""}`}>
                    <span
                      className={`mt-0.5 grid size-6 shrink-0 place-items-center rounded-full text-xs ${
                        end ? "bg-accent text-white" : active ? "border-2 border-accent text-accent" : "border border-line text-muted"
                      }`}
                    >
                      {end ? <Check size={14} aria-hidden /> : active ? <Loader2 size={14} className="animate-spin" aria-hidden /> : null}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className={`flex justify-between gap-3 ${start ? "font-medium" : "text-muted"}`}>
                        <span>{name}</span>
                        <span className="num text-sm font-normal text-muted">
                          {end?.ms !== undefined ? sec(end.ms) : start ? sec(now - start.at) : ""}
                        </span>
                      </div>
                      <div className="text-sm text-muted">{detail(key, what)}</div>
                    </div>
                  </li>
                );
              })}
            </ul>
          </li>
        ))}
      </ol>
      <p className="mt-6 text-xs text-muted">Live progress from the server. Keep this tab open.</p>
    </div>
  );
}

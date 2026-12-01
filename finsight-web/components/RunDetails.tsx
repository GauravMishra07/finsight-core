"use client";
import { CircleAlert, Clock } from "lucide-react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { axis, Tip } from "./Dashboard";
import type { Telemetry } from "@/lib/finance";

function IngestSection({ t }: { t: Telemetry }) {
  const st = (k: string) => t.steps[k]?.ms;
  if (st("pinecone.cache_check") === undefined) return null;
  const embed = st("ingest.embed_and_store");
  const batches = t.steps["pinecone.upsert"]?.count;
  return (
    <section className="rounded-lg border border-line bg-surface p-4">
      <h3 className="font-semibold">10-K processing</h3>
      {st("chunk") === undefined ? (
        <p className="mt-1 text-sm text-ink-2">
          This 10-K was already stored in Pinecone, so download, chunking and embedding were skipped. Checking took {secs(st("pinecone.cache_check")!)}.
        </p>
      ) : (
        <>
          <p className="text-xs text-muted">First time this 10-K was seen, so it was downloaded, split into chunks and embedded.</p>
          <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
            <Stat label="Download" value={secs(st("sec.filing_text") ?? 0)} sub="Full filing from SEC" />
            <Stat label="Chunking" value={secs(st("chunk")!)} sub="Clean HTML and split into passages" />
            <Stat
              label="Embedding and storing"
              value={embed === undefined ? "—" : secs(embed)}
              sub={`${batches ? `${batches} batches of up to 96 chunks, ` : ""}3 at a time, into Pinecone`}
            />
          </div>
        </>
      )}
    </section>
  );
}

// The graph's three supersteps (src/agents/graph.py): agents in one round run side by side.
const ROUNDS: [string, string][] = [
  ["extractor", "Round 1"], ["news", "Round 1"],
  ["risk_analyst", "Round 2"], ["macro_reviewer", "Round 2"],
  ["underwriter", "Round 3"],
];
const NAMES: Record<string, string> = {
  extractor: "Filing ingest", news: "News", risk_analyst: "Risk analyst", macro_reviewer: "Macro reviewer", underwriter: "Underwriter",
};

// Plain-English names for the @step timers. Steps nested inside these (sec.download, parse.*, the per-batch
// pinecone.embed_docs/upsert, embed_query/search inside filing_search) are left out so nothing is counted twice.
const STEPS: [string, [string, string, string][]][] = [
  ["Filing ingest", [
    ["sec.latest_10k", "Find the latest 10-K", "Asks SEC which annual report is the newest."],
    ["pinecone.cache_check", "Check if already processed", "If this 10-K is already stored in Pinecone, download, chunking and embedding are skipped."],
    ["sec.filing_text", "Download the 10-K", "Fetches the full filing from SEC."],
    ["chunk", "Split into chunks", "Cleans the HTML and cuts the text into short overlapping passages."],
    ["ingest.embed_and_store", "Embed and store", "Turns every chunk into a vector and saves it in Pinecone."],
    ["filing_search", "Search the filing", "Finds the 15 passages about strategy, competitors and risks for the macro reviewer."],
  ]],
  ["News", [["news.ddg", "Fetch news", "Recent headlines from DuckDuckGo."]]],
  ["Risk analyst", [
    ["sec.xbrl_concept", "Financial figures from SEC", "Revenue, debt, cash and so on, one SEC request per figure (includes the competitors' figures)."],
    ["market_cap", "Market cap", "Shares outstanding from SEC multiplied by the latest share price."],
    ["sec.filing_pages", "Backup: read statement pages", "Used only when SEC's structured data is missing."],
  ]],
  ["Macro reviewer", [["peer_metrics", "Competitor financials", "The same figures for up to 4 competitors."]]],
];

export const secs = (ms: number) => `${(ms / 1000).toFixed(1)} s`;
const usd = (n: number) => `$${n.toFixed(4)}`;
const int = (n: number) => n.toLocaleString();

export function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-lg border border-line bg-surface p-4">
      <div className="text-xs text-muted">{label}</div>
      <div className="num mt-1 text-2xl font-semibold tracking-tight">{value}</div>
      {sub && <div className="mt-1 text-xs text-muted">{sub}</div>}
    </div>
  );
}

export default function RunDetails({ t, cached }: { t?: Telemetry; cached?: boolean }) {
  if (!t) {
    return (
      <p className="max-w-3xl rounded-lg border border-line bg-surface p-6 text-sm text-muted">
        No run details for this report. Pre-generated samples and reports saved before this tab existed don&apos;t carry them. Re-run to measure a live run.
      </p>
    );
  }
  const rows = ROUNDS.filter(([k]) => k in t.nodes).map(([k, round]) => ({ name: NAMES[k], round, ms: t.nodes[k] }));
  const groups = STEPS.map(([agent, defs]) => [
    agent,
    defs.filter(([k]) => t.steps[k]).map(([key, name, what]) => ({ key, name, what, ...t.steps[key] })),
  ] as const).filter(([, items]) => items.length);

  return (
    <div className="space-y-4">
      {cached && (
        <p className="flex items-center gap-2 rounded-md border border-line bg-surface-2 px-3 py-2 text-sm">
          <Clock size={14} aria-hidden /> Served from the server&apos;s 6-hour report cache, so these numbers are for the cache lookup only. Re-run to measure the full pipeline.
        </p>
      )}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Total time" value={secs(t.total_ms)} sub="Request start to finish" />
        <Stat label="LLM cost" value={usd(t.cost_usd)} sub="At Groq list price (free tier)" />
        <Stat label="Tokens" value={int(t.tokens.input + t.tokens.output)} sub={`${int(t.tokens.input)} in · ${int(t.tokens.output)} out · ${int(t.tokens.cached)} cached`} />
        <Stat
          label="Rate-limit wait"
          value={secs(t.rate_limit_wait_ms)}
          sub={t.fallbacks ? `${t.fallbacks} call${t.fallbacks > 1 ? "s" : ""} used a fallback model` : "No fallback models used"}
        />
      </div>

      {!!rows.length && (
        <section className="rounded-lg border border-line bg-surface p-4">
          <h3 className="font-semibold">Time per agent</h3>
          <p className="text-xs text-muted">Agents in the same round run in parallel, so the bars overlap in time and don&apos;t add up to the total.</p>
          <div className="mt-3" style={{ height: rows.length * 44 + 30 }}>
            <ResponsiveContainer>
              <BarChart data={rows} layout="vertical" margin={{ left: 8, right: 16 }}>
                <CartesianGrid horizontal={false} stroke="var(--line)" />
                <XAxis type="number" {...axis} tickFormatter={(v: number) => `${v / 1000}s`} />
                <YAxis type="category" dataKey="name" {...axis} width={110} />
                <Tooltip cursor={{ fill: "var(--surface-2)" }} content={<Tip fmt={secs} head={(l) => `${l} · ${rows.find((r) => r.name === l)?.round}`} />} />
                <Bar dataKey="ms" name="Time" fill="var(--s1)" radius={[0, 4, 4, 0]} barSize={20} isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <details className="mt-2 text-sm">
            <summary className="cursor-pointer text-xs text-muted">View data</summary>
            <table className="num mt-2 w-full text-left text-xs">
              <thead className="text-muted"><tr><th className="py-1 pr-3 font-medium">Agent</th><th className="py-1 pr-3 font-medium">Round</th><th className="py-1 pr-3 font-medium">Time</th></tr></thead>
              <tbody>{rows.map((r) => <tr key={r.name} className="border-t border-line"><td className="py-1 pr-3">{r.name}</td><td className="py-1 pr-3">{r.round}</td><td className="py-1 pr-3">{secs(r.ms)}</td></tr>)}</tbody>
            </table>
          </details>
        </section>
      )}

      {!!t.llm.length && (
        <section className="rounded-lg border border-line bg-surface p-4">
          <h3 className="font-semibold">LLM calls</h3>
          <div className="overflow-x-auto">
            <table className="num mt-2 w-full text-left text-xs">
              <thead className="text-muted">
                <tr>{["Agent", "Model", "Tokens in", "Tokens out", "Time", "Cost", ""].map((h) => <th key={h} className="py-1 pr-3 font-medium">{h}</th>)}</tr>
              </thead>
              <tbody>
                {t.llm.map((c, i) => (
                  <tr key={i} className="border-t border-line">
                    <td className="py-1 pr-3">{(c.node && NAMES[c.node]) ?? c.node ?? "Chat"}</td>
                    <td className="py-1 pr-3">{c.model}</td>
                    <td className="py-1 pr-3">{int(c.input)}</td>
                    <td className="py-1 pr-3">{int(c.output)}</td>
                    <td className="py-1 pr-3">{secs(c.ms)}</td>
                    <td className="py-1 pr-3">{usd(c.cost)}</td>
                    <td className="py-1 pr-3">
                      {(c.fallback || c.wait_ms > 0) && (
                        <span className="inline-flex items-center gap-1 text-ink-2">
                          <CircleAlert size={12} className="text-warn" aria-hidden />
                          {[c.fallback && "Fallback model", c.wait_ms > 0 && `Rate-limited, waited ${secs(c.wait_ms)}`].filter(Boolean).join(" · ")}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <IngestSection t={t} />

      {!!groups.length && (
        <section className="rounded-lg border border-line bg-surface p-4">
          <h3 className="font-semibold">What each agent did</h3>
          <p className="text-xs text-muted">The individual tasks inside each agent and how long they took.</p>
          <div className="mt-3 space-y-4">
            {groups.map(([agent, items]) => (
              <div key={agent}>
                <div className="text-xs font-semibold uppercase tracking-wide text-muted">{agent}</div>
                <ul className="mt-1 divide-y divide-line">
                  {items.map(({ key, name, what, ms, count }) => (
                    <li key={key} className="flex items-baseline justify-between gap-4 py-2 text-sm">
                      <div>
                        <div>{name}</div>
                        <div className="text-xs text-muted">{what}</div>
                      </div>
                      <div className="num shrink-0 text-right">
                        {secs(ms)}
                        {count > 1 && <div className="text-xs text-muted">{count} requests, added up</div>}
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
          <p className="mt-3 text-xs text-muted">
            &ldquo;Added up&rdquo; means the requests ran at the same time, so their combined time can be longer than the agent actually took.
          </p>
        </section>
      )}
    </div>
  );
}

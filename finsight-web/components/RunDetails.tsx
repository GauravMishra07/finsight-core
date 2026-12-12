"use client";
import { ArrowDown, ArrowUp, CircleAlert, Clock } from "lucide-react";
import type { ReactNode } from "react";
import { Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipProps } from "recharts";
import { axis } from "./Dashboard";
import { apportion, type Telemetry } from "@/lib/finance";

// Every time on this tab is in tenths of a second, and every list of parts is rounded with `apportion`,
// so the parts shown always add up exactly to the total shown next to them.
const AGENTS: [string, string][] = [
  ["extractor", "Filing ingest"], ["news", "News"], ["risk_analyst", "Risk analyst"],
  ["macro_reviewer", "Macro reviewer"], ["underwriter", "Underwriter"],
  ["critic", "Critic"], ["revision", "Revision"], // absent on reports from before the critic; revision only when it found a problem
];
const CORE = AGENTS.slice(0, 5);
const NAME = Object.fromEntries(AGENTS);

// Wall-clock steps that run one after another inside each agent (see the @step / span names in the backend).
const PARTS: Record<string, [string, string][]> = {
  extractor: [
    ["sec.latest_10k", "Find the latest 10-K on SEC"],
    ["pinecone.cache_check", "Check if this 10-K is already in Pinecone"],
    ["sec.filing_text", "Download the 10-K"],
    ["chunk", "Split it into chunks"],
    ["ingest.embed_and_store", "Embed the chunks and store them in Pinecone"],
    ["filing_search", "Search the filing for the macro reviewer"],
  ],
  news: [["news.ddg", "Fetch news headlines"]],
  risk_analyst: [["risk.sec_data", "Fetch financial figures and market cap"]],
  macro_reviewer: [["macro.peer_data", "Fetch competitors' financial figures"]],
};
const LLM_TASK: Record<string, string> = {
  risk_analyst: "Write the risk summary (LLM)", macro_reviewer: "Write the macro and competitor review (LLM)", underwriter: "Write the credit memo (LLM)", revision: "Revise the memo after the critic's check (LLM)",
};

const ten = (ms: number) => Math.round(ms / 100);
const s10 = (t: number) => `${(t / 10).toFixed(1)} s`;
export const secs = (ms: number) => s10(ten(ms));
const usd = (n: number) => `$${n.toFixed(4)}`;
const int = (n: number) => n.toLocaleString();

export function Stat({ label, value, sub, children }: { label: string; value: string; sub?: string; children?: ReactNode }) {
  return (
    <div className="rounded-lg border border-line bg-surface p-4">
      <div className="text-xs text-muted">{label}</div>
      <div className="num mt-1 text-2xl font-semibold tracking-tight">{value}</div>
      {sub && <div className="mt-1 text-xs text-muted">{sub}</div>}
      {children}
    </div>
  );
}

// Mean per memo before the token-cost work, measured by evals/bench.py (before arm, sha dcf795a, MSFT+KO, 4 runs).
// shortcut: fixed numbers, re-measure with `python -m evals.bench` if prompts or models change.
const BASELINE = { cost: 0.00476, tokens: 10216 };

/** Good colour + down arrow when lower than the baseline; neutral + up arrow when higher, so it stays honest. */
function VsBaseline({ now, before, fmt }: { now: number; before: number; fmt: (n: number) => string }) {
  const pct = Math.round((1 - now / before) * 100);
  const lower = pct > 0;
  const Icon = lower ? ArrowDown : ArrowUp;
  return (
    <div className={`num mt-1 flex items-center gap-1 text-xs font-medium ${lower ? "text-good-ink" : "text-muted"}`}>
      <Icon size={12} aria-hidden />
      {Math.abs(pct)}% {lower ? "lower" : "higher"} than before optimisation ({fmt(before)} avg)
    </div>
  );
}

type Row = { label: string; t: number; note?: string };
type Part = { label: string; ms: number; note?: string };

/** Rows whose times (tenths) add up to `total`; whatever the named steps don't cover becomes "Other". */
function breakdown(named: Part[], totalMs: number, total: number, otherLabel: string): Row[] {
  const rest = Math.max(0, totalMs - named.reduce((a, r) => a + r.ms, 0));
  const all: Part[] = [...named, { label: otherLabel, ms: rest }];
  const t = apportion(all.map((r) => r.ms / 100), total);
  return all.map((r, i) => ({ label: r.label, note: r.note, t: t[i] })).filter((r) => r.t > 0 || r.label !== otherLabel);
}

function SumTable({ rows, total, totalLabel }: { rows: Row[]; total: number; totalLabel: string }) {
  return (
    <table className="num w-full text-left text-sm">
      <tbody>
        {rows.map((r) => (
          <tr key={r.label} className="border-t border-line first:border-t-0">
            <td className="py-1.5 pr-3">
              {r.label}
              {r.note && <div className="text-xs text-muted">{r.note}</div>}
            </td>
            <td className="w-20 py-1.5 text-right align-top">{s10(r.t)}</td>
          </tr>
        ))}
        <tr className="border-t-2 border-line font-semibold">
          <td className="py-1.5 pr-3">{totalLabel}</td>
          <td className="py-1.5 text-right">{s10(total)}</td>
        </tr>
      </tbody>
    </table>
  );
}

type Span = { name: string; start: number; len: number };
function SpanTip({ active, payload }: TooltipProps<number, string>) {
  const r = payload?.[0]?.payload as Span | undefined;
  if (!active || !r) return null;
  return (
    <div className="num rounded-md border border-line bg-surface px-3 py-2 text-xs shadow-sm">
      <div className="mb-1 font-semibold">{r.name}</div>
      <div className="text-ink-2">Starts at {s10(r.start)}, takes {s10(r.len)}, ends at {s10(r.start + r.len)}</div>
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
  const total = ten(t.total_ms);
  const starts = t.node_start_ms ?? {};
  const agents = AGENTS.filter(([k]) => k in starts && k in t.nodes);
  // Start and end are rounded separately, so start + length = end exactly on screen.
  const span = (k: string) => {
    const s = ten(starts[k]);
    return { start: s, len: ten(starts[k] + t.nodes[k]) - s };
  };
  const bars: Span[] = agents.map(([k, name]) => ({ name, ...span(k) }));
  const ran = (k: string) => agents.some(([a]) => a === k);

  // Levels: each one ends when the next starts, so the rows add up to the total by construction.
  let rounds: Row[] | null = null;
  if (CORE.every(([k]) => ran(k))) {
    const r1 = Math.min(span("extractor").start, span("news").start);
    const r2 = Math.min(span("risk_analyst").start, span("macro_reviewer").start);
    const uw = span("underwriter");
    const ck = ran("critic") ? span("critic") : null;
    const rv = ran("revision") ? span("revision") : null;
    const last = rv ? rv.start + rv.len : ck ? ck.start + ck.len : uw.start + uw.len;
    rounds = [
      { label: "Before the agents start", note: "Check SEC for the latest 10-K and look for a saved report", t: r1 },
      { label: "Level 1: Filing ingest and News, side by side", note: "Ends when the slower of the two finishes", t: r2 - r1 },
      { label: "Level 2: Risk analyst and Macro reviewer, side by side", note: "Ends when the slower of the two finishes", t: uw.start - r2 },
      { label: "Level 3: Underwriter writes the memo", t: (ck ? ck.start : uw.start + uw.len) - uw.start },
      ...(ck ? [{ label: "Level 4: Critic checks every figure", note: "No LLM: compares each $ and % figure with the SEC data and analyst notes", t: (rv ? rv.start : last) - ck.start }] : []),
      ...(rv ? [{ label: "Level 5: Underwriter revises the memo", note: "The critic found figures it couldn't trace", t: last - rv.start }] : []),
      { label: "After: send the report back", note: rv ? "Includes the critic's re-check of the revision" : undefined, t: total - last },
    ];
  }

  const agentRows = agents.map(([k, name]) => {
    const steps = t.node_steps?.[k] ?? {};
    const calls = t.llm.filter((c) => c.node === k);
    const wait = calls.reduce((a, c) => a + c.wait_ms, 0);
    const named: Part[] = [
      ...(PARTS[k] ?? []).filter(([s]) => steps[s]).map(([s, label]) => ({ label, ms: steps[s].ms })),
      ...(calls.length ? [{ label: LLM_TASK[k] ?? "LLM call", ms: calls.reduce((a, c) => a + c.ms, 0), note: calls.map((c) => c.model).join(", ") }] : []),
      ...(wait ? [{ label: "Wait for the LLM rate limit to reset", ms: wait }] : []),
    ];
    const len = span(k).len;
    const skipped = k === "extractor" && !!steps["pinecone.cache_check"] && !steps["chunk"];
    return { k, name, len, skipped, rows: breakdown(named, t.nodes[k], len, "Other (setup, retries, passing results on)") };
  });

  // Only a full memo run compares with the per-memo baseline; a cached lookup would show a fake -100%.
  const fullRun = !cached && !!rounds && t.cost_usd > 0;
  const costs = apportion(t.llm.map((c) => c.cost * 1e4), Math.round(t.cost_usd * 1e4));

  return (
    <div className="space-y-4">
      {cached && (
        <p className="flex items-center gap-2 rounded-md border border-line bg-surface-2 px-3 py-2 text-sm">
          <Clock size={14} aria-hidden /> Served from the server&apos;s 6-hour report cache, so the time is just the lookup. Re-run to measure the full pipeline.
        </p>
      )}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Total time" value={s10(total)} sub="From the request reaching the server to the report being sent" />
        <Stat label="LLM cost" value={usd(t.cost_usd)} sub="At Groq list price (we use the free tier)">
          {fullRun && <VsBaseline now={t.cost_usd} before={BASELINE.cost} fmt={usd} />}
        </Stat>
        <Stat label="Tokens" value={int(t.tokens.input + t.tokens.output)} sub={`${int(t.tokens.input)} in + ${int(t.tokens.output)} out`}>
          {fullRun && <VsBaseline now={t.tokens.input + t.tokens.output} before={BASELINE.tokens} fmt={int} />}
        </Stat>
        <Stat
          label="Rate-limit wait"
          value={secs(t.rate_limit_wait_ms)}
          sub={t.fallbacks ? `${t.fallbacks} call${t.fallbacks > 1 ? "s" : ""} used a backup model` : "No backup models used"}
        />
      </div>

      {!t.node_start_ms && !cached && (
        <p className="rounded-md border border-line bg-surface-2 px-3 py-2 text-sm">
          This report was measured before the detailed timeline existed. Re-run to see how the {s10(total)} adds up.
        </p>
      )}

      {rounds && (
        <section className="rounded-lg border border-line bg-surface p-4">
          <h3 className="font-semibold">How the {s10(total)} adds up</h3>
          <p className="text-xs text-muted">
            Agents in the same level run at the same time, so their bars overlap. Adding up every agent&apos;s time would count those overlaps twice.
          </p>
          <div className="mt-3" style={{ height: bars.length * 40 + 40 }}>
            <ResponsiveContainer>
              <BarChart data={bars} layout="vertical" margin={{ left: 8, right: 24 }}>
                <CartesianGrid horizontal={false} stroke="var(--line)" />
                <XAxis type="number" domain={[0, total]} {...axis} tickFormatter={(v: number) => `${Math.round(v / 10)}s`} />
                <YAxis type="category" dataKey="name" {...axis} width={110} />
                <Tooltip cursor={{ fill: "var(--surface-2)" }} content={<SpanTip />} />
                <Bar dataKey="start" stackId="a" fill="transparent" isAnimationActive={false} />
                <Bar dataKey="len" stackId="a" fill="var(--s1)" radius={4} barSize={18} isAnimationActive={false} />
                <ReferenceLine
                  x={total}
                  stroke="var(--axis)"
                  strokeDasharray="4 4"
                  label={{ value: "Report sent", position: "insideTopRight", fill: "var(--muted)", fontSize: 11 }}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="mt-3">
            <SumTable rows={rounds} total={total} totalLabel="Total time" />
          </div>
        </section>
      )}

      {!!agentRows.length && (
        <section className="rounded-lg border border-line bg-surface p-4">
          <h3 className="font-semibold">Inside each agent</h3>
          <p className="text-xs text-muted">The tasks each agent did, one after another. Each list adds up to that agent&apos;s bar in the timeline.</p>
          <div className="mt-3 grid gap-4 lg:grid-cols-2">
            {agentRows.map((a) => (
              <div key={a.k} className="rounded-md border border-line p-3">
                <div className="text-xs font-semibold uppercase tracking-wide text-muted">{a.name}</div>
                {a.skipped && <p className="mt-1 text-xs text-muted">This 10-K was already in Pinecone, so download, chunking and embedding were skipped.</p>}
                <SumTable rows={a.rows} total={a.len} totalLabel={`${a.name} total`} />
              </div>
            ))}
          </div>
        </section>
      )}

      {!!t.llm.length && (
        <section className="rounded-lg border border-line bg-surface p-4">
          <h3 className="font-semibold">LLM calls</h3>
          <p className="text-xs text-muted">Tokens and cost per call. How long each call took is listed under its agent above.</p>
          <div className="overflow-x-auto">
            <table className="num mt-2 w-full text-left text-xs">
              <thead className="text-muted">
                <tr>{["Agent", "Model", "Tokens in", "Tokens out", "Cost", ""].map((h) => <th key={h} className="py-1 pr-3 font-medium">{h}</th>)}</tr>
              </thead>
              <tbody>
                {t.llm.map((c, i) => (
                  <tr key={i} className="border-t border-line">
                    <td className="py-1 pr-3">{(c.node && NAME[c.node]) ?? c.node ?? "Chat"}</td>
                    <td className="py-1 pr-3">{c.model}</td>
                    <td className="py-1 pr-3">{int(c.input)}</td>
                    <td className="py-1 pr-3">{int(c.output)}</td>
                    <td className="py-1 pr-3">{usd(costs[i] / 1e4)}</td>
                    <td className="py-1 pr-3">
                      {(c.fallback || c.wait_ms > 0) && (
                        <span className="inline-flex items-center gap-1 text-ink-2">
                          <CircleAlert size={12} className="text-warn" aria-hidden />
                          {[c.fallback && "Backup model", c.wait_ms > 0 && `Waited ${secs(c.wait_ms)} for the rate limit`].filter(Boolean).join(" · ")}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
                <tr className="border-t-2 border-line font-semibold">
                  <td className="py-1 pr-3" colSpan={2}>Total</td>
                  <td className="py-1 pr-3">{int(t.tokens.input)}</td>
                  <td className="py-1 pr-3">{int(t.tokens.output)}</td>
                  <td className="py-1 pr-3">{usd(t.cost_usd)}</td>
                  <td />
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

"use client";
import { CircleAlert, Clock } from "lucide-react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { axis, Tip } from "./Dashboard";
import type { Telemetry } from "@/lib/finance";

// The graph's three supersteps (src/agents/graph.py): agents in one round run side by side.
const ROUNDS: [string, string][] = [
  ["extractor", "Round 1"], ["news", "Round 1"],
  ["risk_analyst", "Round 2"], ["macro_reviewer", "Round 2"],
  ["underwriter", "Round 3"],
];
const NAMES: Record<string, string> = {
  extractor: "Filing ingest", news: "News", risk_analyst: "Risk analyst", macro_reviewer: "Macro reviewer", underwriter: "Underwriter",
};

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
  const steps = Object.entries(t.steps).sort((a, b) => b[1].ms - a[1].ms);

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

      {!!steps.length && (
        <details className="rounded-lg border border-line bg-surface p-4 text-sm">
          <summary className="cursor-pointer font-semibold">All measured steps</summary>
          <p className="mt-1 text-xs text-muted">Steps nest inside agents and overlap across parallel branches, so they don&apos;t add up to the total.</p>
          <table className="num mt-2 w-full text-left text-xs">
            <thead className="text-muted"><tr><th className="py-1 pr-3 font-medium">Step</th><th className="py-1 pr-3 font-medium">Calls</th><th className="py-1 pr-3 font-medium">Time</th></tr></thead>
            <tbody>{steps.map(([k, v]) => <tr key={k} className="border-t border-line"><td className="py-1 pr-3">{k}</td><td className="py-1 pr-3">{v.count}</td><td className="py-1 pr-3">{secs(v.ms)}</td></tr>)}</tbody>
          </table>
        </details>
      )}
    </div>
  );
}

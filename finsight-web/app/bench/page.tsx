"use client";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { axis, Tip } from "@/components/Dashboard";
import { secs, Stat } from "@/components/RunDetails";
import summary from "@/public/bench/summary.json";

// Written by `python -m evals.bench --summarize`; rebuild the site to publish new numbers.
type Dist = { n: number; p50: number | null; p95: number | null; max: number | null; mean: number | null };
type Memo = {
  n: number; failed: number; dates: string[]; shas: string[];
  latency_ms: Dist; latency_ms_cold?: Dist; latency_ms_warm?: Dist;
  cost_usd: { mean: number; p95: number | null };
  tokens: { input: number; cached: number; output: number };
  fallback_rate: number; rate_limit_wait_share: number; per_day_on_free_quota: number | null;
  nodes_ms?: Record<string, Dist>;
  steps_ms?: Record<string, Dist>;
};
const S = summary as unknown as { generated: string; headline: Record<string, number>; arms: Record<string, { memo?: Memo }> };

const ARMS = (["before", "after"] as const).filter((a) => S.arms[a]?.memo);
const COLOR = { before: "var(--s1)", after: "var(--s2)" };
const LABEL = { before: "Baseline", after: "After speed work" };
const AGENTS: [string, string][] = [["extractor", "Filing ingest"], ["risk_analyst", "Risk analyst"], ["macro_reviewer", "Macro reviewer"], ["underwriter", "Underwriter"]];
const s = (ms: number | null | undefined) => (ms == null ? "—" : secs(ms));
const change = (v: number) => `${v > 0 ? "+" : ""}${(v * 100).toFixed(0)}%`;

export default function BenchPage() {
  const memo = (a: string) => S.arms[a].memo as Memo;
  const rows = AGENTS.map(([k, name]) => ({ name, ...Object.fromEntries(ARMS.map((a) => [a, memo(a).nodes_ms?.[k]?.p50 ?? 0])) }));
  const H = S.headline;

  return (
    <main className="mx-auto max-w-5xl px-4 py-6">
      <Link href="/" className="flex items-center gap-1 text-xs text-muted hover:text-ink">
        <ArrowLeft size={12} aria-hidden /> All companies
      </Link>
      <h1 className="mt-1 text-3xl font-semibold tracking-tight">Benchmarks</h1>
      <p className="mt-1 max-w-3xl text-sm text-ink-2">
        How long a credit memo takes and what it costs, timed by running the full app many times against the live server. Updated {S.generated.slice(0, 10)}.
      </p>

      {!ARMS.length && <p className="mt-6 text-sm text-muted">No benchmark runs yet.</p>}

      {ARMS.length === 1 && (
        <p className="mt-4 max-w-3xl rounded-md border border-line bg-surface-2 px-3 py-2 text-sm">
          These numbers are a <b>baseline</b>: {memo(ARMS[0]).n} memos timed on {memo(ARMS[0]).dates.join(", ")}, before the speed improvements.
          The same test hasn&apos;t been repeated since, so there is nothing to compare yet. When it is, this page shows both side by side.
        </p>
      )}

      {!!H.p50_latency_change && (
        <div className="mt-6 grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Stat label="Typical memo time, change" value={change(H.p50_latency_change)} />
          <Stat label="Slowest 5%, change" value={change(H.p95_latency_change)} />
          <Stat label="Cost per memo, change" value={change(H.cost_per_memo_change)} />
        </div>
      )}

      {ARMS.map((a) => {
        const m = memo(a);
        return (
          <section key={a} className="mt-6">
            <h2 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-muted">
              <span className="size-2.5 rounded-sm" style={{ background: COLOR[a] }} aria-hidden />
              {LABEL[a]} · {m.n} memos · code version {m.shas.join(", ")}
            </h2>
            <div className="mt-2 grid grid-cols-2 gap-3 md:grid-cols-4">
              <Stat label="Typical memo time" value={s(m.latency_ms.p50)} sub={`Slowest 5%: ${s(m.latency_ms.p95)}`} />
              <Stat label="First run of a company" value={s(m.latency_ms_cold?.p50)} sub={`Repeat run: ${s(m.latency_ms_warm?.p50)}`} />
              <Stat label="Cost per memo" value={`$${m.cost_usd.mean.toFixed(4)}`} sub={`${m.tokens.input.toLocaleString()} in · ${m.tokens.output.toLocaleString()} out tokens`} />
              <Stat label="Memos per day on free quota" value={m.per_day_on_free_quota?.toString() ?? "—"} sub={`Backup model used in ${(m.fallback_rate * 100).toFixed(0)}% of memos`} />
            </div>
            {m.steps_ms?.chunk && (
              <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
                <Stat label="10-K chunking" value={s(m.steps_ms.chunk.p50)} sub={`First-time runs only (${m.steps_ms.chunk.n} measured)`} />
                {m.steps_ms["ingest.embed_and_store"] ? (
                  <Stat label="Embedding and storing" value={s(m.steps_ms["ingest.embed_and_store"].p50)} sub="Real elapsed time, 3 batches at a time" />
                ) : (
                  <>
                    <Stat label="Embedding" value={s(m.steps_ms["pinecone.embed_docs"]?.p50)} sub="All batches added up; they run 3 at a time, so the real wait is shorter" />
                    <Stat label="Storing in Pinecone" value={s(m.steps_ms["pinecone.upsert"]?.p50)} sub="All batches added up, same as above" />
                  </>
                )}
              </div>
            )}
          </section>
        );
      })}

      {!!ARMS.length && (
        <section className="mt-6 rounded-lg border border-line bg-surface p-4">
          <h3 className="font-semibold">Typical time per agent</h3>
          <p className="text-xs text-muted">Risk analyst and macro reviewer run in parallel, so the bars don&apos;t add up to the total.</p>
          <div className="mt-3 h-72">
            <ResponsiveContainer>
              <BarChart data={rows} layout="vertical" margin={{ left: 8, right: 16 }} barGap={2}>
                <CartesianGrid horizontal={false} stroke="var(--line)" />
                <XAxis type="number" {...axis} tickFormatter={(v: number) => `${v / 1000}s`} />
                <YAxis type="category" dataKey="name" {...axis} width={110} />
                <Tooltip cursor={{ fill: "var(--surface-2)" }} content={<Tip fmt={secs} head={(l) => l} />} />
                {ARMS.length > 1 && <Legend formatter={(v: string) => <span style={{ color: "var(--ink-2)", fontSize: 12 }}>{v}</span>} />}
                {ARMS.map((a) => <Bar key={a} dataKey={a} name={LABEL[a]} fill={COLOR[a]} radius={[0, 4, 4, 0]} maxBarSize={20} isAnimationActive={false} />)}
              </BarChart>
            </ResponsiveContainer>
          </div>
          <details className="mt-2 text-sm">
            <summary className="cursor-pointer text-xs text-muted">View data</summary>
            <table className="num mt-2 w-full text-left text-xs">
              <thead className="text-muted"><tr><th className="py-1 pr-3 font-medium">Agent</th>{ARMS.map((a) => <th key={a} className="py-1 pr-3 font-medium">{LABEL[a]} (typical)</th>)}</tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.name} className="border-t border-line">
                    <td className="py-1 pr-3">{r.name}</td>
                    {ARMS.map((a) => <td key={a} className="py-1 pr-3">{s((r as Record<string, number | string>)[a] as number)}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </section>
      )}
    </main>
  );
}

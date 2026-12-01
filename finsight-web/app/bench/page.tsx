"use client";
import Link from "next/link";
import { ArrowLeft, Database } from "lucide-react";
import { secs, Stat } from "@/components/RunDetails";
import { apportion } from "@/lib/finance";
import summary from "@/public/bench/summary.json";

// Written by `python -m evals.bench --summarize`; rebuild the site to publish new numbers.
type MemoRow = { ticker: string; run: number; total_ms: number; nodes: Record<string, number>; new_filing: boolean };
type Memo = {
  n: number; dates: string[];
  cost_usd: { mean: number };
  tokens: { input: number; cached: number; output: number };
  per_day_on_free_quota: number | null;
  memos?: MemoRow[];
};
const S = summary as unknown as { generated: string; arms: Record<string, { memo?: Memo }> };

const ARMS = (["before", "after"] as const).filter((a) => S.arms[a]?.memo?.memos?.length);
const LABEL = { before: "Before the speed work", after: "After the speed work" };
const AGENTS: [string, string][] = [
  ["extractor", "Filing ingest"], ["news", "News"], ["risk_analyst", "Risk analyst"], ["macro_reviewer", "Macro reviewer"], ["underwriter", "Underwriter"],
];

const ten = (ms: number) => Math.round(ms / 100);
const s10 = (t: number) => `${(t / 10).toFixed(1)} s`;
const mean = (xs: number[]) => xs.reduce((a, b) => a + b, 0) / (xs.length || 1);
const n = (r: MemoRow, k: string) => r.nodes[k] ?? 0;

function ArmSection({ m }: { m: Memo }) {
  const rows = m.memos!;
  const avg = ten(mean(rows.map((r) => r.total_ms)));
  const companies = new Set(rows.map((r) => r.ticker)).size;
  const agents = AGENTS.filter(([k]) => rows.some((r) => k in r.nodes));
  const newFiling = rows.filter((r) => r.new_filing);

  // The graph runs in rounds; agents in one round run side by side, so a round lasts as long as its slower agent.
  // Averaging each round over the memos gives parts that add up to the average total.
  const parts: [string, string | undefined, number][] = [
    ["Round 1: Filing ingest" + (agents.some(([k]) => k === "news") ? " and News, side by side" : ""), undefined,
      mean(rows.map((r) => Math.max(n(r, "extractor"), n(r, "news"))))],
    ["Round 2: Risk analyst and Macro reviewer, side by side", "Lasts as long as the slower of the two", mean(rows.map((r) => Math.max(n(r, "risk_analyst"), n(r, "macro_reviewer"))))],
    ["Round 3: Underwriter writes the memo", undefined, mean(rows.map((r) => n(r, "underwriter")))],
  ];
  const named = parts.reduce((a, p) => a + p[2], 0);
  const all = [...parts, ["Other", "Finding the latest 10-K before the agents start, and handing results between rounds", Math.max(0, mean(rows.map((r) => r.total_ms)) - named)] as [string, string, number]];
  const shown = apportion(all.map((p) => p[2] / 100), avg);

  return (
    <>
      <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Average memo time" value={s10(avg)} sub={`Fastest ${secs(Math.min(...rows.map((r) => r.total_ms)))}, slowest ${secs(Math.max(...rows.map((r) => r.total_ms)))}`} />
        <Stat label="Average cost per memo" value={`$${m.cost_usd.mean.toFixed(4)}`} sub="At Groq list price (we use the free tier)" />
        <Stat label="Average tokens per memo" value={(m.tokens.input + m.tokens.output).toLocaleString()} sub={`${m.tokens.input.toLocaleString()} in + ${m.tokens.output.toLocaleString()} out`} />
        <Stat label="Memos per day on the free quota" value={m.per_day_on_free_quota?.toString() ?? "—"} sub="Groq allows 200,000 tokens a day" />
      </div>

      <section className="mt-4 rounded-lg border border-line bg-surface p-4">
        <h3 className="font-semibold">How the average {s10(avg)} adds up</h3>
        <table className="num mt-2 w-full text-left text-sm">
          <tbody>
            {all.map(([label, note], i) => (label === "Other" && !shown[i] ? null :
              <tr key={label} className="border-t border-line first:border-t-0">
                <td className="py-1.5 pr-3">{label}{note && <div className="text-xs text-muted">{note}</div>}</td>
                <td className="w-20 py-1.5 text-right align-top">{s10(shown[i])}</td>
              </tr>
            ))}
            <tr className="border-t-2 border-line font-semibold">
              <td className="py-1.5 pr-3">Average memo time</td>
              <td className="py-1.5 text-right">{s10(avg)}</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section className="mt-4 rounded-lg border border-line bg-surface p-4">
        <h3 className="font-semibold">Every memo we timed</h3>
        <p className="text-xs text-muted">
          {companies} companies, each analysed {Math.round(rows.length / companies)} times. Risk analyst and Macro reviewer run at the same time, so a row&apos;s agent times add up to more than its total.
        </p>
        <div className="overflow-x-auto">
          <table className="num mt-2 w-full whitespace-nowrap text-left text-xs">
            <thead className="text-muted">
              <tr>
                {["Company", "Run", "Total", ...agents.map(([, name]) => name)].map((h) => <th key={h} className="py-1 pr-3 font-medium">{h}</th>)}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i} className="border-t border-line">
                  <td className="py-1 pr-3">{r.ticker}</td>
                  <td className="py-1 pr-3">{r.run === 0 ? "1st" : `${r.run + 1}${r.run === 1 ? "nd" : r.run === 2 ? "rd" : "th"}`}</td>
                  <td className="py-1 pr-3 font-medium">{secs(r.total_ms)}</td>
                  {agents.map(([k]) => (
                    <td key={k} className="py-1 pr-3">
                      {k in r.nodes ? secs(r.nodes[k]) : "—"}
                      {k === "extractor" && r.new_filing && (
                        <span className="ml-1 inline-flex items-center gap-0.5 text-muted"><Database size={11} aria-hidden />new 10-K</span>
                      )}
                    </td>
                  ))}
                </tr>
              ))}
              <tr className="border-t-2 border-line font-semibold">
                <td className="py-1 pr-3" colSpan={2}>Average</td>
                <td className="py-1 pr-3">{s10(avg)}</td>
                {agents.map(([k]) => <td key={k} className="py-1 pr-3">{secs(mean(rows.filter((r) => k in r.nodes).map((r) => r.nodes[k])))}</td>)}
              </tr>
            </tbody>
          </table>
        </div>
        {newFiling.length > 0 && newFiling.length < rows.length && (
          <p className="mt-3 text-xs text-muted">
            <Database size={11} className="mr-1 inline" aria-hidden />
            {newFiling.length === 1 ? `Only 1 of the ${rows.length} memos` : `${newFiling.length} of the ${rows.length} memos`} had to download, chunk and embed a new 10-K
            ({newFiling.map((r) => `${r.ticker}: filing ingest ${secs(n(r, "extractor"))}`).join(", ")}). The others found their 10-K already in Pinecone
            (filing ingest {secs(mean(rows.filter((r) => !r.new_filing).map((r) => n(r, "extractor"))))} on average).
          </p>
        )}
      </section>
    </>
  );
}

export default function BenchPage() {
  const avgOf = (a: string) => mean(S.arms[a].memo!.memos!.map((r) => r.total_ms));

  return (
    <main className="mx-auto max-w-5xl px-4 py-6">
      <Link href="/" className="flex items-center gap-1 text-xs text-muted hover:text-ink">
        <ArrowLeft size={12} aria-hidden /> All companies
      </Link>
      <h1 className="mt-1 text-3xl font-semibold tracking-tight">Benchmarks</h1>
      <p className="mt-1 max-w-3xl text-sm text-ink-2">
        To measure speed and cost, we ran the full app end to end several times in a row against the live server and timed every memo.
        {ARMS.length === 1 && ` These are the ${S.arms[ARMS[0]].memo!.n} memos timed on ${S.arms[ARMS[0]].memo!.dates.join(", ")}, and every number below is their average.`}
      </p>

      {!ARMS.length && <p className="mt-6 text-sm text-muted">No benchmark runs yet.</p>}

      {ARMS.length === 2 && (
        <div className="mt-6 grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Stat label="Average memo time" value={`${secs(avgOf("before"))} → ${secs(avgOf("after"))}`} sub="Before → after the speed work" />
          <Stat
            label="Average cost per memo"
            value={`$${S.arms.before.memo!.cost_usd.mean.toFixed(4)} → $${S.arms.after.memo!.cost_usd.mean.toFixed(4)}`}
            sub="Before → after the speed work"
          />
        </div>
      )}

      {ARMS.map((a) => (
        <section key={a} className="mt-6">
          {ARMS.length > 1 && <h2 className="text-sm font-semibold uppercase tracking-wide text-muted">{LABEL[a]}</h2>}
          <ArmSection m={S.arms[a].memo!} />
        </section>
      ))}
    </main>
  );
}

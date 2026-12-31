"use client";
import { useRef, useState } from "react";
import { ChevronRight, CircleAlert, Wallet, X } from "lucide-react";
import { monthlyCosts, type MonthlyCosts } from "@/lib/api";
import { avgCost, costUsd, monthsToShow } from "@/lib/finance";

const name = (month: string) => new Date(`${month}-01T00:00:00Z`).toLocaleDateString("en-US", { month: "long", year: "numeric", timeZone: "UTC" });
const agent = (node: string | null) => (node ? node[0].toUpperCase() + node.slice(1).replace(/_/g, " ") : "Other");

/** The highlighted button on the signed-in home page, and the panel it opens: memo cost by month and per memo. */
export default function MonthlyCost() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [data, setData] = useState<MonthlyCosts | null>(null);
  const [error, setError] = useState("");

  const load = () => {
    setError("");
    monthlyCosts().then(setData, (e: Error) => setError(e.message));
  };
  const open = () => {
    dialog.current?.showModal();
    load();
  };

  const months = data ? monthsToShow(data) : [];
  const [now, last] = months;
  const top = Math.max(...months.map((m) => m.cost_usd), 0);

  return (
    <>
      <button
        type="button"
        onClick={open}
        className="inline-flex items-center gap-2 rounded-full bg-accent px-4 py-2 text-sm font-medium text-white shadow-lg shadow-accent/30 ring-4 ring-accent/20 transition hover:opacity-95 active:scale-[0.97]"
      >
        <Wallet size={16} aria-hidden /> Monthly cost
      </button>
      <dialog
        ref={dialog}
        aria-labelledby="cost-title"
        onClick={(e) => e.target === e.currentTarget && e.currentTarget.close()}
        className="m-auto max-h-[85dvh] w-[calc(100%-2rem)] max-w-2xl overflow-auto rounded-2xl border border-line bg-surface p-0 text-left text-ink shadow-2xl backdrop:bg-black/50"
      >
        <div className="p-5 sm:p-6">
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 id="cost-title" className="text-lg font-semibold">What your memos cost</h2>
              <p className="mt-1 text-sm text-muted">AI model cost at Groq&apos;s list price. You are not charged: FinSight runs on the free tier.</p>
            </div>
            <button type="button" onClick={() => dialog.current?.close()} aria-label="Close" className="rounded-md p-1.5 text-muted hover:bg-surface-2">
              <X size={18} aria-hidden />
            </button>
          </div>

          {error ? (
            <p role="alert" className="mt-5 text-sm">
              {error}{" "}
              <button type="button" onClick={load} className="font-medium text-accent hover:underline">Try again</button>
            </p>
          ) : !data ? (
            <p role="status" className="mt-5 text-sm text-muted">Loading your costs…</p>
          ) : (
            <>
              <div className="mt-5 grid gap-3 sm:grid-cols-2">
                {[now, last].map((m, i) => (
                  <div key={m.month} className={`rounded-lg border p-4 ${i ? "border-line" : "border-accent bg-accent/5"}`}>
                    <div className="text-xs text-muted">{name(m.month)}{i ? "" : " so far"}</div>
                    <div className="num mt-1 text-2xl font-semibold tracking-tight">{costUsd(m.cost_usd)}</div>
                    <div className="num mt-1 text-xs text-muted">
                      {m.memos ? `${m.memos.toLocaleString()} memo${m.memos === 1 ? "" : "s"}, ${costUsd(avgCost(m))} each on average` : "No memos recorded"}
                    </div>
                  </div>
                ))}
              </div>

              {months.length > 2 && (
                <section className="mt-6">
                  <h3 className="text-sm font-semibold">Month by month</h3>
                  <table className="num mt-2 w-full text-left text-xs">
                    <thead className="text-muted">
                      <tr>{["Month", "Memos", "Cost", ""].map((h) => <th key={h} className="py-1 pr-3 font-medium">{h}</th>)}</tr>
                    </thead>
                    <tbody>
                      {months.map((m) => (
                        <tr key={m.month} className="border-t border-line">
                          <td className="py-1.5 pr-3">{name(m.month)}</td>
                          <td className="py-1.5 pr-3">{m.memos.toLocaleString()}</td>
                          <td className="py-1.5 pr-3">{costUsd(m.cost_usd)}</td>
                          <td className="w-2/5 py-1.5" aria-hidden>
                            <div className="h-2 rounded-full bg-accent" style={{ width: `${top ? (m.cost_usd / top) * 100 : 0}%` }} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </section>
              )}

              <section className="mt-6">
                <h3 className="text-sm font-semibold">Memos this month</h3>
                <p className="mt-0.5 text-xs text-muted">
                  {data.memos.length
                    ? `Open a memo to see which model each agent used and what it cost.${now.memos > data.memos.length ? ` Showing the latest ${data.memos.length}.` : ""}`
                    : "Costs are recorded from your next new memo. Samples and saved reports cost nothing to open."}
                </p>
                <div className="mt-2 divide-y divide-line">
                  {data.memos.map((m) => (
                    <details key={m.id} className="group">
                      <summary className="flex cursor-pointer list-none items-center gap-2 py-2.5 text-sm [&::-webkit-details-marker]:hidden">
                        <ChevronRight size={14} className="shrink-0 text-muted transition group-open:rotate-90" aria-hidden />
                        <span className="font-semibold">{m.ticker}</span>
                        <span className="text-xs text-muted">{new Date(m.at).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</span>
                        <span className="num ml-auto">{costUsd(m.cost_usd)}</span>
                      </summary>
                      <div className="overflow-x-auto pb-3 pl-6">
                        <table className="num w-full text-left text-xs">
                          <thead className="text-muted">
                            <tr>{["Agent", "Model", "Tokens in", "Tokens out", "Cost"].map((h) => <th key={h} className="py-1 pr-3 font-medium">{h}</th>)}</tr>
                          </thead>
                          <tbody>
                            {m.calls.map((c, i) => (
                              <tr key={i} className="border-t border-line">
                                <td className="py-1 pr-3">{agent(c.node)}</td>
                                <td className="py-1 pr-3">
                                  {c.model}
                                  {c.fallback && <span className="mt-0.5 flex items-center gap-1 text-muted"><CircleAlert size={12} className="text-warn" aria-hidden /> Backup model</span>}
                                </td>
                                <td className="py-1 pr-3">{c.input.toLocaleString()}</td>
                                <td className="py-1 pr-3">{c.output.toLocaleString()}</td>
                                <td className="py-1 pr-3">{costUsd(c.cost)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                        {m.calls.some((c) => c.fallback) && (
                          <p className="mt-2 text-xs text-muted">A backup model steps in when the main one is busy. Its price per token differs, so similar memos can cost different amounts.</p>
                        )}
                      </div>
                    </details>
                  ))}
                </div>
              </section>
              <p className="mt-4 text-xs text-muted">Months follow UTC. Copilot questions are not included.</p>
            </>
          )}
        </div>
      </dialog>
    </>
  );
}

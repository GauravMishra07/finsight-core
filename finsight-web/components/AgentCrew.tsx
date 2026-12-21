"use client";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Check, ChevronDown, ChevronRight, FileSearch, FileText, LineChart, Newspaper, Play, RotateCcw, ShieldCheck, Users } from "lucide-react";
import VerdictBadge from "./VerdictBadge";
import { calm, spot } from "./Landing";
import { latest, pct, usd, verdictFromMemo, type Report } from "@/lib/finance";

// The six nodes of src/agents/graph.py; `key` matches telemetry.nodes, `stage` the graph's superstep.
const AGENTS = [
  { key: "extractor", icon: FileSearch, name: "Filing reader", stage: 0, line: "Finds the latest 10-K and makes it searchable.",
    reads: "SEC EDGAR", does: "Downloads the newest annual report, splits it into passages, indexes them in Pinecone and pulls the 15 most relevant to credit risk.", gives: "Filing passages the analysts can cite" },
  { key: "news", icon: Newspaper, name: "News scout", stage: 0, line: "Gathers recent headlines while the filing loads.",
    reads: "Live web news", does: "Needs only the ticker, so it starts at the same moment as the filing reader and is done long before it.", gives: "Recent headlines for macro context" },
  { key: "risk_analyst", icon: LineChart, name: "Risk analyst", stage: 1, line: "Turns audited XBRL data into five years of figures.",
    reads: "SEC XBRL statements", does: "Pulls revenue, net income, assets, liabilities, equity and EBITDA with five years of history, then writes a risk summary from those numbers.", gives: "Audited metrics and a risk view" },
  { key: "macro_reviewer", icon: Users, name: "Macro reviewer", stage: 1, line: "Places the company in its economy and competitive field.",
    reads: "Filing passages and news", does: "Writes the overview, macro outlook and upcoming projects, names the main competitors, rates each threat and fetches SEC figures for up to four of them.", gives: "Overview, macro view and a peer table" },
  { key: "underwriter", icon: FileText, name: "Underwriter", stage: 2, line: "Writes the credit memo and makes the call.",
    reads: "Everything the four analysts found", does: "Drafts the memo in fixed sections, from business overview to a final Approve, Review or Decline recommendation with its reasons.", gives: "A draft memo with a verdict" },
  { key: "critic", icon: ShieldCheck, name: "Critic", stage: 3, line: "Checks every $ and % figure before you see it.",
    reads: "The draft and the SEC data", does: "Traces each figure to the value its sentence claims, using rules, not a model. Any figure that doesn't match goes back to the underwriter with the correct value, and anything it can't confirm is flagged for you in the memo.", gives: "A verified memo and its traced share" },
];
const STAGES = ["Step 1 · side by side", "Step 2 · side by side", "Step 3", "Step 4"];
const PLAY_MS = 6500; // any run replays in this long, so a slow one doesn't drag

type Span = { start: number; dur: number };

/** Each agent's start and duration: the sample's real telemetry when it has it, else an even illustrative timeline. */
function timeline(r: Report | null | undefined): { spans: Span[]; real: boolean } {
  const tel = r?.telemetry;
  if (tel?.node_start_ms && AGENTS.every((a) => tel.node_start_ms?.[a.key] != null && tel.nodes[a.key] != null)) {
    const t0 = Math.min(...AGENTS.map((a) => tel.node_start_ms![a.key]));
    return { spans: AGENTS.map((a) => ({ start: tel.node_start_ms![a.key] - t0, dur: tel.nodes[a.key] })), real: true };
  }
  return { spans: AGENTS.map((a) => ({ start: a.stage * 1600, dur: a.stage === 3 ? 500 : a.key === "news" ? 600 : 1400 })), real: false };
}

/** What each agent contributed to the Microsoft sample report. */
function proof(key: string, r: Report): ReactNode {
  const m = r.financial_metrics ?? {};
  const rev = latest(m["Revenue"]), ni = latest(m["Net Income"]);
  const g = r.verification?.grounding;
  switch (key) {
    case "extractor":
      return <p>Microsoft&apos;s latest 10-K, searchable passage by passage. A filing read for the first time takes about 30 s; after that it comes from the cache.</p>;
    case "news":
      return <p>Its headlines feed the macro reviewer, and because it runs alongside the filing reader it adds no wait of its own.</p>;
    case "risk_analyst":
      return (
        <dl className="grid grid-cols-3 gap-2">
          {[["Revenue", usd(rev)], ["Net margin", pct(rev && ni !== null ? ni / rev : null)], ["History", `${m["Revenue"]?.history?.length ?? 0} years`]].map(([k, v]) => (
            <div key={k} className="rounded-lg bg-surface-2 px-2 py-1.5">
              <dt className="text-[10px] uppercase tracking-wide text-muted">{k}</dt>
              <dd className="num text-sm font-semibold">{v}</dd>
            </div>
          ))}
        </dl>
      );
    case "macro_reviewer":
      return (
        <ul className="flex flex-wrap gap-1.5">
          {(r.competitors ?? []).slice(0, 4).map((c) => (
            <li key={c.name} className="rounded-full border border-line bg-surface px-2.5 py-1 text-xs">
              <span className="font-medium">{c.ticker ?? c.name}</span>
              {c.threat && <span className="text-muted"> · {c.threat} threat</span>}
            </li>
          ))}
        </ul>
      );
    case "underwriter":
      return (
        <p className="flex flex-wrap items-center gap-2">
          Verdict: <VerdictBadge verdict={verdictFromMemo(r.final_memo)} small />
        </p>
      );
    case "critic":
      return g == null ? null : (
        <p className="inline-flex items-center gap-1.5 font-medium text-good-ink">
          <ShieldCheck size={15} aria-hidden /> {Math.round(g * 100)}% of figures traced to SEC data
          <span className="font-normal text-muted">· {r.verification?.revisions ?? 0} revision{r.verification?.revisions === 1 ? "" : "s"}</span>
        </p>
      );
  }
}

/** The six agents as a map you can click, with a replay of the real Microsoft run that lights each one up as it worked. */
export default function AgentCrew({ r }: { r: Report | null | undefined }) {
  const [sel, setSel] = useState(0);
  const [picked, setPicked] = useState(false); // a click takes over from the replay's auto-follow
  const [t, setT] = useState<number | null>(null); // replay clock, in real run ms
  const [playing, setPlaying] = useState(false);
  const [seen, setSeen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const autoplayed = useRef(false);
  const { spans, real } = timeline(r);
  const total = Math.max(...spans.map((s) => s.start + s.dur));

  const play = () => {
    setPicked(false);
    setT(0);
    setPlaying(true);
  };

  useEffect(() => {
    if (!playing) return;
    const t0 = performance.now();
    let id = 0;
    const tick = (now: number) => {
      const v = Math.min(total, ((now - t0) / PLAY_MS) * total);
      setT(v);
      if (v < total) id = requestAnimationFrame(tick);
      else setPlaying(false);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, [playing, total]);

  // Replays once when scrolled into view, after the sample has loaded (or failed), so the timings are the real ones.
  useEffect(() => {
    const el = root.current;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => e.isIntersecting && (setSeen(true), io.disconnect()), { threshold: 0.35 });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  useEffect(() => {
    if (seen && r !== undefined && !autoplayed.current && !calm()) {
      autoplayed.current = true;
      setT(0);
      setPlaying(true);
    }
  }, [seen, r]);

  const state = (k: number) => {
    const s = spans[k];
    if (t === null) return "idle";
    return t < s.start ? "wait" : t < s.start + s.dur ? "run" : "done";
  };
  // During a replay the panel follows the agent that started most recently.
  const latestStarted = t === null ? 0 : spans.reduce((best, s, k) => (s.start <= t && s.start >= spans[best].start ? k : best), 0);
  const cur = t !== null && !picked ? latestStarted : sel;
  const a = AGENTS[cur];
  const choose = (k: number) => {
    setSel(k);
    setPicked(true);
  };
  const secs = (ms: number) => (ms > 0 && ms < 100 ? "<0.1 s" : `${(ms / 1000).toFixed(1)} s`);

  const node = (k: number) => {
    const { icon: Icon, name } = AGENTS[k];
    const st = state(k);
    const s = spans[k];
    return (
      <button
        key={k}
        role="tab"
        id={`agent-tab-${k}`}
        aria-selected={cur === k}
        aria-controls="agent-panel"
        onClick={() => choose(k)}
        onMouseMove={spot}
        className={`spotlight group relative w-full overflow-hidden rounded-xl border p-3 text-left transition hover:-translate-y-0.5 hover:shadow-lg sm:p-4 ${
          cur === k ? "border-accent shadow-lg shadow-accent/15" : "border-line"
        } ${st === "wait" ? "opacity-50" : ""}`}
      >
        <span className="flex items-center gap-2.5">
          <span className={`relative grid size-9 shrink-0 place-items-center rounded-lg transition ${st === "run" || cur === k ? "bg-accent text-white" : "bg-accent/10 text-accent"}`}>
            {st === "run" && <span className="absolute -inset-1 rounded-xl bg-accent/30 motion-safe:animate-pulse" aria-hidden />}
            <Icon size={18} className="relative" aria-hidden />
          </span>
          <span className="min-w-0 flex-1">
            <span className="block text-sm font-semibold leading-tight">{name}</span>
            <span className="mt-0.5 block text-xs text-muted">
              {st === "run" ? "Working…" : st === "wait" ? "Queued" : st === "done" ? (
                <span className="inline-flex items-center gap-1 text-good-ink">
                  <Check size={12} aria-hidden /> Done{real && ` in ${secs(s.dur)}`}
                </span>
              ) : "Tap for details"}
            </span>
          </span>
        </span>
        {st === "run" && (
          <span className="absolute bottom-0 left-0 h-0.5 bg-accent" style={{ width: `${((t! - s.start) / s.dur) * 100}%` }} aria-hidden />
        )}
      </button>
    );
  };

  return (
    <div ref={root} className="space-y-6">
      <div>
        <div role="tablist" aria-label="The six agents" className="grid gap-2 md:grid-cols-[1fr_auto_1fr_auto_1fr_auto_1fr] md:items-center">
          {STAGES.map((label, s) => (
            <div key={label} className="contents">
              <div className={s === 3 ? "relative" : ""}>
                <p className="mb-1.5 text-[11px] font-medium uppercase tracking-wide text-muted">{label}</p>
                <div className="grid grid-cols-2 gap-2 md:grid-cols-1">
                  {AGENTS.map((ag, k) => (ag.stage === s ? node(k) : null))}
                </div>
                {s === 3 && (
                  <p className="mt-2 flex items-start gap-1.5 text-xs text-ink-2 md:absolute md:inset-x-0 md:top-full">
                    <RotateCcw size={13} className="mt-0.5 shrink-0 text-accent" aria-hidden />
                    Sends any mismatched figure back to the underwriter to fix, and flags anything it can&apos;t confirm
                  </p>
                )}
              </div>
              {s < 3 && (
                <span className="flex justify-center text-accent/60" aria-hidden>
                  <ChevronDown size={18} className="md:hidden" />
                  <ChevronRight size={18} className="hidden md:block" />
                </span>
              )}
            </div>
          ))}
        </div>

        <div className="mt-5 flex flex-wrap items-center gap-3 md:mt-14">
          <button
            onClick={play}
            className="inline-flex h-10 items-center gap-2 rounded-xl border border-line bg-surface px-4 text-sm font-medium transition hover:-translate-y-0.5 hover:border-accent active:scale-[0.97]"
          >
            {t === null ? <Play size={15} className="text-accent" aria-hidden /> : <RotateCcw size={15} className="text-accent" aria-hidden />}
            Example: Microsoft
          </button>
          <div className="min-w-40 flex-1">
            <div className="h-1.5 overflow-hidden rounded-full bg-surface-2">
              <div className="h-full rounded-full bg-accent" style={{ width: `${((t ?? 0) / total) * 100}%` }} />
            </div>
            <p className="num mt-1 text-xs text-muted">
              {real ? `${secs(t ?? 0)} of ${secs(total)} real time · sped up for the replay` : "Illustrative timing"}
            </p>
          </div>
        </div>
      </div>

      <div id="agent-panel" role="tabpanel" aria-labelledby={`agent-tab-${cur}`} className="rounded-2xl border border-line bg-surface p-5 shadow-xl sm:p-6">
        <div key={cur} className="word-in grid gap-5 lg:grid-cols-[3fr_2fr] lg:gap-8">
          <div>
          <div className="flex items-center gap-3">
            <span className="grid size-11 place-items-center rounded-xl bg-accent text-white shadow-lg shadow-accent/30">
              <a.icon size={22} aria-hidden />
            </span>
            <div>
              <p className="text-xs font-medium text-accent">Agent {cur + 1} of 6 · {STAGES[a.stage]}</p>
              <h3 className="text-lg font-semibold leading-tight">{a.name}</h3>
            </div>
          </div>
          <p className="mt-3 text-ink-2">{a.line}</p>
          <ol className="mt-4 space-y-2 text-sm">
            {[["Reads", a.reads], ["Does", a.does], ["Hands over", a.gives]].map(([k, v]) => (
              <li key={k} className="flex gap-3">
                <span className="w-20 shrink-0 pt-0.5 text-xs font-medium uppercase tracking-wide text-muted">{k}</span>
                <span className="flex-1">{v}</span>
              </li>
            ))}
          </ol>
          </div>
          {r && (
            <div className="border-t border-line pt-4 text-sm lg:border-l lg:border-t-0 lg:pl-8 lg:pt-0">
              <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted">
                In the Microsoft sample{real && ` · ${secs(spans[cur].dur)}`}
              </p>
              {proof(a.key, r)}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

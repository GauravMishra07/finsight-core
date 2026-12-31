"use client";
import { useState } from "react";
import {
  ChevronDown, CircleAlert, CircleCheck, CircleMinus, Compass, Gauge, Globe, Landmark, Scale, ShieldAlert, Swords,
  TrendingUp, Truck, type LucideIcon,
} from "lucide-react";
import { Cited } from "./Cite";
import Markdown from "./Markdown";
import { fmtRatio, pct, ratios, trend, type Metrics, type Ratio } from "@/lib/finance";
import { figures, group, MACRO_THEMES, sentences } from "@/lib/insights";

const ICONS: Record<string, LucideIcon> = {
  reg: Scale, geo: Globe, supply: Truck, macro: Landmark, market: TrendingUp, sec: ShieldAlert, comp: Swords, other: Compass,
};
const LEVEL = {
  good: { icon: CircleCheck, text: "text-good-ink", bg: "bg-good" },
  warn: { icon: CircleMinus, text: "text-ink", bg: "bg-warn" },
  crit: { icon: CircleAlert, text: "text-crit", bg: "bg-crit" },
} as const;
// Ratio label -> its key in finance.trend() rows, for the 5-year view.
const TREND_KEY: Record<string, "de" | "margin" | "ebitdaMargin" | "roa" | "roe" | "eqr" | "debtToEbitda" | "coverage"> = {
  "Liabilities / Equity": "de", "Net margin": "margin", "EBITDA margin": "ebitdaMargin",
  "Return on assets": "roa", "Return on equity": "roe", "Equity ratio": "eqr",
  "Debt / EBITDA": "debtToEbitda", "Interest coverage": "coverage",
};

/** Figures ($, %, ×) in analyst text, highlighted so the eye finds the numbers first. */
export function Figures({ text }: { text: string }) {
  return (
    <>
      {figures(text).map((p, i) =>
        p.fig ? <span key={i} className="num rounded bg-accent/10 px-1 font-semibold text-ink">{p.t}</span> : <Cited key={i} text={p.t} />,
      )}
    </>
  );
}

/** The bar's scale runs to twice the upper band edge; values past either end sit at the end. */
function Meter({ r }: { r: Ratio }) {
  const [lo, hi] = r.bounds, max = hi * 2;
  const at = (v: number) => `${Math.max(0, Math.min(1, v / max)) * 100}%`;
  const zones = r.higherIsBetter ? ["bg-crit", "bg-warn", "bg-good"] : ["bg-good", "bg-warn", "bg-crit"];
  return (
    <div className="relative mt-3 h-2" aria-hidden>
      <div className="absolute inset-0 flex overflow-hidden rounded-full opacity-30">
        <span className={zones[0]} style={{ width: at(lo) }} />
        <span className={zones[1]} style={{ width: `calc(${at(hi)} - ${at(lo)})` }} />
        <span className={`${zones[2]} flex-1`} />
      </div>
      {r.value !== null && (
        <span
          className="absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-surface bg-ink shadow transition-[left] duration-700"
          style={{ left: at(r.value) }}
        />
      )}
    </div>
  );
}

function Scorecard({ metrics }: { metrics: Metrics }) {
  const items = ratios(metrics);
  const rows = trend(metrics);
  const [sel, setSel] = useState(items[0]?.label);
  const r = items.find((x) => x.label === sel);
  const key = r && TREND_KEY[r.label];
  const hist = key ? rows.map((x) => ({ fy: x.fy, v: x[key] })).filter((x): x is { fy: string; v: number } => x.v !== null) : [];
  const top = Math.max(...hist.map((x) => Math.abs(x.v)), 1e-9);
  const fmt = (v: number) => (r?.unit === "x" ? `${v.toFixed(2)}x` : pct(v));
  const count = (l: string) => items.filter((x) => x.level === l).length;

  return (
    <section className="rounded-2xl border border-line bg-surface p-4 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 font-semibold"><Gauge size={18} className="text-accent" aria-hidden /> Credit risk scorecard</h2>
          <p className="mt-0.5 text-xs text-muted">Latest fiscal year from SEC XBRL. Tap a ratio to see its five-year path.</p>
        </div>
        <p className="flex flex-wrap gap-1.5 text-xs">
          {(["good", "warn", "crit"] as const).map((l) => {
            const { icon: Icon, text } = LEVEL[l];
            return (
              <span key={l} className="inline-flex items-center gap-1 rounded-full border border-line px-2 py-0.5">
                <Icon size={12} className={text} aria-hidden /> {count(l)} {l === "good" ? "strong" : l === "warn" ? "watch" : "concern"}
              </span>
            );
          })}
        </p>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-2 sm:gap-3 lg:grid-cols-3">
        {items.map((x) => {
          const L = x.level ? LEVEL[x.level] : null;
          return (
            <button
              key={x.label}
              onClick={() => setSel(x.label)}
              aria-pressed={sel === x.label}
              className={`rounded-xl border p-3 text-left transition hover:-translate-y-0.5 hover:shadow-md active:scale-[0.98] sm:p-4 ${sel === x.label ? "border-accent bg-accent/5 shadow-md" : "border-line bg-surface"}`}
            >
              <div className="text-xs text-muted">{x.label}</div>
              <div className="num mt-0.5 text-xl font-semibold tracking-tight sm:text-2xl">{fmtRatio(x)}</div>
              <Meter r={x} />
              <div className={`mt-2 flex items-center gap-1 text-xs ${L?.text ?? "text-muted"}`}>
                {L && <L.icon size={12} aria-hidden />} {x.band ?? "N/A"}
              </div>
            </button>
          );
        })}
      </div>

      {r && (
        <div className="mt-4 rounded-xl bg-surface-2 p-3 sm:p-4" aria-live="polite">
          <div className="text-sm font-medium">{r.label}, by fiscal year</div>
          {hist.length ? (
            <div className="mt-3 flex h-36 items-end gap-2 sm:gap-4">
              {hist.map((h, i) => (
                <div key={h.fy} className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1">
                  <span className="num text-[11px] font-medium sm:text-xs">{fmt(h.v)}</span>
                  <span
                    className={`w-full max-w-14 rounded-t-md transition-[height] duration-500 ${h.v < 0 ? "bg-crit/70" : i === hist.length - 1 ? "bg-accent" : "bg-accent/45"}`}
                    style={{ height: `${Math.max(3, (Math.abs(h.v) / top) * 100)}%` }}
                  />
                  <span className="num text-[11px] text-muted">FY{h.fy}</span>
                </div>
              ))}
            </div>
          ) : (
            <p className="mt-2 text-sm text-muted">Not enough history reported for this ratio.</p>
          )}
        </div>
      )}
    </section>
  );
}

function Headwinds({ text }: { text: string | null | undefined }) {
  const groups = group(sentences(text), MACRO_THEMES, "Broader outlook");
  const [sel, setSel] = useState(0);
  const [full, setFull] = useState(false);
  if (!groups.length) return null;
  const g = groups[Math.min(sel, groups.length - 1)];
  const Icon = ICONS[g.theme.key] ?? Compass;

  return (
    <section className="rounded-2xl border border-line bg-surface p-4 sm:p-6">
      <h2 className="flex items-center gap-2 font-semibold"><Globe size={18} className="text-accent" aria-hidden /> Macro and sector headwinds</h2>
      <p className="mt-0.5 text-xs text-muted">From recent news and the filing, grouped by theme. Pick one to read it.</p>

      <div role="tablist" aria-label="Headwind themes" className="-mx-4 mt-4 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none] sm:mx-0 sm:flex-wrap sm:px-0 [&::-webkit-scrollbar]:hidden">
        {groups.map((x, i) => {
          const I = ICONS[x.theme.key] ?? Compass;
          return (
            <button
              key={x.theme.key}
              role="tab"
              aria-selected={i === sel}
              onClick={() => setSel(i)}
              className={`flex shrink-0 items-center gap-2 rounded-full border px-3 py-1.5 text-sm transition active:scale-[0.97] ${i === sel ? "border-accent bg-accent text-white shadow-md shadow-accent/25" : "border-line bg-surface text-ink-2 hover:border-accent/60"}`}
            >
              <I size={14} aria-hidden /> {x.theme.label}
              <span className={`num rounded-full px-1.5 text-[11px] ${i === sel ? "bg-white/20" : "bg-surface-2"}`}>{x.items.length}</span>
            </button>
          );
        })}
      </div>

      <div key={g.theme.key} role="tabpanel" className="word-in mt-4 flex gap-3 sm:gap-4">
        <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-accent/10 text-accent sm:size-12"><Icon size={20} aria-hidden /></span>
        <ul className="min-w-0 flex-1 space-y-3">
          {g.items.map((s, i) => (
            <li key={i} className="border-l-2 border-accent/40 pl-3 text-sm leading-relaxed text-ink-2 sm:text-[15px]"><Figures text={s} /></li>
          ))}
        </ul>
      </div>

      <button onClick={() => setFull(!full)} aria-expanded={full} className="mt-5 flex items-center gap-1 text-xs font-medium text-accent">
        <ChevronDown size={14} className={`transition ${full ? "rotate-180" : ""}`} aria-hidden /> {full ? "Hide" : "Read"} the full analysis
      </button>
      {full && <div className="mt-3 rounded-xl bg-surface-2 p-4 text-sm"><Markdown>{text}</Markdown></div>}
    </section>
  );
}

function Narrative({ text }: { text: string | null | undefined }) {
  const paras = (text ?? "").split(/\n\s*\n/).map((p) => p.replace(/\*\*|__/g, "").trim()).filter(Boolean);
  return (
    <section className="rounded-2xl border border-line bg-surface p-4 sm:p-6">
      <h2 className="flex items-center gap-2 font-semibold"><TrendingUp size={18} className="text-accent" aria-hidden /> Quantitative risk analysis</h2>
      <p className="mt-0.5 text-xs text-muted">The risk analyst&apos;s read of the audited numbers; figures highlighted.</p>
      {paras.length ? (
        <div className="mt-4 space-y-4">
          {paras.map((p, i) => (
            <p key={i} className="text-sm leading-relaxed text-ink-2 sm:text-[15px]"><Figures text={p} /></p>
          ))}
        </div>
      ) : (
        <p className="mt-4 text-sm text-muted">Not available.</p>
      )}
    </section>
  );
}

export default function MacroRisk({ metrics, risk, macro }: { metrics: Metrics; risk?: string | null; macro?: string | null }) {
  return (
    <div className="grid grid-cols-1 gap-4">
      <Scorecard metrics={metrics} />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Narrative text={risk} />
        <Headwinds text={macro} />
      </div>
    </div>
  );
}

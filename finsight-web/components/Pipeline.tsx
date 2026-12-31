"use client";
import { useState } from "react";
import { ChevronDown, Cpu, FlaskConical, Handshake, Layers, Leaf, Lightbulb, Rocket, ShieldCheck, Sparkles, type LucideIcon } from "lucide-react";
import { Cited } from "./Cite";
import Markdown from "./Markdown";
import { spot } from "./Landing";
import { bullets, group, PIPELINE_THEMES } from "@/lib/insights";

const ICONS: Record<string, LucideIcon> = {
  ai: Sparkles, hw: Cpu, sw: Layers, deal: Handshake, risk: ShieldCheck, ops: Leaf, rnd: FlaskConical, other: Lightbulb,
};
// Sequential shades of the accent for the focus-mix bar (one hue, so no theme reads as good or bad).
const SHADE = [1, 0.8, 0.62, 0.48, 0.36, 0.26, 0.18, 0.12];

/** "Expand Azure AI ..." -> the leading verb in bold, so the cards scan as a list of actions. */
function Lead({ text }: { text: string }) {
  const m = text.match(/^(\S+)(\s[\s\S]*)$/);
  return m ? <><strong className="font-semibold text-ink">{m[1]}</strong><Cited text={m[2]} /></> : <Cited text={text} />;
}

export default function Pipeline({ text }: { text: string | null | undefined }) {
  const items = bullets(text);
  const groups = group(items, PIPELINE_THEMES, "Other");
  const [sel, setSel] = useState<string | null>(null);
  const [full, setFull] = useState(false);
  if (!items.length) return <p className="rounded-2xl border border-line bg-surface p-6 text-sm text-muted">No upcoming projects were found for this company.</p>;

  const shade = (k: string) => SHADE[Math.min(groups.findIndex((g) => g.theme.key === k), SHADE.length - 1)];
  // number cards in reading order of the original list
  const cards = items
    .map((t, n) => ({ t, n, g: groups.find((g) => g.items.includes(t))! }))
    .filter((c) => !sel || c.g.theme.key === sel);
  const chip = (on: boolean) =>
    `flex shrink-0 items-center gap-1.5 rounded-full border px-3 py-1.5 text-sm transition active:scale-[0.97] ${on ? "border-accent bg-accent text-white shadow-md shadow-accent/25" : "border-line bg-surface text-ink-2 hover:border-accent/60"}`;

  return (
    <div className="grid grid-cols-1 gap-4">
      <section className="rounded-2xl border border-line bg-surface p-4 sm:p-6">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 font-semibold"><Rocket size={18} className="text-accent" aria-hidden /> Upcoming projects and R&amp;D</h2>
            <p className="mt-0.5 text-xs text-muted">From the 10-K and recent news. Tap a focus area to filter.</p>
          </div>
          <p className="num text-sm text-ink-2">
            <span className="text-2xl font-semibold text-ink">{items.length}</span> initiatives ·{" "}
            <span className="text-2xl font-semibold text-ink">{groups.length}</span> focus areas
          </p>
        </div>

        {/* Focus mix: one segment per theme, width = its share of the initiatives */}
        <div className="mt-4 flex h-3 overflow-hidden rounded-full bg-surface-2" aria-hidden>
          {groups.map((g) => (
            <button
              key={g.theme.key}
              tabIndex={-1}
              onClick={() => setSel(sel === g.theme.key ? null : g.theme.key)}
              title={`${g.theme.label}: ${g.items.length}`}
              className={`h-full border-r-2 border-surface transition-opacity last:border-r-0 ${sel && sel !== g.theme.key ? "opacity-25" : ""}`}
              style={{ width: `${(g.items.length / items.length) * 100}%`, background: `color-mix(in srgb, var(--accent) ${shade(g.theme.key) * 100}%, transparent)` }}
            />
          ))}
        </div>

        <div role="toolbar" aria-label="Filter by focus area" className="-mx-4 mt-4 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none] sm:mx-0 sm:flex-wrap sm:px-0 [&::-webkit-scrollbar]:hidden">
          <button aria-pressed={!sel} onClick={() => setSel(null)} className={chip(!sel)}>
            All <span className="num text-[11px] opacity-80">{items.length}</span>
          </button>
          {groups.map((g) => {
            const I = ICONS[g.theme.key] ?? Lightbulb;
            return (
              <button key={g.theme.key} aria-pressed={sel === g.theme.key} onClick={() => setSel(sel === g.theme.key ? null : g.theme.key)} className={chip(sel === g.theme.key)}>
                <span className="size-2 rounded-full" style={{ background: `color-mix(in srgb, var(--accent) ${shade(g.theme.key) * 100}%, transparent)` }} aria-hidden />
                <I size={14} aria-hidden /> {g.theme.label} <span className="num text-[11px] opacity-80">{g.items.length}</span>
              </button>
            );
          })}
        </div>
      </section>

      <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {cards.map(({ t, n, g }) => {
          const I = ICONS[g.theme.key] ?? Lightbulb;
          return (
            <li
              key={n}
              onMouseMove={spot}
              className="spotlight word-in group flex flex-col rounded-2xl border border-line p-4 transition hover:-translate-y-1 hover:border-accent hover:shadow-xl"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="grid size-10 place-items-center rounded-xl bg-accent/10 text-accent transition group-hover:scale-110 group-hover:bg-accent group-hover:text-white">
                  <I size={18} aria-hidden />
                </span>
                <span className="num text-2xl font-semibold text-line transition group-hover:text-accent/40" aria-hidden>{String(n + 1).padStart(2, "0")}</span>
              </div>
              <p className="mt-3 flex-1 text-sm leading-relaxed text-ink-2"><Lead text={t} /></p>
              <span className="mt-3 self-start rounded-full bg-surface-2 px-2 py-0.5 text-[11px] font-medium text-muted">{g.theme.label}</span>
            </li>
          );
        })}
      </ul>

      <button onClick={() => setFull(!full)} aria-expanded={full} className="flex items-center gap-1 justify-self-start text-xs font-medium text-accent">
        <ChevronDown size={14} className={`transition ${full ? "rotate-180" : ""}`} aria-hidden /> {full ? "Hide" : "Show"} the source text
      </button>
      {full && <div className="rounded-2xl border border-line bg-surface p-4 text-sm"><Markdown>{text}</Markdown></div>}
    </div>
  );
}

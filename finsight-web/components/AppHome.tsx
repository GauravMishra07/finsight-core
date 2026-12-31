"use client";
import { useEffect, useState, useTransition } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { ArrowRight, ChevronRight, Clock, FileSearch, FileText, LineChart, Loader2, Search, ShieldCheck, Users } from "lucide-react";
import { LiveCard, Rail, spot, useSamples } from "./Landing";
import MonthlyCost from "@/components/MonthlyCost";
import VerdictBadge from "@/components/VerdictBadge";
import { PRESETS } from "@/lib/api";
import { listReports } from "@/lib/store";
import { verdictFromMemo, type Report } from "@/lib/finance";
// [ticker, name] from datasets/s-and-p-500-companies (constituents.csv); refresh when the index changes
import SP500 from "@/lib/sp500.json";

// What one run does, shown as a strip under the search (same agents as the progress screen).
const FLOW = [
  { icon: FileSearch, label: "Latest 10-K" },
  { icon: LineChart, label: "Audited financials" },
  { icon: Users, label: "News & peers" },
  { icon: ShieldCheck, label: "Checked memo" },
];

const kbd = "rounded border border-line bg-surface px-1.5 py-0.5 font-mono text-[11px] text-ink-2 shadow-sm";

const ago = (t?: number) => {
  if (!t) return "";
  const m = Math.round((Date.now() - t) / 60000);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : new Date(t).toLocaleDateString();
};

// The signed-in home (app/page.tsx shows the landing page to everyone else). Same look as the landing hero.
export default function AppHome({ email }: { email: string }) {
  const router = useRouter();
  const samples = useSamples();
  const [q, setQ] = useState("");
  const [opening, startOpening] = useTransition(); // true from the click until the report page is on screen
  const [recent, setRecent] = useState<Report[]>([]);
  useEffect(() => {
    setRecent(listReports());
  }, []);

  const go = (t: string) => {
    const ticker = t.trim().toUpperCase();
    if (ticker) startOpening(() => router.push(`/report?t=${encodeURIComponent(ticker)}`));
  };

  // The S&P 500 list opens as the user types (matches by ticker or name prefix), or with the full list on a space;
  // read in onChange, so phone keyboards work too (their keydown often reports no key). Focusing alone keeps it closed.
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const s = q.trim().toLowerCase();
  const matches = s ? SP500.filter(([t, n]) => t.toLowerCase().startsWith(s) || n.toLowerCase().startsWith(s)) : SP500;
  const shown = open && matches.length > 0;

  // fills the box only; the run starts from "Generate memo"
  const pick = (t: string) => {
    setQ(t);
    setOpen(false);
    setActive(-1);
    router.prefetch(`/report?t=${encodeURIComponent(t)}`);
  };

  const onKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Escape") return setOpen(false);
    if (!shown) return;
    if (e.key === "Enter" && active >= 0 && matches[active]) {
      e.preventDefault();
      return pick(matches[active][0]);
    }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const i = Math.max(-1, Math.min(matches.length - 1, active + (e.key === "ArrowDown" ? 1 : -1)));
    setActive(i);
    document.getElementById(`sp500-${i}`)?.scrollIntoView({ block: "nearest" });
  };

  return (
    <main className="overflow-x-clip">
      <section className="relative border-b border-line">
        <div
          className="pointer-events-none absolute inset-0 -z-10"
          style={{
            background: "radial-gradient(60rem 32rem at 50% -10%, color-mix(in srgb, var(--accent) 22%, transparent), transparent), radial-gradient(var(--line) 1px, transparent 1px) 0 0 / 22px 22px",
            maskImage: "linear-gradient(to bottom, black 60%, transparent)",
          }}
          aria-hidden
        />
        <div className="flex justify-end px-4 pt-4 sm:absolute sm:right-2 sm:top-2 sm:z-10">
          <MonthlyCost />
        </div>
        <div className="mx-auto max-w-5xl px-4 pb-10 pt-5 text-center sm:pb-16 sm:pt-16">
          <p className="mx-auto inline-flex max-w-full items-center gap-2 rounded-full border border-line bg-surface/80 px-3 py-1 text-xs font-medium text-ink-2 backdrop-blur">
            <span className="pulse-dot size-1.5 shrink-0 rounded-full bg-good" aria-hidden />
            <span className="truncate">Signed in as {email}</span>
          </p>
          <h1 className="word-in mx-auto mt-5 max-w-3xl text-[2rem] font-semibold leading-[1.1] tracking-tight sm:text-5xl">
            Which US company are we <span className="text-gradient">underwriting</span> today?
          </h1>
          <p className="mx-auto mt-4 max-w-2xl text-ink-2 sm:text-lg">
            Enter a ticker or company name.<span className="hidden sm:inline"> FinSight reads the latest SEC 10-K, pulls audited
            financials, checks the news and peers, and drafts a memo you can question and export.</span>
          </p>

          {/* action + name="t": a submit before the JS has loaded still reaches the report (plain GET /report?t=...). */}
          <form
            action="/report"
            onSubmit={(e) => {
              e.preventDefault();
              go(q);
            }}
            className="relative z-20 mx-auto mt-7 flex max-w-2xl flex-col gap-2 rounded-2xl border border-line bg-surface/85 p-2 text-left shadow-2xl shadow-accent/15 backdrop-blur transition focus-within:border-accent/60 focus-within:shadow-accent/25 sm:mt-9 sm:flex-row"
          >
            <label className="relative block flex-1">
              <span className="sr-only">Ticker or company name</span>
              <Search size={18} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" aria-hidden />
              <input
                name="t"
                required
                value={q}
                onChange={(e) => {
                  const v = e.target.value;
                  setOpen(v.trim() !== "" || v.endsWith(" "));
                  setQ(v.trimStart());
                  setActive(-1);
                }}
                onBlur={() => setOpen(false)}
                onKeyDown={onKey}
                role="combobox"
                aria-expanded={shown}
                aria-controls="sp500"
                aria-autocomplete="list"
                aria-activedescendant={active >= 0 ? `sp500-${active}` : undefined}
                aria-describedby="search-hint"
                autoComplete="off"
                placeholder="e.g. PLTR or Palantir"
                className="h-12 w-full rounded-xl bg-transparent pl-10 pr-3 text-base outline-none"
                autoFocus
              />
            </label>
            {/* aria-disabled, not disabled: a disabled submit button blocks Enter before the JS has loaded; go() and the
                input's required already stop empty searches. */}
            <button
              aria-disabled={!q.trim()}
              className="flex h-12 items-center justify-center gap-2 rounded-xl bg-accent px-5 font-medium text-white shadow-lg shadow-accent/25 transition hover:opacity-95 active:scale-[0.97] aria-disabled:opacity-50"
            >
              {opening ? (
                <>
                  <Loader2 size={16} className="animate-spin" aria-hidden /> Opening…
                </>
              ) : (
                <>
                  Generate memo <ArrowRight size={16} aria-hidden />
                </>
              )}
            </button>
            {shown && (
              <ul
                id="sp500"
                role="listbox"
                aria-label="S&P 500 companies"
                className="absolute inset-x-0 top-full z-20 mt-2 max-h-72 overflow-auto rounded-xl border border-line bg-surface py-1 shadow-2xl"
              >
                {matches.map(([t, name], i) => (
                  <li
                    key={t}
                    id={`sp500-${i}`}
                    role="option"
                    aria-selected={i === active}
                    // mousedown fires before the input's blur closes the list
                    onMouseDown={(e) => {
                      e.preventDefault();
                      pick(t);
                    }}
                    className={`flex cursor-pointer gap-3 px-3 py-2.5 text-sm ${i === active ? "bg-accent/10" : "hover:bg-accent/5"}`}
                  >
                    <span className="w-14 shrink-0 font-semibold">{t}</span>
                    <span className="truncate text-ink-2">{name}</span>
                  </li>
                ))}
              </ul>
            )}
          </form>
          <p id="search-hint" className="mt-3 flex flex-wrap items-center justify-center gap-x-3 gap-y-1 text-xs text-muted">
            <span>
              Type to search, or press <kbd className={kbd}>Space</kbd> to browse the S&amp;P 500
            </span>
            <span className="hidden sm:inline">
              <kbd className={kbd}>↑</kbd> <kbd className={kbd}>↓</kbd> to move, <kbd className={kbd}>Enter</kbd> to pick
            </span>
          </p>

          <ol className="mx-auto mt-8 flex max-w-3xl flex-wrap items-center justify-center gap-x-1 gap-y-2 text-xs sm:text-sm" aria-label="What one run does">
            {FLOW.map(({ icon: Icon, label }, i) => (
              <li key={label} className="flex items-center gap-1">
                <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-surface/80 px-3 py-1.5 text-ink-2 shadow-sm backdrop-blur">
                  <Icon size={14} className="text-accent" aria-hidden /> {label}
                </span>
                {i < FLOW.length - 1 && <ChevronRight size={14} className="hidden text-muted sm:block" aria-hidden />}
              </li>
            ))}
          </ol>
          <p className="mt-3 text-xs text-muted">About a minute per company; longer for a filing nobody has opened yet.</p>
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-4 py-10 sm:py-14">
        <div className="flex items-end justify-between gap-4">
          <div>
            <h2 className="text-xl font-semibold tracking-tight sm:text-2xl">Start with a sample</h2>
            <p className="mt-1 text-sm text-muted">Pre-generated reports that open instantly.</p>
          </div>
        </div>
        <div className="mt-5">
          <Rail label="Sample reports" grid="sm:mx-0 sm:grid sm:grid-cols-3 sm:gap-4 sm:overflow-visible sm:px-0">
            {PRESETS.map(([t, name]) => (
              <LiveCard key={t} ticker={t} name={name} r={samples[t]} />
            ))}
          </Rail>
        </div>

        {recent.length > 0 && (
          <div className="mt-12">
            <h2 className="flex items-center gap-2 text-xl font-semibold tracking-tight sm:text-2xl">
              <Clock size={18} className="text-accent" aria-hidden /> Your recent reports
            </h2>
            <div className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {recent.map((r) => (
                <Link
                  key={r.ticker}
                  href={`/report?t=${r.ticker}`}
                  prefetch
                  onMouseMove={spot}
                  className="spotlight group flex items-center gap-3 rounded-xl border border-line p-4 transition hover:-translate-y-0.5 hover:border-accent hover:shadow-lg active:scale-[0.98]"
                >
                  <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-accent/10 text-accent transition group-hover:bg-accent group-hover:text-white">
                    <FileText size={18} aria-hidden />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block font-semibold">{r.ticker}</span>
                    <span className="block truncate text-xs text-muted">{ago(r.savedAt)}</span>
                  </span>
                  <VerdictBadge verdict={verdictFromMemo(r.final_memo)} small />
                  <ArrowRight size={16} className="shrink-0 text-muted transition group-hover:translate-x-1 group-hover:text-accent" aria-hidden />
                </Link>
              ))}
            </div>
          </div>
        )}
      </section>
    </main>
  );
}

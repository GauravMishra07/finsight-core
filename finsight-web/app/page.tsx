"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { ArrowRight, FileSearch, LineChart, MessagesSquare, Search } from "lucide-react";
import VerdictBadge from "@/components/VerdictBadge";
import { listReports } from "@/lib/store";
import { verdictFromMemo, type Report } from "@/lib/finance";
// [ticker, name] from datasets/s-and-p-500-companies (constituents.csv); refresh when the index changes
import SP500 from "@/lib/sp500.json";

const PRESETS = [
  ["MSFT", "Microsoft"],
  ["AAPL", "Apple"],
  ["NVDA", "Nvidia"],
];

const FEATURES = [
  { icon: FileSearch, title: "Reads the latest 10-K", body: "Pulls the filing from SEC EDGAR and indexes it for retrieval." },
  { icon: LineChart, title: "Audited XBRL numbers", body: "Five-year trends and credit ratios straight from SEC data, not the LLM." },
  { icon: MessagesSquare, title: "Research copilot", body: "Ask follow-ups grounded in the filing, metrics and live news." },
];

export default function Home() {
  const router = useRouter();
  const [q, setQ] = useState("");
  const [recent, setRecent] = useState<Report[]>([]);
  useEffect(() => {
    setRecent(listReports());
  }, []);

  const go = (t: string) => {
    const ticker = t.trim().toUpperCase();
    if (ticker) router.push(`/report?t=${encodeURIComponent(ticker)}`);
  };

  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const s = q.trim().toLowerCase();
  const matches = s ? SP500.filter(([t, n]) => t.toLowerCase().startsWith(s) || n.toLowerCase().startsWith(s)) : SP500;

  // fills the box only; the run starts from "Generate memo"
  const pick = (t: string) => {
    setQ(t);
    setOpen(false);
    setActive(-1);
  };

  const onKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Escape") return setOpen(false);
    if (e.key === "Enter" && open && active >= 0 && matches[active]) {
      e.preventDefault();
      return pick(matches[active][0]);
    }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    setOpen(true);
    const i = Math.max(-1, Math.min(matches.length - 1, active + (e.key === "ArrowDown" ? 1 : -1)));
    setActive(i);
    document.getElementById(`sp500-${i}`)?.scrollIntoView({ block: "nearest" });
  };

  return (
    <main className="mx-auto max-w-5xl px-4 py-12 sm:py-20">
      <p className="text-sm font-medium text-accent">Built for equity research and credit teams</p>
      <h1 className="mt-2 max-w-3xl text-3xl font-semibold tracking-tight sm:text-5xl">
        From annual report to credit memo in about 2 minutes.
      </h1>
      <p className="mt-4 max-w-2xl text-ink-2">
        Enter a ticker or company name. FinSight reads the latest SEC 10-K, extracts audited financials, checks the news,
        and drafts an underwriting memo you can question, edit and export.
      </p>

      {/* action + name="t": a submit before the JS has loaded still reaches the report (plain GET /report?t=...). */}
      <form
        action="/report"
        onSubmit={(e) => {
          e.preventDefault();
          go(q);
        }}
        className="mt-8 flex flex-col gap-2 sm:flex-row"
      >
        <div className="relative flex-1">
          <label className="relative block">
            <span className="sr-only">Ticker or company name</span>
            <Search size={18} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" aria-hidden />
            <input
              name="t"
              required
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setOpen(true);
                setActive(-1);
              }}
              onFocus={() => setOpen(true)}
              onBlur={() => setOpen(false)}
              onKeyDown={onKey}
              role="combobox"
              aria-expanded={open && matches.length > 0}
              aria-controls="sp500"
              aria-autocomplete="list"
              aria-activedescendant={active >= 0 ? `sp500-${active}` : undefined}
              autoComplete="off"
              placeholder="Ticker or company, e.g. PLTR or Palantir"
              className="h-12 w-full rounded-lg border border-line bg-surface pl-10 pr-3 text-base outline-none focus:border-accent focus:ring-2 focus:ring-accent/25"
              autoFocus
            />
          </label>
          {open && matches.length > 0 && (
            <ul
              id="sp500"
              role="listbox"
              aria-label="S&P 500 companies"
              className="absolute inset-x-0 top-full z-20 mt-1 max-h-72 overflow-auto rounded-lg border border-line bg-surface py-1 shadow-lg"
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
                  className={`flex cursor-pointer gap-3 px-3 py-2 text-sm ${i === active ? "bg-accent/10" : "hover:bg-accent/5"}`}
                >
                  <span className="w-14 shrink-0 font-semibold">{t}</span>
                  <span className="truncate text-ink-2">{name}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        {/* aria-disabled, not disabled: a disabled submit button blocks Enter before the JS has loaded; go() and the
            input's required already stop empty searches. */}
        <button
          aria-disabled={!q.trim()}
          className="flex h-12 items-center justify-center gap-2 rounded-lg bg-accent px-5 font-medium text-white aria-disabled:opacity-50"
        >
          Generate memo <ArrowRight size={16} aria-hidden />
        </button>
      </form>

      <div className="mt-4 flex flex-wrap gap-2">
        {PRESETS.map(([t, name]) => (
          // A link, not a button: a click before the JS has loaded still navigates (a button's click would be lost).
          <Link
            key={t}
            href={`/report?t=${t}`}
            className="rounded-full border border-line bg-surface px-3 py-1.5 text-sm hover:border-accent"
          >
            <span className="font-semibold">{t}</span> <span className="text-muted">{name}</span>
          </Link>
        ))}
      </div>
      <p className="mt-2 text-xs text-muted">
        These open instantly as pre-generated reports. Any other US-listed ticker (S&P 500 and other SEC filers) runs the live pipeline (about 2 minutes).
      </p>

      {recent.length > 0 && (
        <section className="mt-12">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-muted">Recent reports</h2>
          <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {recent.map((r) => (
              <Link
                key={r.ticker}
                href={`/report?t=${r.ticker}`}
                className="flex items-center justify-between rounded-lg border border-line bg-surface p-4 hover:border-accent"
              >
                <div>
                  <div className="font-semibold">{r.ticker}</div>
                  <div className="text-xs text-muted">{r.savedAt ? new Date(r.savedAt).toLocaleString() : ""}</div>
                </div>
                <VerdictBadge verdict={verdictFromMemo(r.final_memo)} small />
              </Link>
            ))}
          </div>
        </section>
      )}

      <section className="mt-14 grid gap-4 sm:grid-cols-3">
        {FEATURES.map(({ icon: Icon, title, body }) => (
          <div key={title} className="rounded-lg border border-line bg-surface p-5">
            <Icon size={20} className="text-accent" aria-hidden />
            <h3 className="mt-3 font-semibold">{title}</h3>
            <p className="mt-1 text-sm text-ink-2">{body}</p>
          </div>
        ))}
      </section>
    </main>
  );
}

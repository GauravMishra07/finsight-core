"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowRight, Bot, Calculator, FileSearch, FileText, LineChart, Lock, Newspaper, ShieldCheck, Sparkles, Users, Zap,
} from "lucide-react";
import { PRESETS } from "./AppHome";
import VerdictBadge from "./VerdictBadge";
import { getSample } from "@/lib/api";
import { latest, pct, usd, verdictFromMemo, yoy, type Report } from "@/lib/finance";

const FEATURES = [
  { icon: FileSearch, title: "Reads the latest 10-K", body: "Fetches the newest annual report from SEC EDGAR and indexes it, so every answer can point back to the filing." },
  { icon: LineChart, title: "Audited numbers, not guesses", body: "Revenue, earnings, assets, debt and equity come from SEC XBRL data with five years of history, never from the model." },
  { icon: Calculator, title: "Credit ratios and trends", body: "Margins, leverage, return on equity and growth are computed in code and charted year by year." },
  { icon: Users, title: "Peer comparison", body: "Finds the main competitors, rates how much each one threatens the business and lines up their numbers side by side." },
  { icon: Newspaper, title: "News and macro context", body: "Reads recent news next to the filing to cover the economy, the industry and upcoming projects." },
  { icon: FileText, title: "A memo with a verdict", body: "Drafts an underwriting memo with a clear Approve, Review or Decline call. Copy it, or export it to Markdown or PDF." },
  { icon: ShieldCheck, title: "Every figure checked", body: "A separate checker traces each number in the memo back to the data and sends the draft back if something doesn't match." },
  { icon: Bot, title: "Research copilot", body: "Ask follow-up questions. It searches the filing, does the arithmetic and compares peers, staying on the company." },
];

const STEPS = [
  { title: "Pick a company", body: "Type a ticker or a name. Autocomplete covers the S&P 500, and any US company filing with the SEC works." },
  { title: "Agents do the research", body: "Specialised agents read the filing, pull the financials, review news and peers, then write and check the memo." },
  { title: "Review, ask, export", body: "Explore the dashboard, question the copilot, and export the memo, usually in about a minute." },
];

const STACK = ["SEC EDGAR + XBRL", "LangGraph agents", "Pinecone retrieval", "Groq-hosted open models", "Postgres (Neon)", "Redis (Upstash)", "Argon2id passwords", "Rotating refresh tokens"];

const primary = "inline-flex h-11 items-center justify-center gap-2 rounded-lg bg-accent px-5 font-medium text-white hover:opacity-90";
const secondary = "inline-flex h-11 items-center justify-center gap-2 rounded-lg border border-line bg-surface px-5 font-medium hover:border-accent";

/** A screenshot in a browser-window frame. Real captures of the app (public/landing/). */
function Shot({ src, alt, eager }: { src: string; alt: string; eager?: boolean }) {
  return (
    <figure className="overflow-hidden rounded-xl border border-line bg-surface shadow-xl shadow-black/5">
      <div className="flex items-center gap-1.5 border-b border-line bg-surface-2 px-3 py-2" aria-hidden>
        <span className="size-2.5 rounded-full bg-line" />
        <span className="size-2.5 rounded-full bg-line" />
        <span className="size-2.5 rounded-full bg-line" />
        <span className="ml-3 truncate rounded bg-surface px-2 py-0.5 text-[11px] text-muted">finsight-core.vercel.app</span>
      </div>
      {/* eslint-disable-next-line @next/next/no-img-element -- static export: no next/image optimisation */}
      <img src={src} alt={alt} width={1280} height={800} loading={eager ? "eager" : "lazy"} className="block h-auto w-full" />
    </figure>
  );
}

function DemoCard({ ticker, name }: { ticker: string; name: string }) {
  const [r, setR] = useState<Report | null>(null);
  useEffect(() => {
    getSample(ticker).then(setR);
  }, [ticker]);
  const m = r?.financial_metrics ?? {};
  const rev = latest(m["Revenue"]);
  const ni = latest(m["Net Income"]);
  const rows: [string, string][] = [
    ["Revenue", usd(rev)],
    ["Revenue growth", pct(yoy(m["Revenue"]?.history))],
    ["Net margin", pct(rev && ni !== null ? ni / rev : null)],
  ];
  return (
    <Link href={`/report?t=${ticker}`} className="group flex flex-col rounded-xl border border-line bg-surface p-5 transition hover:-translate-y-0.5 hover:border-accent hover:shadow-lg">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-lg font-semibold">{ticker}</div>
          <div className="text-sm text-muted">{name}</div>
        </div>
        {r ? <VerdictBadge verdict={verdictFromMemo(r.final_memo)} small /> : <span className="h-6 w-20 animate-pulse rounded-full bg-surface-2" />}
      </div>
      <dl className="mt-4 space-y-2 text-sm">
        {rows.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-4 border-t border-line pt-2">
            <dt className="text-ink-2">{k}</dt>
            <dd className="num font-medium">{r ? v : "…"}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-3 line-clamp-2 text-xs text-muted">{r?.company_overview ?? " "}</p>
      <span className="mt-4 inline-flex items-center gap-1 text-sm font-medium text-accent">
        Open the full report <ArrowRight size={14} className="transition group-hover:translate-x-0.5" aria-hidden />
      </span>
    </Link>
  );
}

export default function Landing() {
  return (
    <main>
      {/* Hero */}
      <section className="relative overflow-hidden border-b border-line">
        <div
          className="pointer-events-none absolute inset-0 -z-10 opacity-60"
          style={{ background: "radial-gradient(60rem 30rem at 50% -10%, color-mix(in srgb, var(--accent) 18%, transparent), transparent)" }}
          aria-hidden
        />
        <div className="mx-auto max-w-6xl px-4 pb-16 pt-14 text-center sm:pt-20">
          <p className="mx-auto inline-flex items-center gap-1.5 rounded-full border border-line bg-surface px-3 py-1 text-xs font-medium text-ink-2">
            <Sparkles size={13} className="text-accent" aria-hidden /> AI credit underwriting for equity research and credit teams
          </p>
          <h1 className="mx-auto mt-5 max-w-4xl text-4xl font-semibold tracking-tight sm:text-6xl">
            From a company&apos;s 10-K to a credit memo in about a minute.
          </h1>
          <p className="mx-auto mt-5 max-w-2xl text-lg text-ink-2">
            FinSight reads the latest SEC annual report, pulls audited financials, checks the news and the competition, and drafts an
            underwriting memo you can question and export. Every figure is checked against the data.
          </p>
          <div className="mt-8 flex flex-col justify-center gap-3 sm:flex-row">
            <Link href="/login?mode=signup" className={primary}>
              Get started free <ArrowRight size={16} aria-hidden />
            </Link>
            <Link href="/report?t=MSFT" className={secondary}>
              See a demo report
            </Link>
          </div>
          <p className="mt-3 text-sm text-muted">
            Free · Sign in with Google or email · Already have an account?{" "}
            <Link href="/login" className="font-medium text-accent hover:underline">
              Log in
            </Link>
          </p>
          <div className="mx-auto mt-12 max-w-5xl">
            <Shot src="/landing/dashboard.webp" alt="FinSight dashboard for Microsoft: KPI tiles, five-year revenue and earnings charts, and credit ratios" eager />
          </div>
        </div>
      </section>

      {/* Proof points */}
      <section className="border-b border-line bg-surface">
        <dl className="mx-auto grid max-w-6xl grid-cols-2 gap-6 px-4 py-10 text-center md:grid-cols-4">
          {[
            ["~36 s", "median time per memo in our benchmark"],
            ["5 years", "of audited SEC financials per company"],
            ["6 agents", "research, write and check each report"],
            ["< $0.01", "model cost per memo"],
          ].map(([v, k]) => (
            <div key={k}>
              <dt className="sr-only">{k}</dt>
              <dd className="num text-3xl font-semibold tracking-tight">{v}</dd>
              <dd className="mt-1 text-sm text-muted">{k}</dd>
            </div>
          ))}
        </dl>
      </section>

      {/* How it works */}
      <section className="mx-auto max-w-6xl px-4 py-20">
        <h2 className="text-center text-3xl font-semibold tracking-tight">How it works</h2>
        <ol className="mt-10 grid gap-4 md:grid-cols-3">
          {STEPS.map((s, i) => (
            <li key={s.title} className="rounded-xl border border-line bg-surface p-6">
              <span className="grid size-8 place-items-center rounded-full bg-accent text-sm font-semibold text-white" aria-hidden>
                {i + 1}
              </span>
              <h3 className="mt-4 font-semibold">{s.title}</h3>
              <p className="mt-1 text-sm text-ink-2">{s.body}</p>
            </li>
          ))}
        </ol>
      </section>

      {/* Features */}
      <section className="border-y border-line bg-surface-2/50">
        <div className="mx-auto max-w-6xl px-4 py-20">
          <h2 className="text-center text-3xl font-semibold tracking-tight">Everything a first-pass credit review needs</h2>
          <p className="mx-auto mt-3 max-w-2xl text-center text-ink-2">Built so an analyst can trust the draft, not just read it.</p>
          <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {FEATURES.map(({ icon: Icon, title, body }) => (
              <div key={title} className="rounded-xl border border-line bg-surface p-5 transition hover:-translate-y-0.5 hover:shadow-lg">
                <span className="grid size-10 place-items-center rounded-lg bg-accent/10 text-accent">
                  <Icon size={20} aria-hidden />
                </span>
                <h3 className="mt-4 font-semibold">{title}</h3>
                <p className="mt-1 text-sm text-ink-2">{body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Showcase */}
      <section className="mx-auto max-w-6xl space-y-20 px-4 py-20">
        <div className="grid items-center gap-10 lg:grid-cols-[2fr_3fr]">
          <div>
            <p className="text-sm font-medium text-accent">The memo</p>
            <h2 className="mt-2 text-3xl font-semibold tracking-tight">A draft you can defend</h2>
            <p className="mt-3 text-ink-2">
              Fixed sections from business overview to final recommendation. The line above the memo shows how many of its figures
              were traced to SEC data, and highlights any that weren&apos;t.
            </p>
          </div>
          <Shot src="/landing/memo.webp" alt="A FinSight credit memo with its verdict and the share of figures traced to SEC data" />
        </div>
        <div className="grid items-center gap-10 lg:grid-cols-[3fr_2fr]">
          <div className="lg:order-2">
            <p className="text-sm font-medium text-accent">The competition</p>
            <h2 className="mt-2 text-3xl font-semibold tracking-tight">Peers, side by side</h2>
            <p className="mt-3 text-ink-2">
              Competitors are rated by threat and compared on the same audited metrics, so you see where the company stands.
            </p>
          </div>
          <Shot src="/landing/competitors.webp" alt="FinSight competitor comparison with threat ratings and peer financials" />
        </div>
      </section>

      {/* Demo reports */}
      <section id="demo" className="border-y border-line bg-surface-2/50">
        <div className="mx-auto max-w-6xl px-4 py-20">
          <h2 className="text-center text-3xl font-semibold tracking-tight">Try it now: open a demo report</h2>
          <p className="mx-auto mt-3 max-w-2xl text-center text-ink-2">
            Full reports, pre-generated from each company&apos;s latest 10-K. No account needed to look around.
          </p>
          <div className="mt-10 grid gap-4 md:grid-cols-3">
            {PRESETS.map(([t, name]) => (
              <DemoCard key={t} ticker={t} name={name} />
            ))}
          </div>
        </div>
      </section>

      {/* Under the hood */}
      <section className="mx-auto max-w-6xl px-4 py-20 text-center">
        <h2 className="text-3xl font-semibold tracking-tight">Built like production software</h2>
        <p className="mx-auto mt-3 max-w-2xl text-ink-2">
          A multi-agent pipeline on real SEC data, with secure accounts and a database designed for 500,000 users.
        </p>
        <ul className="mx-auto mt-8 flex max-w-4xl flex-wrap justify-center gap-2">
          {STACK.map((s) => (
            <li key={s} className="rounded-full border border-line bg-surface px-3 py-1.5 text-sm text-ink-2">
              {s}
            </li>
          ))}
        </ul>
        <div className="mx-auto mt-10 grid max-w-4xl gap-4 text-left sm:grid-cols-3">
          {[
            { icon: Lock, title: "Secure sign-in", body: "Google or email. Passwords hashed with Argon2id; sessions rotate and can be revoked everywhere." },
            { icon: ShieldCheck, title: "Grounded answers", body: "Numbers come from SEC data, and a checker verifies the memo before you see it." },
            { icon: Zap, title: "Fast", body: "Agents run in parallel; filings and financials are cached so repeat reports open quickly." },
          ].map(({ icon: Icon, title, body }) => (
            <div key={title} className="rounded-xl border border-line bg-surface p-5">
              <Icon size={20} className="text-accent" aria-hidden />
              <h3 className="mt-3 font-semibold">{title}</h3>
              <p className="mt-1 text-sm text-ink-2">{body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Final call to action */}
      <section className="px-4 pb-20">
        <div className="mx-auto max-w-5xl rounded-2xl bg-accent px-6 py-14 text-center text-white">
          <h2 className="text-3xl font-semibold tracking-tight">Run your first credit memo</h2>
          <p className="mx-auto mt-3 max-w-xl text-white/85">Create a free account and analyse any US-listed company from its latest 10-K.</p>
          <div className="mt-8 flex flex-col justify-center gap-3 sm:flex-row">
            <Link href="/login?mode=signup" className="inline-flex h-11 items-center justify-center gap-2 rounded-lg bg-white px-5 font-medium text-black hover:opacity-90">
              Create a free account <ArrowRight size={16} aria-hidden />
            </Link>
            <Link href="/login" className="inline-flex h-11 items-center justify-center rounded-lg border border-white/40 px-5 font-medium hover:bg-white/10">
              Log in
            </Link>
          </div>
        </div>
      </section>

      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-6xl flex-col gap-2 px-4 py-8 text-xs text-muted sm:flex-row sm:justify-between">
          <p>© {new Date().getFullYear()} FinSight. Research drafts for professionals, not investment advice.</p>
          <p>Data: SEC EDGAR and XBRL, Yahoo Finance (market cap), public news.</p>
        </div>
      </footer>
    </main>
  );
}

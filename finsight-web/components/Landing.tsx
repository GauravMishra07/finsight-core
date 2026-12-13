"use client";
import { useEffect, useRef, useState, type MouseEvent } from "react";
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

const SHOTS = [
  { icon: LineChart, label: "Dashboard", title: "Five years at a glance", body: "KPI tiles, revenue and earnings trends, and the credit ratios that matter, all from audited SEC data.", src: "/landing/dashboard.webp", alt: "FinSight dashboard for Microsoft: KPI tiles, five-year revenue and earnings charts, and credit ratios" },
  { icon: FileText, label: "Credit memo", title: "A draft you can defend", body: "Fixed sections from business overview to final recommendation, with the share of figures traced to SEC data shown on top.", src: "/landing/memo.webp", alt: "A FinSight credit memo with its verdict and the share of figures traced to SEC data" },
  { icon: Users, label: "Competitors", title: "Peers, side by side", body: "Competitors rated by threat and compared on the same audited metrics, so you see where the company stands.", src: "/landing/competitors.webp", alt: "FinSight competitor comparison with threat ratings and peer financials" },
];

const WORDS = ["Microsoft", "Apple", "NVIDIA", "any US company"];
const STACK = ["SEC EDGAR + XBRL", "LangGraph agents", "Pinecone retrieval", "Groq-hosted open models", "Postgres (Neon)", "Redis (Upstash)", "Argon2id passwords", "Rotating refresh tokens"];

const primary = "inline-flex h-11 items-center justify-center gap-2 rounded-lg bg-accent px-5 font-medium text-white shadow-lg shadow-accent/25 transition hover:-translate-y-0.5 hover:opacity-95";
const secondary = "inline-flex h-11 items-center justify-center gap-2 rounded-lg border border-line bg-surface px-5 font-medium transition hover:-translate-y-0.5 hover:border-accent";
const calm = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

/** A screenshot in a browser-window frame. Real captures of the app (public/landing/). */
function Shot({ src, alt, eager }: { src: string; alt: string; eager?: boolean }) {
  return (
    <figure className="overflow-hidden rounded-xl border border-line bg-surface shadow-2xl shadow-black/10">
      <div className="flex items-center gap-1.5 border-b border-line bg-surface-2 px-3 py-2" aria-hidden>
        <span className="size-2.5 rounded-full bg-[#ff5f57]" />
        <span className="size-2.5 rounded-full bg-[#febc2e]" />
        <span className="size-2.5 rounded-full bg-[#28c840]" />
        <span className="ml-3 truncate rounded bg-surface px-2 py-0.5 text-[11px] text-muted">finsight-core.vercel.app</span>
      </div>
      {/* eslint-disable-next-line @next/next/no-img-element -- static export: no next/image optimisation */}
      <img src={src} alt={alt} width={1280} height={800} loading={eager ? "eager" : "lazy"} className="block h-auto w-full" />
    </figure>
  );
}

/** The company name in the headline, cycling every 2.2 s (static under reduced motion). */
function Rotator() {
  const [i, setI] = useState(0);
  useEffect(() => {
    if (calm()) return;
    const t = setInterval(() => setI((n) => (n + 1) % WORDS.length), 2200);
    return () => clearInterval(t);
  }, []);
  return (
    <>
      <span className="sr-only">any US-listed company</span>
      <span key={i} aria-hidden className="word-in text-gradient block whitespace-nowrap pb-1 sm:inline">
        {WORDS[i]}
      </span>
    </>
  );
}

/** Counts up to `to` the first time it scrolls into view; server HTML shows the final number. */
function CountUp({ to, suffix }: { to: number; suffix: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [n, setN] = useState(to);
  useEffect(() => {
    const el = ref.current;
    if (!el || calm()) return;
    const io = new IntersectionObserver(([e]) => {
      if (!e.isIntersecting) return;
      io.disconnect();
      const t0 = performance.now();
      const tick = (t: number) => {
        const p = Math.min(1, (t - t0) / 1200);
        setN(Math.round(to * (1 - (1 - p) ** 3)));
        if (p < 1) requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    }, { threshold: 0.6 });
    io.observe(el);
    return () => io.disconnect();
  }, [to]);
  return <span ref={ref}>{n}{suffix}</span>;
}

/** Cards light up under the pointer. */
const spot = (e: MouseEvent<HTMLElement>) => {
  const r = e.currentTarget.getBoundingClientRect();
  e.currentTarget.style.setProperty("--mx", `${e.clientX - r.left}px`);
  e.currentTarget.style.setProperty("--my", `${e.clientY - r.top}px`);
};

/** Hero: the dashboard tilts flat as you scroll, the memo and peer screens fan out behind it, chips float on top. */
function HeroStage() {
  const [msft, setMsft] = useState<Report | null>(null);
  useEffect(() => {
    getSample("MSFT").then(setMsft);
  }, []);
  const g = msft?.verification?.grounding;
  return (
    <div className="hero-stage relative mx-auto mt-14 max-w-5xl">
      <div className="pointer-events-none absolute -inset-x-10 -top-10 bottom-0 -z-10 rounded-full bg-accent/25 blur-3xl" aria-hidden />
      <div className="fan-l absolute left-0 top-10 hidden w-[62%] opacity-80 md:block" style={{ transform: "translateX(-8%) rotate(-7deg)" }} aria-hidden>
        <Shot src="/landing/memo.webp" alt="" />
      </div>
      <div className="fan-r absolute right-0 top-10 hidden w-[62%] opacity-80 md:block" style={{ transform: "translateX(8%) rotate(7deg)" }} aria-hidden>
        <Shot src="/landing/competitors.webp" alt="" />
      </div>
      <div className="hero-tilt relative mx-auto w-full md:w-[88%]" style={{ transformOrigin: "50% 0" }}>
        <Shot src="/landing/dashboard.webp" alt="FinSight dashboard for Microsoft: KPI tiles, five-year revenue and earnings charts, and credit ratios" eager />
      </div>

      <div className="float-a absolute -left-2 top-1/4 hidden rounded-xl border border-line bg-surface/90 p-3 text-left shadow-xl backdrop-blur sm:block">
        <p className="text-[11px] font-medium uppercase tracking-wide text-muted">Microsoft · verdict</p>
        <div className="mt-1.5">{msft ? <VerdictBadge verdict={verdictFromMemo(msft.final_memo)} /> : <span className="block h-7 w-24 animate-pulse rounded-full bg-surface-2" />}</div>
      </div>
      {g != null && (
        <div className="float-b absolute -right-2 top-1/2 hidden items-center gap-2.5 rounded-xl border border-line bg-surface/90 p-3 text-left shadow-xl backdrop-blur sm:flex">
          <span className="grid size-9 place-items-center rounded-lg bg-good/15 text-good-ink">
            <ShieldCheck size={18} aria-hidden />
          </span>
          <span>
            <span className="num block text-lg font-semibold leading-tight">{Math.round(g * 100)}%</span>
            <span className="text-xs text-muted">of figures traced to SEC data</span>
          </span>
        </div>
      )}
      <div className="float-b absolute -bottom-5 left-[12%] hidden items-center gap-2 rounded-full border border-line bg-surface/90 px-4 py-2 text-sm shadow-xl backdrop-blur sm:flex">
        <span className="pulse-dot size-2 rounded-full bg-good" aria-hidden />
        6 agents · memo written and checked
      </div>
    </div>
  );
}

/** Product tour: pick a view on the left; it auto-advances every 6 s until you click. */
function Tour() {
  const [i, setI] = useState(0);
  const [auto, setAuto] = useState(true);
  useEffect(() => {
    if (!auto || calm()) return;
    const t = setTimeout(() => setI((n) => (n + 1) % SHOTS.length), 6000);
    return () => clearTimeout(t);
  }, [i, auto]);
  return (
    <div className="grid items-center gap-8 lg:grid-cols-[2fr_3fr]">
      <div role="tablist" aria-label="Product tour" className="space-y-3">
        {SHOTS.map(({ icon: Icon, label, title, body }, n) => (
          <button
            key={label}
            role="tab"
            aria-selected={i === n}
            onClick={() => {
              setI(n);
              setAuto(false);
            }}
            className={`relative block w-full overflow-hidden rounded-xl border p-4 text-left transition ${i === n ? "border-accent bg-surface shadow-lg" : "border-line bg-surface/60 hover:border-accent/50"}`}
          >
            <span className="flex items-center gap-2 text-sm font-medium text-accent">
              <Icon size={16} aria-hidden /> {label}
            </span>
            <span className="mt-1 block font-semibold">{title}</span>
            {i === n && <span className="mt-1 block text-sm text-ink-2">{body}</span>}
            {i === n && auto && <span key={i} className="tour-bar absolute bottom-0 left-0 h-0.5 bg-accent" aria-hidden />}
          </button>
        ))}
      </div>
      <div className="grid">
        {SHOTS.map((s, n) => (
          <div key={s.label} role="tabpanel" aria-hidden={i !== n} className={`[grid-area:1/1] transition duration-500 ${i === n ? "opacity-100" : "pointer-events-none translate-y-3 opacity-0"}`}>
            <Shot src={s.src} alt={s.alt} />
          </div>
        ))}
      </div>
    </div>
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
    <Link href={`/report?t=${ticker}`} onMouseMove={spot} className="spotlight group flex flex-col rounded-xl border border-line p-5 transition hover:-translate-y-1 hover:border-accent hover:shadow-xl">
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
      <p className="mt-3 line-clamp-2 text-xs text-muted">{r?.company_overview ?? " "}</p>
      <span className="mt-4 inline-flex items-center gap-1 text-sm font-medium text-accent">
        Open the full report <ArrowRight size={14} className="transition group-hover:translate-x-1" aria-hidden />
      </span>
    </Link>
  );
}

export default function Landing() {
  return (
    <main className="overflow-x-clip">
      {/* Hero */}
      <section className="relative border-b border-line">
        <div
          className="pointer-events-none absolute inset-0 -z-10"
          style={{
            background: "radial-gradient(60rem 32rem at 50% -10%, color-mix(in srgb, var(--accent) 22%, transparent), transparent), radial-gradient(var(--line) 1px, transparent 1px) 0 0 / 22px 22px",
            maskImage: "linear-gradient(to bottom, black 60%, transparent)",
          }}
          aria-hidden
        />
        <div className="mx-auto max-w-6xl px-4 pb-24 pt-14 text-center sm:pt-20">
          <p className="mx-auto inline-flex items-center gap-1.5 rounded-full border border-line bg-surface/80 px-3 py-1 text-xs font-medium text-ink-2 backdrop-blur">
            <Sparkles size={13} className="text-accent" aria-hidden /> AI credit underwriting for research and credit teams
          </p>
          <h1 className="mx-auto mt-5 max-w-4xl text-4xl font-semibold tracking-tight sm:text-6xl sm:leading-[1.08]">
            Underwrite <Rotator />
            <br className="hidden sm:block" /> before your coffee gets cold.
          </h1>
          <p className="mx-auto mt-6 max-w-2xl text-lg text-ink-2">
            Hundreds of pages of SEC 10-K in, one defensible credit call out. FinSight pulls five years of audited financials, weighs the
            news and the competition, and drafts a memo with a clear verdict, every figure traced back to its source.
          </p>
          <div className="mt-8 flex flex-col justify-center gap-3 sm:flex-row">
            <Link href="/login?mode=signup" className={primary}>
              Get started free <ArrowRight size={16} aria-hidden />
            </Link>
            <Link href="/report?t=MSFT" className={secondary}>
              See a live demo report
            </Link>
          </div>
          <p className="mt-3 text-sm text-muted">
            Free · Sign in with Google or email · Already have an account?{" "}
            <Link href="/login" className="font-medium text-accent hover:underline">
              Log in
            </Link>
          </p>
          <HeroStage />
        </div>
      </section>

      {/* Proof points */}
      <section className="border-b border-line bg-surface">
        <dl className="reveal mx-auto grid max-w-6xl grid-cols-2 gap-6 px-4 py-12 text-center md:grid-cols-4">
          {[
            [<>~<CountUp to={36} suffix=" s" /></>, "median time per memo in our benchmark"],
            [<CountUp key="y" to={5} suffix=" years" />, "of audited SEC financials per company"],
            [<CountUp key="a" to={6} suffix=" agents" />, "research, write and check each report"],
            ["< $0.01", "model cost per memo"],
          ].map(([v, k]) => (
            <div key={k as string}>
              <dt className="sr-only">{k}</dt>
              <dd className="num text-gradient text-4xl font-semibold tracking-tight">{v}</dd>
              <dd className="mt-1 text-sm text-muted">{k}</dd>
            </div>
          ))}
        </dl>
      </section>

      {/* How it works */}
      <section className="mx-auto max-w-6xl px-4 py-24">
        <p className="reveal text-center text-sm font-medium text-accent">How it works</p>
        <h2 className="reveal mt-2 text-center text-3xl font-semibold tracking-tight sm:text-4xl">From ticker to verdict in three steps</h2>
        <ol className="relative mt-12 grid gap-4 md:grid-cols-3">
          <span className="absolute left-[16%] right-[16%] top-10 hidden h-px bg-gradient-to-r from-transparent via-accent/50 to-transparent md:block" aria-hidden />
          {STEPS.map((s, i) => (
            <li key={s.title} onMouseMove={spot} className="spotlight reveal relative rounded-xl border border-line p-6 transition hover:-translate-y-1 hover:shadow-xl">
              <span className="grid size-9 place-items-center rounded-full bg-accent text-sm font-semibold text-white shadow-lg shadow-accent/30" aria-hidden>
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
        <div className="mx-auto max-w-6xl px-4 py-24">
          <p className="reveal text-center text-sm font-medium text-accent">Features</p>
          <h2 className="reveal mt-2 text-center text-3xl font-semibold tracking-tight sm:text-4xl">Everything a first-pass credit review needs</h2>
          <p className="reveal mx-auto mt-3 max-w-2xl text-center text-ink-2">Built so an analyst can trust the draft, not just read it.</p>
          <div className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {FEATURES.map(({ icon: Icon, title, body }) => (
              <div key={title} onMouseMove={spot} className="spotlight reveal group rounded-xl border border-line p-5 transition hover:-translate-y-1 hover:border-accent/50 hover:shadow-xl">
                <span className="grid size-10 place-items-center rounded-lg bg-accent/10 text-accent transition group-hover:scale-110 group-hover:bg-accent group-hover:text-white">
                  <Icon size={20} aria-hidden />
                </span>
                <h3 className="mt-4 font-semibold">{title}</h3>
                <p className="mt-1 text-sm text-ink-2">{body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Product tour */}
      <section className="mx-auto max-w-6xl px-4 py-24">
        <p className="reveal text-center text-sm font-medium text-accent">Take the tour</p>
        <h2 className="reveal mt-2 text-center text-3xl font-semibold tracking-tight sm:text-4xl">One report, every angle</h2>
        <div className="reveal mt-12">
          <Tour />
        </div>
      </section>

      {/* Demo reports */}
      <section id="demo" className="border-y border-line bg-surface-2/50">
        <div className="mx-auto max-w-6xl px-4 py-24">
          <p className="reveal text-center text-sm font-medium text-accent">No sign-up needed</p>
          <h2 className="reveal mt-2 text-center text-3xl font-semibold tracking-tight sm:text-4xl">Open a demo report</h2>
          <p className="reveal mx-auto mt-3 max-w-2xl text-center text-ink-2">
            Full reports, pre-generated from each company&apos;s latest 10-K. Click one and look around.
          </p>
          <div className="reveal mt-12 grid gap-4 md:grid-cols-3">
            {PRESETS.map(([t, name]) => (
              <DemoCard key={t} ticker={t} name={name} />
            ))}
          </div>
        </div>
      </section>

      {/* Under the hood */}
      <section className="mx-auto max-w-6xl px-4 py-24 text-center">
        <p className="reveal text-sm font-medium text-accent">Under the hood</p>
        <h2 className="reveal mt-2 text-3xl font-semibold tracking-tight sm:text-4xl">Built like production software</h2>
        <p className="reveal mx-auto mt-3 max-w-2xl text-ink-2">
          A multi-agent pipeline on real SEC data, with secure accounts and a database built to scale to hundreds of thousands of
          users.
        </p>
        <ul className="reveal mx-auto mt-8 flex max-w-4xl flex-wrap justify-center gap-2">
          {STACK.map((s) => (
            <li key={s} className="rounded-full border border-line bg-surface px-3 py-1.5 text-sm text-ink-2 transition hover:border-accent hover:text-ink">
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
            <div key={title} onMouseMove={spot} className="spotlight reveal rounded-xl border border-line p-5 transition hover:-translate-y-1 hover:shadow-xl">
              <Icon size={20} className="text-accent" aria-hidden />
              <h3 className="mt-3 font-semibold">{title}</h3>
              <p className="mt-1 text-sm text-ink-2">{body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Final call to action */}
      <section className="px-4 pb-24">
        <div
          className="reveal relative mx-auto max-w-5xl overflow-hidden rounded-3xl px-6 py-16 text-center text-white shadow-2xl shadow-accent/25"
          style={{ background: "radial-gradient(40rem 20rem at 85% 0%, #8b5cf6, transparent), linear-gradient(135deg, var(--accent), #1e40af)" }}
        >
          <div className="pointer-events-none absolute inset-0 opacity-20" style={{ background: "radial-gradient(#fff 1px, transparent 1px) 0 0 / 20px 20px" }} aria-hidden />
          <h2 className="relative text-3xl font-semibold tracking-tight sm:text-4xl">Your next credit memo is a minute away</h2>
          <p className="relative mx-auto mt-3 max-w-xl text-white/85">Create a free account and analyse any US-listed company from its latest 10-K.</p>
          <div className="relative mt-8 flex flex-col justify-center gap-3 sm:flex-row">
            <Link href="/login?mode=signup" className="inline-flex h-11 items-center justify-center gap-2 rounded-lg bg-white px-5 font-medium text-black transition hover:-translate-y-0.5">
              Create a free account <ArrowRight size={16} aria-hidden />
            </Link>
            <Link href="/login" className="inline-flex h-11 items-center justify-center rounded-lg border border-white/40 px-5 font-medium transition hover:bg-white/10">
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

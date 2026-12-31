"use client";
import { Children, useEffect, useRef, useState, type MouseEvent, type ReactNode, type TouchEvent } from "react";
import Link from "next/link";
import {
  ArrowRight, Bot, Calculator, FileSearch, FileText, LineChart, Lock, Newspaper, ShieldCheck, Sparkles, Users, Zap,
} from "lucide-react";
import VerdictBadge from "./VerdictBadge";
import AgentCrew from "./AgentCrew";
import { getSample, PRESETS } from "@/lib/api";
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

const SECURITY = [
  { icon: Lock, title: "Secure sign-in", body: "Google or email. Passwords hashed with Argon2id; sessions rotate and can be revoked everywhere." },
  { icon: ShieldCheck, title: "Grounded answers", body: "Numbers come from SEC data, and a checker verifies the memo before you see it." },
  { icon: Zap, title: "Fast", body: "Agents run in parallel; filings and financials are cached so repeat reports open quickly." },
];

const WORDS = ["any US company", "Microsoft", "Apple", "NVIDIA"]; // the general claim first, then examples
const STACK = ["SEC EDGAR + XBRL", "LangGraph agents", "Pinecone retrieval", "Groq-hosted open models", "Postgres (Neon)", "Redis (Upstash)", "Argon2id passwords", "Rotating refresh tokens"];

const primary = "inline-flex h-11 items-center justify-center gap-2 rounded-xl bg-accent px-5 font-medium text-white shadow-lg shadow-accent/25 transition hover:-translate-y-0.5 hover:opacity-95 active:scale-[0.97]";
const secondary = "inline-flex h-11 items-center justify-center gap-2 rounded-xl border border-line bg-surface px-5 font-medium transition hover:-translate-y-0.5 hover:border-accent active:scale-[0.97]";
const eyebrow = "reveal text-center text-sm font-medium text-accent";
const h2 = "reveal mt-2 text-center text-2xl font-semibold tracking-tight sm:text-4xl";
const section = "mx-auto max-w-6xl px-4 py-14 sm:py-24";
/** A slide in a Rail: most of the screen wide on phones, a normal grid cell from sm up. */
export const slide = "w-[84%] shrink-0 snap-start sm:w-auto";
export const calm = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

const scrollToChild = (el: HTMLElement | null, k: number) => {
  const c = el?.children[k] as HTMLElement | undefined;
  if (el && c) el.scrollTo({ left: c.offsetLeft - el.offsetLeft - 16, behavior: calm() ? "auto" : "smooth" });
};

/** Swipeable row with dots on phones; from sm up the `grid` classes take over and the dots hide. */
export function Rail({ children, label, grid = "", auto = 0, dotsOnly = false }: { children: ReactNode; label: string; grid?: string; auto?: number; dotsOnly?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const [i, setI] = useState(0);
  const [held, setHeld] = useState(false);
  const n = Children.count(children);
  const go = (k: number) => scrollToChild(ref.current, k);
  useEffect(() => {
    if (!auto || held || calm()) return;
    const t = setTimeout(() => scrollToChild(ref.current, (i + 1) % n), auto);
    return () => clearTimeout(t);
  }, [auto, held, i, n]);
  return (
    <div>
      <div
        ref={ref}
        role="region"
        aria-label={label}
        tabIndex={0}
        onPointerDown={() => setHeld(true)}
        onScroll={(e) => {
          const el = e.currentTarget;
          const w = (el.children[0] as HTMLElement | undefined)?.offsetWidth ?? 1;
          setI(Math.min(n - 1, Math.round(el.scrollLeft / (w + 12))));
        }}
        className={`-mx-4 flex snap-x snap-mandatory scroll-px-4 gap-3 overflow-x-auto px-4 pb-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden ${grid}`}
      >
        {children}
      </div>
      <div className={`mt-3 flex justify-center gap-1.5 ${dotsOnly ? "" : "sm:hidden"}`}>
        {Array.from({ length: n }, (_, k) => (
          <button
            key={k}
            aria-label={`Show ${k + 1} of ${n}`}
            aria-current={i === k}
            onClick={() => {
              setHeld(true);
              go(k);
            }}
            className={`h-1.5 rounded-full transition-all ${i === k ? "w-5 bg-accent" : "w-1.5 bg-line"}`}
          />
        ))}
      </div>
    </div>
  );
}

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
export const spot = (e: MouseEvent<HTMLElement>) => {
  const r = e.currentTarget.getBoundingClientRect();
  e.currentTarget.style.setProperty("--mx", `${e.clientX - r.left}px`);
  e.currentTarget.style.setProperty("--my", `${e.clientY - r.top}px`);
};

/** One sample report per ticker, fetched once and shared by the phone hero and the demo cards. */
export function useSamples() {
  const [s, setS] = useState<Record<string, Report | null>>({});
  useEffect(() => {
    PRESETS.forEach(([t]) => getSample(t).then((r) => setS((cur) => ({ ...cur, [t]: r }))));
  }, []);
  return s;
}

export function Spark({ r }: { r: Report }) {
  const vals = (r.financial_metrics?.["Revenue"]?.history ?? []).map((p) => p.val);
  if (vals.length < 2) return null;
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const pts = vals.map((v, k) => `${(k / (vals.length - 1)) * 100},${30 - ((v - lo) / (hi - lo || 1)) * 26}`).join(" ");
  return (
    <svg viewBox="0 0 100 32" preserveAspectRatio="none" className="h-14 w-full" aria-hidden>
      <polygon points={`0,32 ${pts} 100,32`} fill="var(--accent)" opacity="0.12" />
      <polyline points={pts} fill="none" stroke="var(--accent)" strokeWidth="2" vectorEffect="non-scaling-stroke" pathLength={1} className="draw" />
    </svg>
  );
}

/** Phone hero: real figures from the sample reports as crisp swipeable cards (a screenshot is unreadable at 390 px). */
export function LiveCard({ ticker, name, r }: { ticker: string; name: string; r: Report | null | undefined }) {
  const m = r?.financial_metrics ?? {};
  const rev = latest(m["Revenue"]);
  const ni = latest(m["Net Income"]);
  const g = r?.verification?.grounding;
  const tiles: [string, string][] = [
    ["Revenue", usd(rev)],
    ["Growth", pct(yoy(m["Revenue"]?.history))],
    ["Net margin", pct(rev && ni !== null ? ni / rev : null)],
  ];
  return (
    <Link href={`/report?t=${ticker}`} prefetch className={`${slide} block rounded-2xl border border-line bg-surface/90 p-4 text-left shadow-xl backdrop-blur transition active:scale-[0.98]`}>
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="text-xl font-semibold">{ticker}</div>
          <div className="text-xs text-muted">{name}</div>
        </div>
        {r ? <VerdictBadge verdict={verdictFromMemo(r.final_memo)} small /> : <span className="h-6 w-20 animate-pulse rounded-full bg-surface-2" />}
      </div>
      <dl className="mt-3 grid grid-cols-3 gap-2">
        {tiles.map(([k, v]) => (
          <div key={k} className="rounded-lg bg-surface-2 px-2 py-1.5">
            <dt className="text-[10px] uppercase tracking-wide text-muted">{k}</dt>
            <dd className="num text-sm font-semibold">{r ? v : "…"}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-3">{r ? <Spark r={r} /> : <div className="h-14 animate-pulse rounded-lg bg-surface-2" />}</div>
      <div className="mt-2 flex items-center justify-between text-xs">
        <span className="text-muted">Revenue, last 5 years</span>
        {g != null && (
          <span className="inline-flex items-center gap-1 font-medium text-good-ink">
            <ShieldCheck size={13} aria-hidden /> {Math.round(g * 100)}% traced
          </span>
        )}
      </div>
    </Link>
  );
}

/** Desktop hero: the dashboard tilts flat as you scroll, the memo and peer screens fan out behind it, chips float on top. */
function HeroStage({ msft }: { msft: Report | null | undefined }) {
  const g = msft?.verification?.grounding;
  return (
    <div className="hero-stage relative mx-auto mt-14 hidden max-w-5xl sm:block">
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

      <div className="float-a absolute -left-2 top-1/4 rounded-xl border border-line bg-surface/90 p-3 text-left shadow-xl backdrop-blur">
        <p className="text-[11px] font-medium uppercase tracking-wide text-muted">Microsoft · verdict</p>
        <div className="mt-1.5">{msft ? <VerdictBadge verdict={verdictFromMemo(msft.final_memo)} /> : <span className="block h-7 w-24 animate-pulse rounded-full bg-surface-2" />}</div>
      </div>
      {g != null && (
        <div className="float-b absolute -right-2 top-1/2 flex items-center gap-2.5 rounded-xl border border-line bg-surface/90 p-3 text-left shadow-xl backdrop-blur">
          <span className="grid size-9 place-items-center rounded-lg bg-good/15 text-good-ink">
            <ShieldCheck size={18} aria-hidden />
          </span>
          <span>
            <span className="num block text-lg font-semibold leading-tight">{Math.round(g * 100)}%</span>
            <span className="text-xs text-muted">of figures traced to SEC data</span>
          </span>
        </div>
      )}
      <a href="#agents" className="float-b absolute -bottom-5 left-[12%] flex items-center gap-2 rounded-full border border-line bg-surface/90 px-4 py-2 text-sm shadow-xl backdrop-blur transition hover:border-accent">
        <span className="pulse-dot size-2 rounded-full bg-good" aria-hidden />
        6 agents · memo written and checked
      </a>
    </div>
  );
}

/** Product tour: pick a view (swipe the screenshot on phones); it auto-advances every 6 s until you interact. */
function Tour() {
  const [i, setI] = useState(0);
  const [auto, setAuto] = useState(true);
  const x0 = useRef<number | null>(null);
  useEffect(() => {
    if (!auto || calm()) return;
    const t = setTimeout(() => setI((n) => (n + 1) % SHOTS.length), 6000);
    return () => clearTimeout(t);
  }, [i, auto]);
  const pick = (n: number) => {
    setI((n + SHOTS.length) % SHOTS.length);
    setAuto(false);
  };
  const swipe = {
    onTouchStart: (e: TouchEvent) => (x0.current = e.touches[0].clientX),
    onTouchEnd: (e: TouchEvent) => {
      const dx = e.changedTouches[0].clientX - (x0.current ?? e.changedTouches[0].clientX);
      if (Math.abs(dx) > 40) pick(i + (dx < 0 ? 1 : -1));
    },
  };
  const s = SHOTS[i];
  return (
    <div className="grid items-center gap-5 lg:grid-cols-[2fr_3fr] lg:gap-8">
      <div role="tablist" aria-label="Product tour" className="flex gap-1 rounded-full border border-line bg-surface p-1 lg:block lg:space-y-3 lg:rounded-none lg:border-0 lg:bg-transparent lg:p-0">
        {SHOTS.map(({ icon: Icon, label, title, body }, n) => (
          <button
            key={label}
            role="tab"
            aria-selected={i === n}
            onClick={() => pick(n)}
            className={`relative flex-1 overflow-hidden rounded-full px-2 py-2 text-center text-xs font-medium transition lg:block lg:w-full lg:rounded-xl lg:border lg:p-4 lg:text-left lg:text-base lg:font-normal ${
              i === n ? "bg-accent text-white lg:border-accent lg:bg-surface lg:text-ink lg:shadow-lg" : "text-ink-2 lg:border-line lg:bg-surface/60 lg:hover:border-accent/50"
            }`}
          >
            <span className="flex items-center justify-center gap-1.5 lg:justify-start lg:text-sm lg:font-medium lg:text-accent">
              <Icon size={15} className="hidden lg:block" aria-hidden /> {label}
            </span>
            <span className="mt-1 hidden font-semibold lg:block">{title}</span>
            {i === n && <span className="mt-1 hidden text-sm text-ink-2 lg:block">{body}</span>}
            {i === n && auto && <span key={i} className="tour-bar absolute bottom-0 left-0 hidden h-0.5 bg-accent lg:block" aria-hidden />}
          </button>
        ))}
      </div>
      <div>
        <div className="grid touch-pan-y" {...swipe}>
          {SHOTS.map((sh, n) => (
            <div key={sh.label} role="tabpanel" aria-hidden={i !== n} className={`[grid-area:1/1] transition duration-500 ${i === n ? "opacity-100" : "pointer-events-none translate-y-3 opacity-0"}`}>
              <Shot src={sh.src} alt={sh.alt} />
            </div>
          ))}
        </div>
        <div className="mt-4 text-center lg:hidden" aria-live="polite">
          <p key={i} className="word-in font-semibold">{s.title}</p>
          <p className="mt-1 text-sm text-ink-2">{s.body}</p>
          <p className="mt-2 text-xs text-muted">Swipe the screen or tap a tab</p>
        </div>
      </div>
    </div>
  );
}

function DemoCard({ ticker, name, r }: { ticker: string; name: string; r: Report | null | undefined }) {
  const m = r?.financial_metrics ?? {};
  const rev = latest(m["Revenue"]);
  const ni = latest(m["Net Income"]);
  const rows: [string, string][] = [
    ["Revenue", usd(rev)],
    ["Revenue growth", pct(yoy(m["Revenue"]?.history))],
    ["Net margin", pct(rev && ni !== null ? ni / rev : null)],
  ];
  return (
    <Link href={`/report?t=${ticker}`} prefetch onMouseMove={spot} className={`${slide} spotlight group flex flex-col rounded-xl border border-line p-5 transition hover:-translate-y-1 hover:border-accent hover:shadow-xl active:scale-[0.98]`}>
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

/** Phone only: a sign-up bar that slides up once the hero's buttons scroll away, and hides at the final call to action. */
function MobileCTA() {
  const [show, setShow] = useState(false);
  useEffect(() => {
    const seen = new Map<Element, boolean>();
    const io = new IntersectionObserver((es) => {
      es.forEach((e) => seen.set(e.target, e.isIntersecting));
      setShow(![...seen.values()].some(Boolean));
    });
    ["hero-cta", "final-cta", "site-footer"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) {
        seen.set(el, true);
        io.observe(el);
      }
    });
    return () => io.disconnect();
  }, []);
  return (
    <div
      className={`fixed inset-x-3 z-40 flex items-center gap-3 rounded-2xl border border-line bg-surface/85 p-2 pl-4 shadow-2xl backdrop-blur-xl transition duration-300 sm:hidden ${show ? "translate-y-0 opacity-100" : "pointer-events-none translate-y-[150%] opacity-0"}`}
      style={{ bottom: "calc(env(safe-area-inset-bottom) + 12px)" }}
      aria-hidden={!show}
    >
      <span className="min-w-0 flex-1 text-sm leading-tight">
        <span className="block font-semibold">Your first memo is free</span>
        <span className="text-xs text-muted">Google or email, no card</span>
      </span>
      <Link href="/login?mode=signup" tabIndex={show ? 0 : -1} className="inline-flex h-10 shrink-0 items-center gap-1.5 rounded-xl bg-accent px-4 text-sm font-medium text-white active:scale-[0.97]">
        Get started <ArrowRight size={15} aria-hidden />
      </Link>
    </div>
  );
}

export default function Landing() {
  const samples = useSamples();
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
        <div className="mx-auto max-w-6xl px-4 pb-12 pt-10 text-center sm:pb-24 sm:pt-20">
          <p className="mx-auto inline-flex items-center gap-1.5 rounded-full border border-line bg-surface/80 px-3 py-1 text-xs font-medium text-ink-2 backdrop-blur">
            <Sparkles size={13} className="text-accent" aria-hidden /> AI credit underwriting<span className="hidden sm:inline"> for research and credit teams</span>
          </p>
          <h1 className="mx-auto mt-5 max-w-5xl text-[2rem] font-semibold leading-[1.1] tracking-tight sm:text-6xl sm:leading-[1.08]">
            Underwrite <Rotator />
            <br className="hidden sm:block" /> with a credit memo you can defend.
          </h1>
          <p className="mx-auto mt-4 max-w-2xl text-ink-2 sm:mt-6 sm:text-lg">
            Hundreds of pages of SEC 10-K in, a clear credit verdict out.
            <span className="hidden sm:inline">
              {" "}FinSight pulls five years of audited financials, weighs the news and the competition, and drafts the memo with
              every figure traced back to its source.
            </span>
          </p>
          <div id="hero-cta" className="mt-7 grid grid-cols-2 gap-2 sm:mt-8 sm:flex sm:justify-center sm:gap-3">
            <Link href="/login?mode=signup" className={primary}>
              Get started<span className="hidden sm:inline"> free</span> <ArrowRight size={16} aria-hidden />
            </Link>
            <Link href="/report?t=MSFT" prefetch className={secondary}>
              <span className="sm:hidden">Live demo</span>
              <span className="hidden sm:inline">See a live demo report</span>
            </Link>
          </div>
          <p className="mt-3 text-sm text-muted">
            Free<span className="hidden sm:inline"> · Sign in with Google or email</span> · Have an account?{" "}
            <Link href="/login" className="font-medium text-accent hover:underline">
              Log in
            </Link>
          </p>

          {/* Phone hero: swipeable live cards */}
          <div className="relative mt-9 sm:hidden">
            <div className="pointer-events-none absolute inset-x-6 -top-4 bottom-8 -z-10 rounded-full bg-accent/25 blur-3xl" aria-hidden />
            <p className="mb-3 inline-flex items-center gap-2 rounded-full border border-line bg-surface/80 px-3 py-1 text-xs text-ink-2 backdrop-blur">
              <span className="pulse-dot size-1.5 rounded-full bg-good" aria-hidden /> Real reports · swipe
            </p>
            <Rail label="Sample reports" auto={4000} dotsOnly>
              {PRESETS.map(([t, name]) => (
                <LiveCard key={t} ticker={t} name={name} r={samples[t]} />
              ))}
            </Rail>
          </div>
          <HeroStage msft={samples.MSFT} />
        </div>
      </section>

      {/* Proof points */}
      <section className="border-b border-line bg-surface">
        <dl className="reveal mx-auto grid max-w-6xl grid-cols-4 gap-2 px-3 py-6 text-center sm:grid-cols-2 sm:gap-6 sm:px-4 sm:py-12 md:grid-cols-4">
          {[
            [<>~<CountUp to={36} suffix="s" /></>, <>~<CountUp to={36} suffix=" s" /></>, "per memo", "median time per memo in our benchmark"],
            [<CountUp key="y" to={5} suffix="y" />, <CountUp key="y" to={5} suffix=" years" />, "audited data", "of audited SEC financials per company"],
            [<CountUp key="a" to={6} suffix="" />, <CountUp key="a" to={6} suffix=" agents" />, "AI agents", "research, write and check each report"],
            ["~1¢", "~1¢", "per memo", "typical model cost per memo"],
          ].map(([v, wide, short, long]) => (
            <div key={long as string}>
              <dt className="sr-only">{long}</dt>
              <dd className="num text-gradient text-2xl font-semibold tracking-tight sm:text-4xl">
                <span className="sm:hidden">{v}</span>
                <span className="hidden sm:inline">{wide}</span>
              </dd>
              <dd className="mt-0.5 text-[11px] leading-tight text-muted sm:mt-1 sm:text-sm">
                <span className="sm:hidden">{short}</span>
                <span className="hidden sm:inline">{long}</span>
              </dd>
            </div>
          ))}
        </dl>
      </section>

      {/* How it works */}
      <section className={section}>
        <p className={eyebrow}>How it works</p>
        <h2 className={h2}>From ticker to verdict in three steps</h2>
        <div className="reveal relative mt-8 sm:mt-12">
          <span className="absolute left-[16%] right-[16%] top-10 hidden h-px bg-gradient-to-r from-transparent via-accent/50 to-transparent md:block" aria-hidden />
          <Rail label="How it works" grid="sm:mx-0 sm:grid sm:grid-cols-3 sm:gap-4 sm:overflow-visible sm:px-0">
            {STEPS.map((s, i) => (
              <div key={s.title} onMouseMove={spot} className={`${slide} spotlight relative rounded-xl border border-line p-6 transition hover:-translate-y-1 hover:shadow-xl`}>
                <span className="grid size-9 place-items-center rounded-full bg-accent text-sm font-semibold text-white shadow-lg shadow-accent/30" aria-hidden>
                  {i + 1}
                </span>
                <h3 className="mt-4 font-semibold">{s.title}</h3>
                <p className="mt-1 text-sm text-ink-2">{s.body}</p>
              </div>
            ))}
          </Rail>
        </div>
      </section>

      {/* The six agents */}
      <section id="agents" className="scroll-mt-16 border-t border-line">
        <div className={section}>
          <p className={eyebrow}>Meet the agents</p>
          <h2 className={h2}>Six agents, one memo you can trust</h2>
          <p className="reveal mx-auto mt-3 max-w-2xl text-center text-sm text-ink-2 sm:text-base">
            Four analysts research in parallel, an underwriter writes, and a critic checks every figure. Tap an agent, or watch them work.
          </p>
          <div className="reveal mt-8 sm:mt-12">
            <AgentCrew r={samples.MSFT} />
          </div>
        </div>
      </section>

      {/* Features */}
      <section className="border-y border-line bg-surface-2/50">
        <div className={section}>
          <p className={eyebrow}>Features</p>
          <h2 className={h2}>Everything a first-pass credit review needs</h2>
          <p className="reveal mx-auto mt-3 max-w-2xl text-center text-sm text-ink-2 sm:text-base">Built so an analyst can trust the draft, not just read it.</p>
          <div className="reveal mt-8 sm:mt-12">
            <Rail label="Features" grid="sm:mx-0 sm:grid sm:grid-cols-2 sm:gap-4 sm:overflow-visible sm:px-0 lg:grid-cols-4">
              {FEATURES.map(({ icon: Icon, title, body }) => (
                <div key={title} onMouseMove={spot} className={`${slide} spotlight group rounded-xl border border-line p-5 transition hover:-translate-y-1 hover:border-accent/50 hover:shadow-xl`}>
                  <span className="grid size-10 place-items-center rounded-lg bg-accent/10 text-accent transition group-hover:scale-110 group-hover:bg-accent group-hover:text-white">
                    <Icon size={20} aria-hidden />
                  </span>
                  <h3 className="mt-4 font-semibold">{title}</h3>
                  <p className="mt-1 text-sm text-ink-2">{body}</p>
                </div>
              ))}
            </Rail>
          </div>
        </div>
      </section>

      {/* Product tour */}
      <section className={section}>
        <p className={eyebrow}>Take the tour</p>
        <h2 className={h2}>One report, every angle</h2>
        <div className="reveal mt-8 sm:mt-12">
          <Tour />
        </div>
      </section>

      {/* Demo reports */}
      <section id="demo" className="border-y border-line bg-surface-2/50">
        <div className={section}>
          <p className={eyebrow}>No sign-up needed</p>
          <h2 className={h2}>Open a demo report</h2>
          <p className="reveal mx-auto mt-3 max-w-2xl text-center text-sm text-ink-2 sm:text-base">
            Full reports, pre-generated from each company&apos;s latest 10-K. Click one and look around.
          </p>
          <div className="reveal mt-8 sm:mt-12">
            <Rail label="Demo reports" grid="sm:mx-0 sm:grid sm:grid-cols-2 sm:gap-4 sm:overflow-visible sm:px-0 md:grid-cols-3">
              {PRESETS.map(([t, name]) => (
                <DemoCard key={t} ticker={t} name={name} r={samples[t]} />
              ))}
            </Rail>
          </div>
        </div>
      </section>

      {/* Under the hood */}
      <section className={`${section} text-center`}>
        <p className={eyebrow.replace("text-center ", "")}>Under the hood</p>
        <h2 className={h2}>Built like production software</h2>
        <p className="reveal mx-auto mt-3 max-w-2xl text-sm text-ink-2 sm:text-base">
          A multi-agent pipeline on real SEC data, with secure accounts and a database built to scale to hundreds of thousands of users.
        </p>
        {/* Phones: one moving line instead of four rows of pills */}
        <div className="marquee-mask -mx-4 mt-6 overflow-hidden sm:hidden" aria-hidden>
          <ul className="marquee flex w-max gap-2 px-4">
            {[...STACK, ...STACK].map((s, k) => (
              <li key={k} className="whitespace-nowrap rounded-full border border-line bg-surface px-3 py-1.5 text-sm text-ink-2">
                {s}
              </li>
            ))}
          </ul>
        </div>
        <ul className="reveal mx-auto mt-8 hidden max-w-4xl flex-wrap justify-center gap-2 sm:flex">
          {STACK.map((s) => (
            <li key={s} className="rounded-full border border-line bg-surface px-3 py-1.5 text-sm text-ink-2 transition hover:border-accent hover:text-ink">
              {s}
            </li>
          ))}
        </ul>
        <p className="sr-only">Stack: {STACK.join(", ")}</p>
        <div className="reveal mx-auto mt-8 max-w-4xl text-left sm:mt-10">
          <Rail label="Security and speed" grid="sm:mx-0 sm:grid sm:grid-cols-3 sm:gap-4 sm:overflow-visible sm:px-0">
            {SECURITY.map(({ icon: Icon, title, body }) => (
              <div key={title} onMouseMove={spot} className={`${slide} spotlight rounded-xl border border-line p-5 transition hover:-translate-y-1 hover:shadow-xl`}>
                <Icon size={20} className="text-accent" aria-hidden />
                <h3 className="mt-3 font-semibold">{title}</h3>
                <p className="mt-1 text-sm text-ink-2">{body}</p>
              </div>
            ))}
          </Rail>
        </div>
      </section>

      {/* Final call to action */}
      <section className="px-4 pb-16 sm:pb-24">
        <div
          id="final-cta"
          className="reveal relative mx-auto max-w-5xl overflow-hidden rounded-3xl px-6 py-12 text-center text-white shadow-2xl shadow-accent/25 sm:py-16"
          style={{ background: "radial-gradient(40rem 20rem at 85% 0%, #8b5cf6, transparent), linear-gradient(135deg, var(--accent), #1e40af)" }}
        >
          <div className="pointer-events-none absolute inset-0 opacity-20" style={{ background: "radial-gradient(#fff 1px, transparent 1px) 0 0 / 20px 20px" }} aria-hidden />
          <h2 className="relative text-2xl font-semibold tracking-tight sm:text-4xl">Your next credit memo is a minute away</h2>
          <p className="relative mx-auto mt-3 max-w-xl text-sm text-white/85 sm:text-base">Create a free account and analyse any US-listed company from its latest 10-K.</p>
          <div className="relative mt-7 grid grid-cols-2 gap-2 sm:mt-8 sm:flex sm:justify-center sm:gap-3">
            <Link href="/login?mode=signup" className="inline-flex h-11 items-center justify-center gap-2 rounded-xl bg-white px-5 font-medium text-black transition hover:-translate-y-0.5 active:scale-[0.97]">
              <span className="sm:hidden">Sign up</span>
              <span className="hidden sm:inline">Create a free account</span> <ArrowRight size={16} aria-hidden />
            </Link>
            <Link href="/login" className="inline-flex h-11 items-center justify-center rounded-xl border border-white/40 px-5 font-medium transition hover:bg-white/10 active:scale-[0.97]">
              Log in
            </Link>
          </div>
        </div>
      </section>

      <footer id="site-footer" className="border-t border-line">
        <div className="mx-auto flex max-w-6xl flex-col gap-2 px-4 py-8 text-xs text-muted sm:flex-row sm:justify-between">
          <p>© {new Date().getFullYear()} FinSight. Research drafts for professionals, not investment advice. <Link href="/privacy" className="underline-offset-2 hover:text-ink hover:underline">Privacy</Link></p>
          <p>Data: SEC EDGAR and XBRL, Yahoo Finance (market cap), public news.</p>
        </div>
      </footer>

      <MobileCTA />
    </main>
  );
}

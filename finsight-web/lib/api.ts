import { stripMarkers } from "./citations";
import type { LlmCall, Metrics, MonthCost, Report, Sources } from "./finance";
import { parseSSE } from "./sse";
import { authFetch } from "./auth";

const BASE = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1").replace(/\/$/, "");
const HEALTH = BASE.replace(/\/api\/v1$/, "") + "/health";

export type ChatMsg = { role: "user" | "assistant"; content: string; sources?: Sources };

// Plain-language errors for network failures and timeouts; other errors pass through.
function friendly(e: unknown): Error {
  if ((e as Error).name === "AbortError") return new Error("The server took too long to respond. It may still be waking up — try again in a minute.");
  if (e instanceof TypeError) return new Error("Can't reach the analysis server. Check your connection or try again shortly.");
  return e as Error;
}

async function failure(res: Response): Promise<Error> {
  const detail = await res.json().then((j) => j?.detail, () => null);
  return new Error(typeof detail === "string" ? detail : `Server returned ${res.status}`);
}

async function call<T>(url: string, init: RequestInit, timeoutMs: number, signedIn = true): Promise<T> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const req = { ...init, signal: ctrl.signal, headers: { "Content-Type": "application/json" } };
    const res = await (signedIn ? authFetch(url, req) : fetch(url, req));
    if (!res.ok) throw await failure(res);
    return (await res.json()) as T;
  } catch (e) {
    throw friendly(e);
  } finally {
    clearTimeout(timer);
  }
}

/** Render's free tier sleeps after 15 min idle; one ping wakes it (~50 s). */
export const wake = () => call<{ status: string }>(HEALTH, { method: "GET" }, 90_000, false).then(() => true);

/** [ticker, name] of the shipped samples; keep in sync with PRESETS in scripts/build_samples.py. */
export const PRESETS = [
  ["MSFT", "Microsoft"],
  ["AAPL", "Apple"],
  ["NVDA", "Nvidia"],
];

const samples = new Map<string, Promise<Report | null>>();

/** Pre-generated report shipped with the site (scripts/build_samples.py), or null. Opens presets instantly while the
 *  backend sleeps. Fetched once per page load, so a card the home page already filled opens without another request. */
export function getSample(ticker: string): Promise<Report | null> {
  const t = ticker.toUpperCase();
  if (!PRESETS.some(([p]) => p === t)) return Promise.resolve(null);
  let p = samples.get(t);
  if (!p) {
    p = fetch(`/samples/${t}.json`)
      .then((r) => (r.ok ? (r.json() as Promise<Report>) : null))
      .catch(() => null)
      .then((r) => {
        if (!r) samples.delete(t); // try again next time
        return r;
      });
    samples.set(t, p);
  }
  return p;
}

/** One agent or ingest step starting or finishing, streamed by /analyze/stream (config/telemetry.py:_emit). */
export type Progress = { name: string; kind: "node" | "step"; status: "start" | "end"; ms?: number };
type StreamEvent = ({ type: "progress" } & Progress) | { type: "result"; report: Report } | { type: "error"; detail: string };

async function analyzeStream(key: string, fresh: boolean, onProgress: (e: Progress) => void): Promise<Report> {
  const body = JSON.stringify({ ticker: key, fresh });
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 240_000);
  try {
    const res = await authFetch(`${BASE}/analyze/stream`, { method: "POST", body, signal: ctrl.signal, headers: { "Content-Type": "application/json" } });
    // Backend from before streaming existed (e.g. mid-deploy): same report, just no live progress.
    if (res.status === 404) return await call<Report>(`${BASE}/analyze`, { method: "POST", body }, 180_000);
    if (!res.ok || !res.body) throw await failure(res);
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      const { events, rest } = parseSSE(buf + value);
      buf = rest;
      for (const e of events as StreamEvent[]) {
        if (e.type === "progress") onProgress(e);
        else if (e.type === "result") return e.report;
        else if (e.type === "error") throw new Error(e.detail);
      }
    }
    throw new Error("The connection closed before the report arrived. Please try again.");
  } catch (e) {
    throw friendly(e);
  } finally {
    clearTimeout(timer);
  }
}

const inFlight = new Map<string, { p: Promise<Report>; listeners: Set<(e: Progress) => void> }>();

/** Runs the agent pipeline, reporting each agent's progress to `onProgress`. Concurrent calls for one ticker share a
 *  request so the 512 MB backend never runs it twice. `fresh` (the Re-run button) makes the backend skip its 6 h report cache. */
export function analyze(ticker: string, fresh = false, onProgress?: (e: Progress) => void): Promise<Report> {
  const key = ticker.toUpperCase();
  let job = inFlight.get(key);
  if (!job) {
    const listeners = new Set<(e: Progress) => void>();
    const p = analyzeStream(key, fresh, (e) => listeners.forEach((f) => f(e)))
      .then((r) => ({ ...r, ticker: (r.ticker || key).toUpperCase() })) // a company name comes back as its ticker
      .finally(() => inFlight.delete(key));
    job = { p, listeners };
    inFlight.set(key, job);
  }
  if (onProgress) job.listeners.add(onProgress);
  return job.p;
}

/** What the signed-in user's memos cost: totals by month, and this month's latest memos call by call (src/usage.py). */
export type MonthlyCosts = {
  month: string;
  months: MonthCost[];
  memos: { id: number; ticker: string; at: string; cost_usd: number; tokens: number; calls: Pick<LlmCall, "node" | "model" | "input" | "output" | "cost" | "fallback">[] }[];
};
export const monthlyCosts = () => call<MonthlyCosts>(`${BASE}/costs`, { method: "GET" }, 90_000);

export function chat(report: Report, history: ChatMsg[], query: string) {
  return call<{ answer: string; sources?: Sources }>(
    `${BASE}/chat`,
    {
      method: "POST",
      body: JSON.stringify({
        ticker: report.ticker,
        tenant_id: report.tenant_id,
        user_query: query,
        chat_history: history.slice(-6).map((m) => ({ role: m.role, content: stripMarkers(m.content) })), // backend only reads the last 6
        memo_text: stripMarkers(report.final_memo).slice(0, 3000), // backend truncates at 3000
        financial_metrics: report.financial_metrics as Metrics,
        competitors: report.competitors ?? [], // used only when the question is about peers
      }),
    },
    90_000,
  );
}

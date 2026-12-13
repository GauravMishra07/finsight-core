import type { ChatMsg } from "./api";
import { currentUser } from "./auth";
import type { Report } from "./finance";

// Browser-only cache so reopening a ticker doesn't re-run the pipeline on the free backend. Kept per account, so a
// shared browser never shows one person's reports or chats to another, or to a signed-out visitor.
const MAX_REPORTS = 5;

function scope(): string | null {
  const u = currentUser();
  if (!u) return null;
  const s = `finsight:u${u.id}`;
  // Before accounts, reports and chats were stored unscoped: hand them to the first account that signs in here.
  try {
    const old = localStorage.getItem("finsight:reports");
    if (old !== null) {
      if (localStorage.getItem(`${s}:reports`) === null) localStorage.setItem(`${s}:reports`, old);
      localStorage.removeItem("finsight:reports");
      for (const k of Object.keys(localStorage).filter((k) => k.startsWith("finsight:chat:"))) {
        localStorage.setItem(`${s}:chat:${k.slice(14)}`, localStorage.getItem(k)!);
        localStorage.removeItem(k);
      }
    }
  } catch {}
  return s;
}

function read<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

function write(key: string, value: unknown) {
  if (key.startsWith("null:")) return; // signed out: nothing to save to
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* storage full or blocked: the app still works, just without the cache */
  }
}

export const listReports = () => (scope() ? read<Report[]>(`${scope()}:reports`, []) : []);
export const getReport = (ticker: string) => listReports().find((r) => r.ticker === ticker.toUpperCase());

export function saveReport(r: Report) {
  const rest = listReports().filter((x) => x.ticker !== r.ticker);
  const kept = [{ ...r, savedAt: Date.now() }, ...rest].slice(0, MAX_REPORTS);
  write(`${scope()}:reports`, kept);
  try {
    for (const old of rest.slice(MAX_REPORTS - 1)) localStorage.removeItem(`${scope()}:chat:${old.ticker}`);
  } catch {}
}

export const getChat = (ticker: string) => (scope() ? read<ChatMsg[]>(`${scope()}:chat:${ticker}`, []) : []);
export const saveChat = (ticker: string, msgs: ChatMsg[]) => write(`${scope()}:chat:${ticker}`, msgs.slice(-40));

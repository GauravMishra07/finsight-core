// Sessions. The access token (15-min JWT) lives only in this module's memory, never in storage, so injected script
// can't read it after a reload. The refresh token is an HttpOnly cookie the backend sets on /api/v1/auth; JS never
// sees it. On load we exchange the cookie for an access token ("silent login"), renew it 60 s before it expires,
// and once more on any 401. Concurrent renewals share one request, and tabs share results over a BroadcastChannel.
import { useEffect, useState } from "react";

const API = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1").replace(/\/$/, "");
// Production goes through the Vercel rewrite (vercel.json) so the refresh cookie is first-party: Safari and
// Chrome drop third-party cookies. Local dev (localhost:3000 -> :8000) is same-site already.
const AUTH = (process.env.NEXT_PUBLIC_AUTH_BASE_URL ?? (/localhost|127\.0\.0\.1/.test(API) ? `${API}/auth` : "/api/v1/auth")).replace(/\/$/, "");

// Same rule as NewPassword in src/auth/routes.py, so the browser explains it before submitting.
export const PASSWORD_RULE = "10 to 128 characters, an uppercase letter and a special character";
export const PASSWORD_PATTERN = "(?=.*\\p{Lu})(?=.*[^\\p{L}\\p{N}\\s]).*";
export const LOGIN_REQUIRED = "Please log in to continue.";

export type User = { id: number; email: string };
type Session = { access_token: string; expires_in: number; user: User };

let token: string | null = null;
let user: User | null = null;
let known = false; // whether we've heard from the server at least once (signed in or not)
let timer: ReturnType<typeof setTimeout> | undefined;
let inflight: Promise<boolean | null> | null = null;
const subs = new Set<() => void>();
const channel = typeof window !== "undefined" && "BroadcastChannel" in window ? new BroadcastChannel("finsight-auth") : null;

// Not a credential: only lets the page choose "signing you in" over the landing page before /refresh answers
// (layout.tsx sets data-auth from it before first paint), and holds {id, email} so the app opens at once while the
// server wakes. The cookie decides who is signed in: a 401 clears this, and no API call works without a token.
export const HINT = "finsight:signed-in";

function hinted(): User | null {
  try {
    const u = JSON.parse(localStorage.getItem(HINT) ?? "null");
    return typeof u?.id === "number" && typeof u.email === "string" ? { id: u.id, email: u.email } : null; // "1" from older versions
  } catch {
    return null;
  }
}

function apply(s: Session | null, broadcast = true) {
  token = s?.access_token ?? null;
  user = s?.user ?? null;
  known = true;
  try {
    if (s) localStorage.setItem(HINT, JSON.stringify(s.user));
    else localStorage.removeItem(HINT);
    if (s) document.documentElement.dataset.auth = "1";
    else delete document.documentElement.dataset.auth;
  } catch {}
  clearTimeout(timer);
  if (s) timer = setTimeout(() => void refresh(), Math.max(10, s.expires_in - 60) * 1000);
  subs.forEach((f) => f());
  if (broadcast) channel?.postMessage(s);
}
// Another tab signed in, renewed (its fresh token is valid here too) or signed out.
if (channel) channel.onmessage = (e: MessageEvent<Session | null>) => apply(e.data, false);

async function post(path: string, body?: unknown): Promise<Response> {
  return fetch(`${AUTH}${path}`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", "X-Requested-With": "fetch" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

async function detail(res: Response): Promise<Error> {
  const j = await res.json().catch(() => null);
  const d = j?.detail;
  if (typeof d === "string") return new Error(d);
  if (Array.isArray(d) && d[0]?.loc) {
    const field = d[0].loc[d[0].loc.length - 1];
    if (field === "email") return new Error("Enter a valid email address.");
    if (field === "password") return new Error(`Password needs: ${PASSWORD_RULE}.`);
  }
  return new Error(`Server returned ${res.status}`);
}

async function signIn(path: string, body: unknown): Promise<User> {
  let res: Response;
  try {
    res = await post(path, body);
  } catch {
    throw new Error("Can't reach the server. It may be waking up — try again in a minute.");
  }
  if (!res.ok) throw await detail(res);
  const s = (await res.json()) as Session;
  apply(s);
  return s.user;
}

/** Exchange the refresh cookie for a new access token. true = signed in, false = signed out, null = server unreachable
 *  (keep the current state). One request at a time, however many callers. */
export function refresh(): Promise<boolean | null> {
  inflight ??= post("/refresh")
    .then(async (res) => {
      if (res.ok) {
        apply((await res.json()) as Session);
        return true;
      }
      if (res.status === 401) apply(null);
      return res.status === 401 ? false : null;
    })
    .catch(() => null)
    .finally(() => {
      inflight = null;
    });
  return inflight;
}

/** Like refresh, but the free backend may be asleep (~50 s to wake), so keep trying for a minute. */
async function wakeSession(): Promise<boolean | null> {
  for (let i = 0; i < 6 && !token; i++) {
    const r = await refresh();
    if (r !== null) return r;
    await new Promise((f) => setTimeout(f, 10_000));
  }
  return token ? true : null;
}

export const login = (email: string, password: string, remember: boolean) => signIn("/login", { email, password, remember });
export const googleLogin = (credential: string) => signIn("/google", { credential, remember: true });

export async function logout(everywhere = false) {
  try {
    if (everywhere && token) {
      await fetch(`${AUTH}/logout-all`, {
        method: "POST",
        credentials: "include",
        headers: { Authorization: `Bearer ${token}`, "X-Requested-With": "fetch" },
      });
    }
    await post("/logout");
  } finally {
    apply(null);
  }
}

/** Both email a link to /reset, where the password is set; resolves to the message to show. */
export const signup = (email: string) => emailLink("/signup", email);
export const forgotPassword = (email: string) => emailLink("/forgot", email);

async function emailLink(path: string, email: string): Promise<string> {
  const res = await post(path, { email });
  if (!res.ok) throw await detail(res);
  return (await res.json()).detail;
}

export async function resetPassword(tokenFromLink: string, password: string): Promise<string> {
  const res = await post("/reset", { token: tokenFromLink, password });
  if (!res.ok) throw await detail(res);
  return (await res.json()).detail;
}

/** fetch with the Bearer token; renews once on 401. Throws LOGIN_REQUIRED when there is no session. */
export async function authFetch(url: string, init: RequestInit = {}): Promise<Response> {
  if (!token && (await wakeSession()) === null) throw new Error("Can't reach the server. It may be waking up — try again in a minute.");
  if (!token) throw new Error(LOGIN_REQUIRED);
  const go = (t: string) => fetch(url, { ...init, headers: { ...(init.headers as Record<string, string>), Authorization: `Bearer ${t}` } });
  let res = await go(token);
  if (res.status === 401 && (await refresh()) && token) res = await go(token);
  if (res.status === 401) {
    apply(null);
    throw new Error(LOGIN_REQUIRED);
  }
  return res;
}

export const currentUser = () => user;

/** The signed-in user (from the last visit until the server answers); `ready` once the first silent login has answered. */
export function useUser(): { user: User | null; ready: boolean } {
  const [, render] = useState(0);
  useEffect(() => {
    const f = () => render((n) => n + 1);
    subs.add(f);
    if (!known) {
      user ??= hinted();
      void wakeSession();
    }
    f(); // the session may have changed between this component's render and its subscription
    return () => void subs.delete(f);
  }, []);
  return { user, ready: known };
}

/** `next` from the query string, only if it's a path on this site (no open redirect to //evil.com). */
export const safeNext = (next: string | null) => (next && next.startsWith("/") && !next.startsWith("//") ? next : "/");

"use client";
import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { forgotPassword, googleLogin, login, safeNext, signup } from "@/lib/auth";

type Mode = "login" | "signup" | "forgot";
type GIS = {
  accounts: {
    id: {
      initialize(o: { client_id: string; callback: (r: { credential: string }) => void }): void;
      renderButton(el: HTMLElement, o: Record<string, unknown>): void;
    };
  };
};
declare global {
  interface Window {
    google?: GIS;
  }
}

const GOOGLE_CLIENT_ID = process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID;
const input =
  "h-11 w-full rounded-lg border border-line bg-surface px-3 text-base outline-none focus:border-accent focus:ring-2 focus:ring-accent/25";
const TITLE: Record<Mode, string> = { login: "Log in", signup: "Create your account", forgot: "Reset your password" };

function LoginForm() {
  const params = useSearchParams();
  const router = useRouter();
  const next = safeNext(params.get("next"));
  const [mode, setMode] = useState<Mode>(params.get("mode") === "signup" ? "signup" : "login");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const googleBox = useRef<HTMLDivElement>(null);

  const done = () => router.replace(next);

  useEffect(() => {
    if (!GOOGLE_CLIENT_ID || mode === "forgot") return;
    const render = () => {
      if (!window.google || !googleBox.current) return;
      window.google.accounts.id.initialize({
        client_id: GOOGLE_CLIENT_ID,
        callback: ({ credential }) => {
          setErr(null);
          setBusy(true);
          googleLogin(credential).then(done, (e) => setErr((e as Error).message)).finally(() => setBusy(false));
        },
      });
      googleBox.current.innerHTML = "";
      googleBox.current.style.colorScheme = "light"; // Google's iframe has its own background; avoid a dark-mode halo
      window.google.accounts.id.renderButton(googleBox.current, { theme: "outline", size: "large", width: 320, text: mode === "signup" ? "signup_with" : "signin_with" });
    };
    if (window.google) return render();
    const s = document.createElement("script");
    s.src = "https://accounts.google.com/gsi/client";
    s.async = true;
    s.onload = render;
    document.head.appendChild(s);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode]);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const email = String(f.get("email") ?? "");
    const password = String(f.get("password") ?? "");
    const remember = f.get("remember") === "on";
    setErr(null);
    setNote(null);
    setBusy(true);
    try {
      if (mode === "forgot") setNote(await forgotPassword(email));
      else if (mode === "signup") {
        if (password !== f.get("confirm")) throw new Error("The passwords don't match.");
        await signup(email, password, remember);
        done();
      } else {
        await login(email, password, remember);
        done();
      }
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const switchTo = (m: Mode) => {
    setMode(m);
    setErr(null);
    setNote(null);
  };

  return (
    <main className="mx-auto max-w-sm px-4 py-12 sm:py-20">
      <h1 className="text-2xl font-semibold tracking-tight">{TITLE[mode]}</h1>
      <p className="mt-1 text-sm text-ink-2">
        {mode === "forgot" ? "We'll email you a link to set a new password." : "Live analysis and the research copilot need an account. Sample reports stay open to everyone."}
      </p>

      {/* method=post: if this is submitted before the page hydrates, the password goes in a body, never in the URL */}
      <form method="post" onSubmit={submit} className="mt-6 flex flex-col gap-3">
        <label className="flex flex-col gap-1 text-sm">
          Email
          <input name="email" type="email" required maxLength={254} autoComplete="email" className={input} autoFocus />
        </label>
        {mode !== "forgot" && (
          <label className="flex flex-col gap-1 text-sm">
            <span className="flex justify-between">
              Password
              {mode === "login" && (
                <button type="button" onClick={() => switchTo("forgot")} className="text-accent hover:underline">
                  Forgot password?
                </button>
              )}
            </span>
            <input
              name="password"
              type="password"
              required
              minLength={mode === "signup" ? 10 : 1}
              maxLength={128}
              autoComplete={mode === "signup" ? "new-password" : "current-password"}
              className={input}
            />
            {mode === "signup" && <span className="text-xs text-muted">At least 10 characters. A short phrase works well.</span>}
          </label>
        )}
        {mode === "signup" && (
          <label className="flex flex-col gap-1 text-sm">
            Confirm password
            <input name="confirm" type="password" required minLength={10} maxLength={128} autoComplete="new-password" className={input} />
          </label>
        )}
        {mode !== "forgot" && (
          <label className="flex items-center gap-2 text-sm text-ink-2">
            <input name="remember" type="checkbox" defaultChecked className="size-4 accent-[var(--accent)]" />
            Keep me signed in for 30 days
          </label>
        )}

        {err && <p role="alert" className="rounded-md border border-crit/40 bg-crit/10 px-3 py-2 text-sm">{err}</p>}
        {note && <p role="status" className="rounded-md border border-good/40 bg-good/10 px-3 py-2 text-sm">{note}</p>}

        <button
          aria-disabled={busy}
          onClick={(e) => busy && e.preventDefault()}
          className="h-11 rounded-lg bg-accent font-medium text-white aria-disabled:opacity-60"
        >
          {busy ? "Please wait…" : mode === "forgot" ? "Send reset link" : mode === "signup" ? "Create account" : "Log in"}
        </button>
      </form>

      {GOOGLE_CLIENT_ID && mode !== "forgot" && (
        <>
          <div className="my-5 flex items-center gap-3 text-xs text-muted">
            <span className="h-px flex-1 bg-line" /> or <span className="h-px flex-1 bg-line" />
          </div>
          <div ref={googleBox} className="flex min-h-11 justify-center" />
        </>
      )}

      <p className="mt-6 text-center text-sm text-ink-2">
        {mode === "login" ? (
          <>New here? <button onClick={() => switchTo("signup")} className="text-accent hover:underline">Create an account</button></>
        ) : (
          <>Already have an account? <button onClick={() => switchTo("login")} className="text-accent hover:underline">Log in</button></>
        )}
      </p>
      <p className="mt-4 text-center text-xs text-muted">
        By continuing you agree to how we handle your data in our <a href="/privacy" className="hover:text-ink hover:underline">privacy policy</a>.
      </p>
    </main>
  );
}

// useSearchParams needs a Suspense boundary under static export.
export default function LoginPage() {
  return (
    <Suspense>
      <LoginForm />
    </Suspense>
  );
}

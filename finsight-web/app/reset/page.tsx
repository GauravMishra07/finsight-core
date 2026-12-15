"use client";
import { Suspense, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { PASSWORD_PATTERN, PASSWORD_RULE, resetPassword } from "@/lib/auth";

const input =
  "h-11 w-full rounded-lg border border-line bg-surface px-3 text-base outline-none focus:border-accent focus:ring-2 focus:ring-accent/25";

function ResetForm() {
  const token = useSearchParams().get("token") ?? "";
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setErr(null);
    if (f.get("password") !== f.get("confirm")) return setErr("The passwords don't match.");
    setBusy(true);
    try {
      setDone(await resetPassword(token, String(f.get("password"))));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!token)
    return <p className="text-ink-2">This link is missing its token. Open the link from the email again, or <Link href="/login" className="text-accent hover:underline">request a new one</Link>.</p>;
  if (done)
    return (
      <>
        <p role="status" className="rounded-md border border-good/40 bg-good/10 px-3 py-2 text-sm">{done}</p>
        <Link href="/login" className="mt-4 inline-block text-accent hover:underline">Go to log in</Link>
      </>
    );
  return (
    <form method="post" onSubmit={submit} className="flex flex-col gap-3">
      <label className="flex flex-col gap-1 text-sm">
        New password
        <input name="password" type="password" required pattern={PASSWORD_PATTERN} title={PASSWORD_RULE} minLength={10} maxLength={128} autoComplete="new-password" className={input} autoFocus />
        <span className="text-xs text-muted">Use {PASSWORD_RULE}. This signs you out everywhere else.</span>
      </label>
      <label className="flex flex-col gap-1 text-sm">
        Confirm new password
        <input name="confirm" type="password" required minLength={10} maxLength={128} autoComplete="new-password" className={input} />
      </label>
      {err && <p role="alert" className="rounded-md border border-crit/40 bg-crit/10 px-3 py-2 text-sm">{err}</p>}
      <button aria-disabled={busy} onClick={(e) => busy && e.preventDefault()} className="h-11 rounded-lg bg-accent font-medium text-white aria-disabled:opacity-60">
        {busy ? "Please wait…" : "Set new password"}
      </button>
    </form>
  );
}

export default function ResetPage() {
  return (
    <main className="mx-auto max-w-sm px-4 py-12 sm:py-20">
      <h1 className="mb-6 text-2xl font-semibold tracking-tight">Set your password</h1>
      <Suspense>
        <ResetForm />
      </Suspense>
    </main>
  );
}

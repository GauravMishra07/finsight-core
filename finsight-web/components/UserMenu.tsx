"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { LogIn, LogOut } from "lucide-react";
import { logout, useUser } from "@/lib/auth";

const pill = "flex items-center gap-1.5 rounded-full border border-line bg-surface px-3 py-1 text-xs text-ink-2 hover:bg-surface-2";

export default function UserMenu() {
  const { user, ready } = useUser();
  const path = usePathname();
  if (path === "/login") return null;
  if (!user) {
    // Before the session check answers, show the buttons only to browsers that weren't signed in (if-guest).
    return (
      <div className={`flex items-center gap-2 ${ready ? "" : "if-guest"}`}>
        <Link href={`/login?next=${encodeURIComponent(path)}`} className={pill}>
          <LogIn size={14} aria-hidden /> Log in
        </Link>
        <Link href="/login?mode=signup" className="hidden rounded-full bg-accent px-3 py-1 text-xs font-medium text-white hover:opacity-90 sm:block">
          Sign up free
        </Link>
      </div>
    );
  }
  return (
    <details className="relative">
      <summary className={`${pill} cursor-pointer list-none`} aria-label={`Account: ${user.email}`}>
        <span className="grid size-5 place-items-center rounded-full bg-accent text-[10px] font-semibold uppercase text-white" aria-hidden>
          {user.email[0]}
        </span>
        <span className="hidden max-w-40 truncate sm:inline">{user.email}</span>
      </summary>
      <div className="absolute right-0 z-40 mt-2 w-56 rounded-lg border border-line bg-surface p-1 text-sm shadow-lg">
        <p className="truncate px-3 py-2 text-xs text-muted">{user.email}</p>
        <button onClick={() => logout()} className="flex w-full items-center gap-2 rounded-md px-3 py-2 text-left hover:bg-surface-2">
          <LogOut size={14} aria-hidden /> Log out
        </button>
        <button onClick={() => logout(true)} className="flex w-full items-center gap-2 rounded-md px-3 py-2 text-left hover:bg-surface-2">
          <LogOut size={14} aria-hidden /> Log out on all devices
        </button>
      </div>
    </details>
  );
}

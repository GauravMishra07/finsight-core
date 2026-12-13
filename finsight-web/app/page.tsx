"use client";
import { Loader2 } from "lucide-react";
import AppHome from "@/components/AppHome";
import Landing from "@/components/Landing";
import { useUser } from "@/lib/auth";

// One shareable link: signed-in users get the app, everyone else the landing page. Until the session check answers,
// a browser that was signed in before sees "signing you in" instead (CSS on data-auth, set before first paint).
export default function Home() {
  const { user, ready } = useUser();
  if (user) return <AppHome email={user.email} />;
  if (ready) return <Landing />;
  return (
    <>
      <div className="if-guest">
        <Landing />
      </div>
      <p className="if-member flex items-center justify-center gap-2 py-24 text-sm text-muted" role="status">
        <Loader2 size={16} className="animate-spin" aria-hidden /> Signing you in… the free server can take up to a minute to wake.
      </p>
    </>
  );
}

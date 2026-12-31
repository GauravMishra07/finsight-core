import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Privacy policy — FinSight",
  description: "What FinSight stores about you, why, and how to delete it.",
};

const UPDATED = "31 December 2026";
const CONTACT = "gauravmish07@gmail.com";

export default function PrivacyPage() {
  return (
    <main className="mx-auto max-w-2xl px-4 py-12 text-ink-2 leading-relaxed sm:py-20 [&_h2]:mt-10 [&_h2]:mb-3 [&_h2]:text-lg [&_h2]:font-semibold [&_h2]:text-ink [&_li]:mt-1.5 [&_p]:mt-3 [&_ul]:mt-3 [&_ul]:list-disc [&_ul]:pl-5">
      <h1 className="text-3xl font-semibold tracking-tight text-ink">Privacy policy</h1>
      <p className="text-sm text-muted">Last updated {UPDATED}</p>
      <p>
        FinSight is a personal project that drafts credit research from public SEC filings. This page explains what it stores about
        you and why. The short version: an email address, a password hash, your login sessions and what each memo cost to run. Nothing is sold or shared for advertising.
      </p>

      <h2>What we store</h2>
      <ul>
        <li><strong>Your account:</strong> your email address, when you signed up and when you last logged in.</li>
        <li><strong>Your password:</strong> only as an Argon2id hash. The password itself is never stored and can&apos;t be read back.</li>
        <li><strong>Google sign-in:</strong> if you use it, Google tells us your email address and a Google account ID. We don&apos;t receive your contacts, files or anything else from your Google account.</li>
        <li><strong>Login sessions:</strong> for each signed-in device, a hashed session token, the browser&apos;s user-agent string and the IP address, so sessions can be signed out and misuse can be spotted.</li>
        <li><strong>Memo costs:</strong> for each memo you generate, the company ticker, the time, and the AI models, tokens and cost it used, so we can show your monthly cost. The memo itself is not stored.</li>
        <li><strong>Password reset requests:</strong> a hashed one-time token that expires after 30 minutes.</li>
      </ul>

      <h2>What stays in your browser</h2>
      <p>
        Your email address (while you are signed in), recent reports and copilot chats are saved in your browser&apos;s local storage, under your account. They are not uploaded to
        our database. Clearing your browser data removes them.
      </p>

      <h2>Cookies</h2>
      <p>
        One cookie, <code>rt</code>, keeps you signed in. It is HttpOnly (scripts can&apos;t read it) and is only sent to the login service.
        There are no advertising or tracking cookies.
      </p>

      <h2>Services that process data for us</h2>
      <ul>
        <li><strong>Neon</strong> (database, Singapore) stores the account data above.</li>
        <li><strong>Upstash</strong> (Redis) holds short-lived counters for rate limits and login lockouts.</li>
        <li><strong>Brevo</strong> sends sign-up confirmation and password-reset emails, so it receives your email address.</li>
        <li><strong>Google</strong> handles Google sign-in.</li>
        <li><strong>Render</strong> and <strong>Vercel</strong> host the app and keep standard request logs (IP address, time, page).</li>
        <li><strong>Groq</strong> runs the AI models. The company tickers you analyse and the questions you ask the copilot are sent to it, without your email or account details.</li>
      </ul>

      <h2>Why we use it</h2>
      <p>Only to run your account: sign you in, keep you signed in, reset your password, and protect the service from abuse. No marketing emails.</p>

      <h2>How long we keep it</h2>
      <p>
        Account data stays until you ask us to delete the account. Signed-out or expired sessions are removed the next time you log in.
        Reset tokens expire after 30 minutes.
      </p>

      <h2>Your choices</h2>
      <p>
        You can ask to see or delete your data at any time by emailing the address below from the email on your account. Deleting the
        account removes your account, sessions, reset tokens and memo costs.
      </p>

      <h2>Not investment advice</h2>
      <p>FinSight produces research drafts for professionals. Nothing it generates is investment advice.</p>

      <h2>Contact</h2>
      <p>
        Questions or deletion requests: <a href={`mailto:${CONTACT}`} className="text-accent hover:underline">{CONTACT}</a>
      </p>

      <p className="mt-12">
        <Link href="/" className="text-accent hover:underline">← Back to FinSight</Link>
      </p>
    </main>
  );
}

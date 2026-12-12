import { CircleAlert, ShieldCheck } from "lucide-react";
import type { Verification } from "@/lib/finance";

const MAX_SHOWN = 4;

/** One line under the report header: what the critic found when it checked the memo's figures.
 *  Status colour always comes with an icon and words, never colour alone. */
export default function VerificationLine({ v, onShow }: { v: Verification; onShow?: () => void }) {
  const revised = v.revisions > 0 ? ` · revised ${v.revisions === 1 ? "once" : `${v.revisions} times`} after the check` : "";
  const missing = [...new Set(v.ungrounded.map((u) => u.replace(/ /g, " ")))];
  const clean = !v.issues.length;
  const Icon = clean ? ShieldCheck : CircleAlert;
  const what =
    v.grounding === null
      ? "Figures checked: the memo has no $ or % figures to trace"
      : clean
        ? "Figures checked: every $ and % figure in the memo traces to SEC data or the analysts' notes"
        : `Figures checked: ${Math.round(v.grounding * 100)}% trace to SEC data or the analysts' notes`;
  return (
    <p className={`mt-1 flex items-start gap-1.5 text-xs ${clean ? "text-good-ink" : "text-ink-2"}`}>
      <Icon size={14} className={`mt-px shrink-0 ${clean ? "" : "text-warn"}`} aria-hidden />
      <span>
        {what}
        {revised}
        {!clean && missing.length > 0 && (
          <span className="text-muted">
            {" "}· couldn&apos;t trace: <span className="num">{missing.slice(0, MAX_SHOWN).join(", ")}</span>
            {missing.length > MAX_SHOWN && ` and ${missing.length - MAX_SHOWN} more`}
            {onShow && (
              <>
                {" "}·{" "}
                <button type="button" onClick={onShow} className="underline underline-offset-2 hover:text-ink">
                  show in memo
                </button>
              </>
            )}
          </span>
        )}
        {!clean && !missing.length && <span className="text-muted"> · {v.issues[0]}</span>}
      </span>
    </p>
  );
}

# src/agents/critic.py
"""Critic: checks the underwriter's memo with deterministic rules (no LLM, so it costs no tokens) and sends it
back for revision when it finds problems. Each figure is checked against what its own sentence says it is (see
grounding.check_figures), and the feedback names the correct value, so the revision can fix it rather than guess."""
from src.agents.citations import check_markers, cite_figures
from src.agents.grounding import (check_figures, headings_present, hedged_verdict, insert_figures, missing_data_claims,
                                  unsupported_claims, verdict_from_memo)
from src.agents.state import AgentState
from config.logger import setup_logger

logger = setup_logger(__name__)

MAX_REVISIONS = 2  # each revision is one more underwriter call (~4k Groq tokens of the free 200k/day)


def _issue(p: dict) -> str:
    raw, sentence = (t.replace(" ", " ") for t in (p["raw"], p["sentence"]))
    if p.get("known_as"):
        fix = (f"in the inputs this figure is {' or '.join(p['known_as'])}. If the sentence means that, keep the figure and "
               "write that name in full; otherwise replace the figure with the right one from the metrics or key ratios.")
    elif p["expected"]:
        fix = f"the inputs give {'; '.join(p['expected'])}. Replace it with the value this sentence means."
    else:
        fix = "nothing in the inputs supports it. Remove it, or say plainly that the data doesn't cover it."
    return f'"{raw}" in "{sentence}": {fix}'


def critic_node(state: AgentState) -> dict:
    memo = state.get("final_memo")
    revisions = (state.get("verification") or {}).get("revisions", 0)
    if not memo:  # the underwriter failed; its error is already in `errors`
        return {}

    # Exactly what the underwriter saw: the metrics (and ratios derived from them) and the two analyses.
    score, problems = check_figures(memo, state.get("financial_metrics") or {},
                                    [state.get("risk_analysis") or "", state.get("macro_analysis") or ""])
    structure = []
    if headings_present(memo) < 1:
        structure.append("Use exactly the four required ## headings.")
    if verdict_from_memo(memo) is None:
        structure.append("Under '## Final Underwriting Recommendation', state exactly one verdict: Approve, Review or Decline.")
    if hedge := hedged_verdict(memo):
        structure.append(f'"{hedge}" gives two verdicts. Open the recommendation with exactly one of Approve, Review or Decline: '
                         "Review if it depends on further checks. Put conditions in the justification.")
    issues = [_issue(p) for p in problems] + structure
    issues += [f'"{c[:240]}": the data has no figures for this. Say it is not available, or remove the claim.'
               for c in missing_data_claims(memo, state.get("financial_metrics") or {})]
    issues += [f'"{c[:240]}": {fix}' for c, fix in unsupported_claims(memo, state.get("financial_metrics") or {})]
    verification = {"grounding": score, "ungrounded": [p["raw"] for p in problems], "issues": issues,
                    "revisions": revisions}

    # Keep the best version seen: a revision that makes things worse is dropped, and the next one (if any)
    # starts again from the better draft. Structure first (a missing verdict breaks the UI), then grounding.
    rank = [not structure, 1.0 if score is None else score]
    best = state.get("best_draft")
    if best is None or rank >= best["rank"]:
        best = {"rank": rank, "memo": memo, "verification": verification}
    out = {"verification": verification, "best_draft": best}
    if best["memo"] != memo:
        logger.info(f"[Critic] Revision {revisions} scored {rank}, worse than {best['rank']}: keeping the earlier draft")
        out["final_memo"] = best["memo"]
        out["verification"] = {**best["verification"], "revisions": revisions}
    if out["verification"]["issues"]:
        logger.info(f"[Critic] {len(out['verification']['issues'])} issue(s) after {revisions} revision(s): "
                    f"{out['verification']['issues']}")
    if route_after_critic({**state, **out}) == "done":  # cite last: a revision must start from the plain memo
        text, passages = check_markers(best["memo"], state.get("passages") or {})
        text = insert_figures(text, state.get("financial_metrics") or {})  # here, so no rewrite ever pays for it or changes it
        out["final_memo"], figures = cite_figures(text, state.get("financial_metrics") or {})
        risk = state.get("risk_analysis")
        if risk:
            out["risk_analysis"], more = cite_figures(risk, state.get("financial_metrics") or {})
            figures.update(more)
        out["sources"] = {**(state.get("sources") or {}), **passages, **figures}
    return out


def route_after_critic(state: AgentState) -> str:
    v = state.get("verification") or {}
    return "revise" if v.get("issues") and v.get("revisions", 0) < MAX_REVISIONS else "done"

# src/agents/critic.py
"""Critic: checks the underwriter's memo with deterministic rules (no LLM, so it costs no tokens) and sends it
back for one revision when it finds problems. The same checks score memos in evals (numeric_grounding)."""
from src.agents.grounding import headings_present, numeric_grounding, verdict_from_memo
from src.agents.state import AgentState
from config.logger import setup_logger

logger = setup_logger(__name__)

MAX_REVISIONS = 1  # each revision is one more underwriter call (~4k Groq tokens of the free 200k/day)


def critic_node(state: AgentState) -> dict:
    memo = state.get("final_memo")
    revisions = (state.get("verification") or {}).get("revisions", 0)
    if not memo:  # the underwriter failed; its error is already in `errors`
        return {}

    # Exactly what the underwriter saw: metrics (plus ratios and growth derived from them) and the two analyses.
    score, ungrounded = numeric_grounding(memo, state.get("financial_metrics") or {},
                                          [state.get("risk_analysis") or "", state.get("macro_analysis") or ""])
    issues = []
    if ungrounded:
        issues.append("These figures are not in the financial metrics or analyst reports, and don't follow from "
                      f"them as a ratio or growth rate: {', '.join(dict.fromkeys(u.replace(chr(0x202f), ' ') for u in ungrounded))}. Replace each with "
                      "the correct figure from the inputs, or remove it.")
    if headings_present(memo) < 1:
        issues.append("Use exactly the four required ## headings.")
    if verdict_from_memo(memo) is None:
        issues.append("Under '## Final Underwriting Recommendation', state exactly one verdict: Approve, Review or Decline.")
    if issues:
        logger.info(f"[Critic] {len(issues)} issue(s) after {revisions} revision(s): {issues}")
    return {"verification": {"grounding": score, "ungrounded": ungrounded, "issues": issues, "revisions": revisions}}


def route_after_critic(state: AgentState) -> str:
    v = state.get("verification") or {}
    return "revise" if v.get("issues") and v.get("revisions", 0) < MAX_REVISIONS else "done"

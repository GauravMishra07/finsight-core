# tests/test_graph.py
# Offline: every node is stubbed. Run: .venv/Scripts/python -m tests.test_graph
import time

from config import telemetry
from src.agents import graph as g
from src.agents.critic import MAX_REVISIONS
from src.agents.grounding import HEADINGS

# Passes the critic: every heading and a verdict, no figures to trace.
GOOD = "\n".join(f"## {h}\nText." for h in HEADINGS[:-1]) + "\n## Final Underwriting Recommendation\nApprove."


def test_graph_runs_three_clean_steps():
    log, seen = [], []

    def stub(name, out, wait=0.0):
        def node(state):
            log.append(("start", name, time.perf_counter()))
            time.sleep(wait)
            if name in ("macro_reviewer", "underwriter"):
                seen.append((name, state.get("filing_context"), state.get("news"), state.get("risk_analysis")))
            log.append(("end", name, time.perf_counter()))
            return out
        return node

    stubs = {
        "extractor_node": stub("extractor", {"tenant_id": "T__1", "filing_chunks_indexed": True}, 0.3),
        "filing_search": lambda tenant_id: "F",
        "news_node": stub("news", {"news": "N"}, 0.2),
        "risk_analyst_node": stub("risk_analyst", {"risk_analysis": "R"}, 0.3),
        "macro_reviewer_node": stub("macro_reviewer", {"macro_analysis": "M"}),
        "underwriter_node": stub("underwriter", {"final_memo": GOOD}),
    }
    saved = {k: getattr(g, k) for k in stubs}
    for k, v in stubs.items():
        setattr(g, k, v)
    try:
        out = g.build_finsight_graph().invoke({"ticker": "T", "errors": []})
    finally:
        for k, v in saved.items():
            setattr(g, k, v)

    t = {(e, n): ts for e, n, ts in log}
    assert out["final_memo"] == GOOD
    assert out["verification"]["issues"] == [] and out["verification"]["revisions"] == 0
    assert seen[0] == ("macro_reviewer", "F", "N", None)  # macro got both inputs
    assert [s[0] for s in seen] == ["macro_reviewer", "underwriter"]  # underwriter ran ONCE
    assert seen[1][3] == "R"  # ...after risk too
    assert t[("start", "news")] < t[("end", "extractor")]  # news didn't wait for the ingest
    assert t[("start", "macro_reviewer")] < t[("end", "risk_analyst")]  # macro didn't wait for risk


def _run_with_underwriter(underwriter):
    stubs = {
        "extractor_node": lambda s: {"tenant_id": "T__1", "filing_chunks_indexed": True},
        "filing_search": lambda tenant_id: "F",
        "news_node": lambda s: {"news": "N"},
        "risk_analyst_node": lambda s: {"risk_analysis": "Revenue was $10 billion.",
                                        "financial_metrics": {"Revenue": {"value": "$10,000,000,000", "history": []}}},
        "macro_reviewer_node": lambda s: {"macro_analysis": "M"},
        "underwriter_node": underwriter,
    }
    saved = {k: getattr(g, k) for k in stubs}
    for k, v in stubs.items():
        setattr(g, k, v)
    try:
        return g.build_finsight_graph().invoke({"ticker": "T", "errors": []})
    finally:
        for k, v in saved.items():
            setattr(g, k, v)


def test_critic_sends_bad_memo_back_once():
    calls = []

    def underwriter(state):
        v = state.get("verification") or {}
        calls.append(v.get("issues"))
        if v.get("issues"):  # revision: fix the invented figure
            return {"final_memo": GOOD + " Revenue $10 billion.", "verification": {**v, "revisions": v["revisions"] + 1}}
        return {"final_memo": GOOD + " Revenue $12 billion."}  # $12B isn't in the metrics

    run = telemetry.start_run()
    out = _run_with_underwriter(underwriter)
    assert len(calls) == 2 and calls[0] is None and "$12 billion" in calls[1][0]  # issue named the figure
    assert "Revenue = $10.0B" in calls[1][0]  # ...and the value the inputs give for it
    t = telemetry.summary(run)  # the revision is its own node, after the critic's first check
    assert {"underwriter", "critic", "revision"} <= set(t["nodes"])
    assert t["node_start_ms"]["underwriter"] <= t["node_start_ms"]["critic"] <= t["node_start_ms"]["revision"]
    assert out["final_memo"].endswith("$10 billion [X1].")  # cited once the critic is done
    assert out["verification"] == {"grounding": 1.0, "ungrounded": [], "issues": [], "revisions": 1}


def test_critic_stops_after_max_revisions():
    calls = []

    def underwriter(state):  # never fixes it
        v = state.get("verification") or {}
        calls.append(1)
        out = {"final_memo": "no headings, revenue $99 billion"}
        return {**out, "verification": {**v, "revisions": v["revisions"] + 1}} if v.get("issues") else out

    out = _run_with_underwriter(underwriter)
    assert len(calls) == 1 + MAX_REVISIONS  # bounded: no infinite loop
    assert out["verification"]["issues"] and out["verification"]["revisions"] == MAX_REVISIONS


def test_critic_keeps_the_better_draft():
    calls = []

    def underwriter(state):
        v = state.get("verification") or {}
        calls.append(state.get("final_memo"))
        if not v.get("issues"):
            return {"final_memo": GOOD + " Revenue $12 billion."}  # one wrong figure
        # every revision gets worse: two wrong figures and no verdict
        return {"final_memo": "Revenue $12 billion, assets $99 billion.", "verification": {**v, "revisions": v["revisions"] + 1}}

    out = _run_with_underwriter(underwriter)
    assert out["final_memo"] == GOOD + " Revenue $12 billion."  # the first draft won
    assert calls[1:] == [GOOD + " Revenue $12 billion."] * MAX_REVISIONS  # each revision restarted from the best draft
    assert out["verification"]["revisions"] == MAX_REVISIONS and out["verification"]["ungrounded"] == ["$12 billion"]


if __name__ == "__main__":
    test_graph_runs_three_clean_steps()
    test_critic_sends_bad_memo_back_once()
    test_critic_stops_after_max_revisions()
    test_critic_keeps_the_better_draft()
    print("graph: all checks passed")

# tests/test_graph.py
# Offline: every node is stubbed. Run: .venv/Scripts/python -m tests.test_graph
import time

from src.agents import graph as g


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
        "underwriter_node": stub("underwriter", {"final_memo": "memo"}),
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
    assert out["final_memo"] == "memo"
    assert seen[0] == ("macro_reviewer", "F", "N", None)  # macro got both inputs
    assert [s[0] for s in seen] == ["macro_reviewer", "underwriter"]  # underwriter ran ONCE
    assert seen[1][3] == "R"  # ...after risk too
    assert t[("start", "news")] < t[("end", "extractor")]  # news didn't wait for the ingest
    assert t[("start", "macro_reviewer")] < t[("end", "risk_analyst")]  # macro didn't wait for risk


if __name__ == "__main__":
    test_graph_runs_three_clean_steps()
    print("graph: all checks passed")

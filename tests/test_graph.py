# tests/test_graph.py
# Offline: every node is stubbed. Run: .venv/Scripts/python -m tests.test_graph
import time

from src.agents import graph as g


def test_news_overlaps_extractor_and_macro_gets_both_inputs():
    log, seen = [], []

    def stub(name, out, wait=0.0):
        def node(state):
            log.append(("start", name, time.perf_counter()))
            time.sleep(wait)
            if name == "macro_reviewer":
                seen.append((state.get("filing_context"), state.get("news")))
            log.append(("end", name, time.perf_counter()))
            return out
        return node

    stubs = {
        "extractor_node": stub("extractor", {"tenant_id": "T__1"}, 0.3),
        "news_node": stub("news", {"news": "N"}, 0.2),
        "filing_search_node": stub("filing_search", {"filing_context": "F"}),
        "risk_analyst_node": stub("risk_analyst", {}),
        "macro_reviewer_node": stub("macro_reviewer", {}),
        "underwriter_node": stub("underwriter", {"final_memo": "M"}),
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
    assert out["final_memo"] == "M"
    assert seen == [("F", "N")]  # macro ran once, after both inputs
    assert t[("start", "news")] < t[("end", "extractor")]  # news didn't wait for the ingest
    assert t[("start", "macro_reviewer")] > t[("end", "filing_search")]


if __name__ == "__main__":
    test_news_overlaps_extractor_and_macro_gets_both_inputs()
    print("graph: all checks passed")

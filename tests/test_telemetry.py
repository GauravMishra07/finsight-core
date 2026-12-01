# tests/test_telemetry.py: offline. Cost math, LLM usage capture in config.llm.chat, and per-node
# attribution across LangGraph's parallel branches (the real graph shape, stub nodes).
import operator
import time
from types import SimpleNamespace
from typing import Annotated, TypedDict

import httpx
from groq import RateLimitError
from langgraph.graph import END, StateGraph

from config import llm, telemetry
from src.agents.graph import _timed

REQ = httpx.Request("POST", "https://api.groq.com")


def response(model, prompt=1000, cached=0, completion=500):
    usage = SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion, total_tokens=prompt + completion,
                            prompt_tokens_details=SimpleNamespace(cached_tokens=cached), queue_time=0.01)
    return SimpleNamespace(model=model, usage=usage, choices=[])


def test_cost_applies_cached_discount():
    p_in, p_out = telemetry.PRICES["openai/gpt-oss-120b"]
    i, o = telemetry.cost("openai/gpt-oss-120b", 1_000_000, 400_000, 1_000_000)
    assert abs(i - (600_000 + 200_000) * p_in / 1e6) < 1e-9 and abs(o - p_out) < 1e-9
    assert telemetry.cost("unknown/model", 10, 0, 10) == (0.0, 0.0)


def test_chat_records_usage_and_fallback():
    outcomes = iter([RateLimitError("429", response=httpx.Response(429, request=REQ, headers={"retry-after": "0"}),
                                    body=None), None])

    def create(model, **_):
        o = next(outcomes)
        if isinstance(o, Exception):
            raise o
        return response(model, cached=200)

    llm.client.chat.completions.create = create
    run = telemetry.start_run()
    llm.chat(messages=[])
    (call,) = run.llm
    assert call["fallback"] and call["attempts"] == 2 and call["cached"] == 200
    assert call["model"] == llm.FALLBACK_MODELS[0] and call["cost"] > 0


def test_parallel_nodes_share_one_run():
    class S(TypedDict):
        log: Annotated[list, operator.add]

    def fake_llm(state):
        time.sleep(0.05)
        telemetry.record_llm(model="m", input=1, cached=0, output=1, ms=1, queue_ms=0, attempts=1,
                             fallback=False, wait_ms=0, cost=0.0)
        return {"log": [1]}

    g = StateGraph(S)
    for name in ("extractor", "risk_analyst", "macro_reviewer", "underwriter"):
        g.add_node(name, _timed(name, fake_llm))
    g.set_entry_point("extractor")
    for a, b in [("extractor", "risk_analyst"), ("extractor", "macro_reviewer"),
                 ("risk_analyst", "underwriter"), ("macro_reviewer", "underwriter")]:
        g.add_edge(a, b)
    g.add_edge("underwriter", END)

    run = telemetry.start_run()
    g.compile().invoke({"log": []})
    s = telemetry.summary(run)
    assert set(s["nodes"]) == {"extractor", "risk_analyst", "macro_reviewer", "underwriter"}, s["nodes"]
    assert sorted(c["node"] for c in s["llm"]) == ["extractor", "macro_reviewer", "risk_analyst", "underwriter"]
    assert telemetry.current_node.get() == "api"  # node names don't leak into the caller's context
    # timeline + per-agent steps: the UI's breakdown must add up to each agent's time
    assert s["node_start_ms"]["extractor"] <= s["node_start_ms"]["risk_analyst"] <= s["node_start_ms"]["underwriter"]
    assert s["node_start_ms"]["underwriter"] + s["nodes"]["underwriter"] <= s["total_ms"] + 1


def test_step_records_span_and_hides_big_inputs():
    @telemetry.step("demo")
    def f(chunks):
        return len(chunks)

    run = telemetry.start_run()
    assert f(["x"] * 50) == 50
    assert telemetry.summary(run)["steps"]["demo"]["count"] == 1
    assert telemetry._brief({"self": 1, "chunks": ["x"] * 50, "t": "a" * 400}) == {"chunks": "<list of 50>",
                                                                                     "t": "<400 chars>"}


def test_pmap_keeps_order_and_telemetry_context():
    @telemetry.step("work")
    def work(x):
        time.sleep(0.02)
        return x * 2

    run = telemetry.start_run()
    telemetry.current_node.set("macro_reviewer")
    assert telemetry.pmap(work, range(6)) == [0, 2, 4, 6, 8, 10]
    s = telemetry.summary(run)
    assert s["steps"]["work"]["count"] == 6  # spans from worker threads reached the run
    assert s["node_steps"]["macro_reviewer"]["work"]["count"] == 6  # and kept the agent they ran under
    telemetry.current_node.set("api")


def test_sec_requests_are_paced_across_threads():
    from src.agents import risk_analyst as ra

    starts, real = [], ra._session.get
    ra._session.get = lambda url, **kw: starts.append(time.monotonic())
    try:
        telemetry.pmap(lambda i: ra._get("https://data.sec.gov/x"), range(8), workers=8)
        telemetry.pmap(lambda i: ra._get("https://query1.finance.yahoo.com/x"), range(4), workers=4)
    finally:
        ra._session.get = real
    sec = sorted(starts[:8])
    gaps = [b - a for a, b in zip(sec, sec[1:])]
    assert min(gaps) >= ra.SEC_GAP * 0.9, gaps  # never faster than SEC's 10 req/s
    assert len(starts) == 12


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("telemetry: all checks passed")

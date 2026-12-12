# config/telemetry.py
# Per-request latency, token and cost collector. Feeds the API response, evals/bench.py and LangSmith.
import os
import queue
import time
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from functools import wraps

from langsmith import trace, traceable

# shortcut: list prices hand-copied from console.groq.com/docs/models (Dec 2026); update when Groq changes them.
# $ per 1M tokens: (input, output). Groq bills cached input tokens at 50% (gpt-oss models only).
PRICES = {
    "openai/gpt-oss-120b": (0.33, 0.71),
    "openai/gpt-oss-20b": (0.17, 0.36),
    "qwen/qwen3.8-27b": (0.80, 4.00),
}
CACHED_INPUT_DISCOUNT = 0.5


class Run:
    """Everything measured during one request. A plain object shared by reference, so
    LangGraph's parallel branches (which run in copied contexts) all append to the same one."""

    def __init__(self):
        self.t0 = time.perf_counter()
        self.lock = threading.Lock()
        self.nodes: dict[str, float] = {}
        self.node_start: dict[str, float] = {}  # ms from request start, so the UI can draw a timeline
        self.steps: list[tuple[str, float, str]] = []  # (name, ms, agent that ran it)
        self.llm: list[dict] = []
        self.events: queue.Queue | None = None  # set when the request streams progress (api /analyze/stream)


_run: ContextVar[Run | None] = ContextVar("finsight_run", default=None)
current_node: ContextVar[str] = ContextVar("finsight_node", default="api")


def start_run() -> Run:
    run = Run()
    _run.set(run)
    return run


def cost(model: str, prompt: int, cached: int, completion: int) -> tuple[float, float]:
    """(input_cost, output_cost) in USD at list price; (0, 0) for unpriced models."""
    p_in, p_out = PRICES.get(model, (0.0, 0.0))
    input_cost = ((prompt - cached) + cached * CACHED_INPUT_DISCOUNT) * p_in / 1e6
    return input_cost, completion * p_out / 1e6


def record_llm(**call):
    run = _run.get()
    if run:
        with run.lock:
            run.llm.append({"node": current_node.get(), **call})


# Sub-steps worth showing on the loading screen (agent starts and ends are always streamed).
STREAM_STEPS = {"pinecone.cache_check", "sec.filing_text", "chunk", "ingest.embed_and_store", "filing_search"}


def _emit(run, name: str, status: str, node: bool, ms: float | None = None):
    if run and run.events is not None and (node or name in STREAM_STEPS):
        run.events.put({"type": "progress", "name": name, "kind": "node" if node else "step", "status": status,
                        **({"ms": round(ms)} if ms is not None else {})})


@contextmanager
def span(name: str, node: bool = False):
    run, t = _run.get(), time.perf_counter()
    _emit(run, name, "start", node)
    try:
        yield
    finally:
        if run:
            ms = (time.perf_counter() - t) * 1000
            _emit(run, name, "end", node, ms)
            with run.lock:
                if node:  # a node that runs again (the critic re-checks a revision) adds to its time, keeps its start
                    run.nodes[name] = run.nodes.get(name, 0.0) + ms
                    run.node_start.setdefault(name, (t - run.t0) * 1000)
                else:
                    run.steps.append((name, ms, current_node.get()))


def _short(v):
    if isinstance(v, (int, float, bool)) or v is None:
        return v
    if isinstance(v, str):
        return v if len(v) <= 300 else f"<{len(v)} chars>"
    if isinstance(v, (list, tuple, dict)):
        return f"<{type(v).__name__} of {len(v)}>"
    return type(v).__name__


def _brief(io) -> dict:
    """Keeps traces small: embeddings, filing text and chunk lists become their sizes.
    LangSmith passes inputs as a dict but outputs as the raw return value."""
    if not isinstance(io, dict):
        return {"output": _short(io)}
    return {k: _short(v) for k, v in io.items() if k != "self"}


def step(name: str, run_type: str = "tool"):
    """Times a function as a pipeline step and traces it in LangSmith (no-op unless LANGSMITH_TRACING=true)."""
    def deco(fn):
        traced = traceable(run_type=run_type, name=name, process_inputs=_brief, process_outputs=_brief)(fn)

        @wraps(fn)
        def wrapper(*a, **kw):
            with span(name):
                return traced(*a, **kw)
        return wrapper
    return deco


def request_trace(name: str, ticker: str, **inputs):
    """One LangSmith root per request so every step nests under it. Filter in the UI by tag (analyze/chat,
    the ticker) or metadata env (prod on Render, local otherwise). Call .end(outputs=...) on the yielded run."""
    t = ticker.strip().upper()
    return trace(name, "chain", inputs={"ticker": t, **inputs}, tags=[name, t],
                 metadata={"ticker": t, "env": "prod" if os.getenv("RENDER") else "local"})


def pmap(fn, items, workers: int = 4) -> list:
    """Thread-pool map that keeps the request's telemetry context (plain pools don't copy contextvars).
    One context copy per item: a Context can't be entered by two threads at once."""
    items = list(items)
    if not items:
        return []
    jobs = [(copy_context(), x) for x in items]
    with ThreadPoolExecutor(min(workers, len(items))) as pool:
        return list(pool.map(lambda j: j[0].run(fn, j[1]), jobs))


def summary(run: Run | None = None) -> dict:
    """Compact (~2 KB) per-request report: node and step latency, LLM calls, tokens and cost."""
    run = run or _run.get()
    if not run:
        return {}
    steps: dict[str, dict] = {}
    node_steps: dict[str, dict[str, dict]] = {}
    for name, ms, node in run.steps:
        for s in (steps.setdefault(name, {"count": 0, "ms": 0.0}),
                  node_steps.setdefault(node, {}).setdefault(name, {"count": 0, "ms": 0.0})):
            s["count"] += 1
            s["ms"] += ms
    llm = [dict(c, ms=round(c["ms"]), cost=round(c["cost"], 6)) for c in run.llm]
    return {
        "total_ms": round((time.perf_counter() - run.t0) * 1000),
        "nodes": {k: round(v) for k, v in run.nodes.items()},
        "node_start_ms": {k: round(v) for k, v in run.node_start.items()},
        "steps": {k: {"count": v["count"], "ms": round(v["ms"])} for k, v in steps.items()},
        # same steps split by the agent that ran them ("api" = before the graph), for per-agent breakdowns
        "node_steps": {n: {k: {"count": v["count"], "ms": round(v["ms"])} for k, v in d.items()}
                       for n, d in node_steps.items()},
        "llm": llm,
        "tokens": {
            "input": sum(c["input"] for c in llm),
            "cached": sum(c["cached"] for c in llm),
            "output": sum(c["output"] for c in llm),
        },
        "cost_usd": round(sum(c["cost"] for c in llm), 6),
        "fallbacks": sum(1 for c in llm if c["fallback"]),
        "rate_limit_wait_ms": sum(c["wait_ms"] for c in llm),
    }

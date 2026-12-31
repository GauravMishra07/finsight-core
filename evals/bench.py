# evals/bench.py
"""Before/after latency and cost benchmark, built on the per-request telemetry (config/telemetry.py).

python -m evals.bench --arm before [--tickers MSFT,AAPL] [--runs 2] [--gap 60]   # memos
python -m evals.bench --arm before --chat [--per-ticker 4]                       # copilot questions
python -m evals.bench --summarize                                                # -> finsight-web/public/bench/summary.json

Resumable: rows already in evals/.cache/bench-<arm>.jsonl are skipped, so a run can be spread over days to stay
within Groq's free 200k tokens/day. Run 0 per ticker clears the in-process caches (cold), run 1+ reuses them (warm).
Chat uses the cached eval pipeline states (evals/.cache/<T>.json), so both arms answer identical inputs.
"""
import argparse
import json
import math
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

CACHE = ROOT / "evals" / ".cache"
OUT = ROOT / "finsight-web" / "public" / "bench" / "summary.json"
TICKERS = "MSFT,AAPL,NVDA,TSLA,KO,JPM"
FREE_TPD = 200_000  # Groq free tier tokens/day for the default model; cached input doesn't count


def _sha() -> str:
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def _rows(arm: str) -> list[dict]:
    path = CACHE / f"bench-{arm}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line] if path.exists() else []


def _append(arm: str, row: dict):
    CACHE.mkdir(parents=True, exist_ok=True)
    with (CACHE / f"bench-{arm}.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def run_memos(arm, tickers, runs, gap):
    import api
    from fastapi import HTTPException
    from src.agents import macro_reviewer, risk_analyst

    done = {(r["ticker"], r["run"]) for r in _rows(arm) if r["kind"] == "memo"}
    for i in range(runs):  # all cold runs first, so run 1 of a ticker is warm in this process
        for t in tickers:
            if (t, i) in done:
                continue
            if hasattr(api, "_report_cache"):  # time the pipeline, not a cache hit (absent on the baseline tag)
                api._report_cache.clear()
            if i == 0:
                risk_analyst._cache.clear()
                macro_reviewer._name_cache.clear()
            print(f"[{arm}] memo {t} run {i} ({'cold' if i == 0 else 'warm'})...", flush=True)
            row = {"kind": "memo", "ticker": t, "run": i, "sha": _sha(), "ts": datetime.now(timezone.utc).isoformat()}
            try:
                state = api.generate_memo(api.AnalyzeRequest(ticker=t), user={"id": None})
                row.update(ok=True, telemetry=state["telemetry"], errors=len(state.get("errors") or []))
            except HTTPException as e:
                row.update(ok=False, error=str(e.detail)[:300])
            _append(arm, row)
            print(f"  -> {row.get('telemetry', {}).get('total_ms', 'FAILED')} ms", flush=True)
            time.sleep(gap)  # let Groq's per-minute token window reset so runs don't rate-limit each other


def run_chat(arm, per_ticker):
    import api
    from config import telemetry

    golden = json.loads((ROOT / "evals" / "golden.json").read_text(encoding="utf-8"))
    done = {r["qid"] for r in _rows(arm) if r["kind"] == "chat"}
    for g in golden:
        t = g["ticker"]
        state = json.loads((CACHE / f"{t}.json").read_text(encoding="utf-8"))
        for q in g["questions"][:per_ticker]:
            qid = f"{t}:{q['id']}"
            if qid in done:
                continue
            req = api.ChatRequest(ticker=t, tenant_id=state["tenant_id"], user_query=q["question"], chat_history=[],
                                  memo_text=state["final_memo"], financial_metrics=state["financial_metrics"],
                                  competitors=state.get("competitors") or [])
            run = telemetry.start_run()
            api.answer_question(req)
            _append(arm, {"kind": "chat", "qid": qid, "ticker": t, "sha": _sha(),
                          "ts": datetime.now(timezone.utc).isoformat(), "ok": True, "telemetry": telemetry.summary(run)})
            print(f"[{arm}] chat {qid} -> {telemetry.summary(run)['total_ms']} ms", flush=True)
            time.sleep(5)


def pct(xs, p):
    """Nearest-rank percentile: with small n, p95 is an observed value (the max when n < 20), never interpolated."""
    xs = sorted(xs)
    return xs[max(0, math.ceil(p / 100 * len(xs)) - 1)] if xs else None


def _dist(xs):
    return {"n": len(xs), "p50": pct(xs, 50), "p95": pct(xs, 95), "max": max(xs) if xs else None,
            "mean": round(statistics.fmean(xs)) if xs else None}


def _arm_summary(rows):
    out = {}
    for kind in ("memo", "chat"):
        ok = [r for r in rows if r["kind"] == kind and r["ok"]]
        if not ok:
            continue
        tel = [r["telemetry"] for r in ok]
        billable = [t["tokens"]["input"] - t["tokens"]["cached"] + t["tokens"]["output"] for t in tel]
        s = {
            "n": len(ok), "failed": sum(1 for r in rows if r["kind"] == kind and not r["ok"]),
            "dates": sorted({r["ts"][:10] for r in ok}), "shas": sorted({r["sha"] for r in ok}),
            "latency_ms": _dist([t["total_ms"] for t in tel]),
            "cost_usd": {"mean": statistics.fmean(t["cost_usd"] for t in tel), "p95": pct([t["cost_usd"] for t in tel], 95)},
            "tokens": {k: round(statistics.fmean(t["tokens"][k] for t in tel)) for k in ("input", "cached", "output")},
            "fallback_rate": sum(1 for t in tel if t["fallbacks"]) / len(tel),
            "rate_limit_wait_share": sum(t["rate_limit_wait_ms"] for t in tel) / max(1, sum(t["total_ms"] for t in tel)),
            "per_day_on_free_quota": int(FREE_TPD / statistics.fmean(billable)) if statistics.fmean(billable) else None,
            "steps_ms": {k: _dist([t["steps"][k]["ms"] for t in tel if k in t["steps"]])
                         for k in sorted({k for t in tel for k in t["steps"]})},
        }
        if kind == "memo":
            # one small row per memo so the site can list them and show averages that add up
            s["memos"] = [{"ticker": r["ticker"], "run": r["run"], "total_ms": r["telemetry"]["total_ms"],
                           "nodes": r["telemetry"]["nodes"], "new_filing": "chunk" in r["telemetry"]["steps"]}
                          for r in ok]
            s["nodes_ms"] = {k: _dist([t["nodes"][k] for t in tel if k in t["nodes"]])
                             for k in ("extractor", "risk_analyst", "macro_reviewer", "underwriter")}
            s["cost_by_node"] = {k: statistics.fmean(sum(c["cost"] for c in t["llm"] if c["node"] == k) for t in tel)
                                 for k in ("risk_analyst", "macro_reviewer", "underwriter")}
            for label, run_ids in (("cold", {0}), ("warm", None)):
                sub = [r["telemetry"]["total_ms"] for r in ok if (r["run"] in run_ids if run_ids else r["run"] > 0)]
                s[f"latency_ms_{label}"] = _dist(sub)
        out[kind] = s
    return out


def summarize():
    arms = {arm: _arm_summary(_rows(arm)) for arm in ("before", "after")}
    headline = {}
    b, a = arms["before"].get("memo"), arms["after"].get("memo")
    if b and a:
        headline = {
            "cost_per_memo_change": a["cost_usd"]["mean"] / b["cost_usd"]["mean"] - 1,
            "p95_latency_change": a["latency_ms"]["p95"] / b["latency_ms"]["p95"] - 1,
            "p50_latency_change": a["latency_ms"]["p50"] / b["latency_ms"]["p50"] - 1,
        }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"generated": datetime.now(timezone.utc).isoformat(), "free_tpd": FREE_TPD,
                               "headline": headline, "arms": arms}, indent=1), encoding="utf-8")
    for arm, s in arms.items():
        m = s.get("memo")
        if m:
            print(f"{arm:6} memos n={m['n']}  p50={m['latency_ms']['p50']} ms  p95={m['latency_ms']['p95']} ms  "
                  f"cost=${m['cost_usd']['mean']:.5f}  tokens={m['tokens']}  fallback={m['fallback_rate']:.0%}  "
                  f"~{m['per_day_on_free_quota']}/day free")
    if headline:
        print({k: f"{v:+.0%}" for k, v in headline.items()})
    print(f"wrote {OUT.relative_to(ROOT)}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--arm", choices=["before", "after"])
    p.add_argument("--tickers", default=TICKERS)
    p.add_argument("--runs", type=int, default=2)
    p.add_argument("--gap", type=int, default=60, help="seconds between memos")
    p.add_argument("--chat", action="store_true")
    p.add_argument("--per-ticker", type=int, default=4)
    p.add_argument("--summarize", action="store_true")
    a = p.parse_args()
    if a.summarize:
        return summarize()
    if not a.arm:
        p.error("--arm is required unless --summarize")
    if a.chat:
        run_chat(a.arm, a.per_ticker)
    else:
        run_memos(a.arm, [t.strip().upper() for t in a.tickers.split(",")], a.runs, a.gap)


if __name__ == "__main__":
    main()

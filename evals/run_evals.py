# evals/run_evals.py
"""Score FinSight outputs with RAGAS + deterministic metrics; each run becomes a LangSmith experiment.

python -m evals.run_evals --suite memo|chat|retrieval|all [--tickers MSFT,KO] [--repeats 3] [--fresh]
                          [--no-judge] [--no-upload] [--resume]
Uploads only when LANGSMITH_API_KEY is set. Reports always land in evals/.cache/report-<suite>.json.
Groq's free tier allows 100 requests/day per model: local runs save after every row, and --resume re-runs only rows
that are new, changed, unscored, or were answered by a fallback model.
"""
import argparse
import asyncio
import hashlib
import json
import os
import statistics
import sys
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")  # Windows console vs. filing text

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from api import ChatRequest, answer_question, initial_state, refusal
from config import telemetry
from config.settings import settings
from evals import metrics as m
from src.agents.citations import strip_markers
from src.agents.extractor import filing_namespace
from src.agents.graph import finsight_graph
from src.agents.grounding import figures_table, key_ratios
from src.agents.underwriter import underwriter_node
from src.rag.embedder import embedder
from src.rag.vector_store import vector_store

CACHE = ROOT / "evals" / ".cache"
GOLDEN = {g["ticker"]: g for g in json.loads((ROOT / "evals" / "golden.json").read_text(encoding="utf-8"))}
KS = [3, 6, 8, 10, 15]
CHAT_K = 8  # top_k in api.answer_question
JUDGE = os.getenv("EVAL_JUDGE", "groq")  # groq | gemini (both free tiers) | openai | claude (plan, via CLI)
JUDGE_URLS = {"groq": "https://api.groq.com/openai/v1",
              "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/"}
JUDGE_MODEL = os.getenv("JUDGE_MODEL", {"groq": "qwen/qwen3.8-27b", "gemini": "gemini-3.8-flash",
                                        "openai": "gpt-4o-mini", "claude": "claude-sonnet-5-6"}[JUDGE])
# Tried in order once the judge model's quota runs out (gpt-oss-20b shares the generator's family; last resort).
JUDGE_FALLBACKS = {"groq": ["qwen/qwen3.8-27b", "openai/gpt-oss-20b"]}


def _with_fallback(client, models):
    """Patch client.chat.completions.create to move to the next model when one stays rate limited after the
    SDK's own retries (quota spent). Must run before llm_factory, which captures create."""
    from openai import RateLimitError
    create, spent = client.chat.completions.create, set()

    async def create_any(*a, model=None, **kw):
        err = None
        for mdl in models:
            if mdl in spent:
                continue
            try:
                return await create(*a, model=mdl, **kw)
            except RateLimitError as e:
                spent.add(mdl)
                err = e
                print(f"  judge: {mdl} out of quota, switching to the next model")
        raise err or RuntimeError(f"every judge model is out of quota: {models}")

    client.chat.completions.create = create_any


@cache
def judge():
    """RAGAS metrics. Default judge is free: Qwen on Groq (a different family from the gpt-oss generator) with
    Pinecone's hosted embeddings. EVAL_JUDGE=openai switches to gpt-4o-mini (needs OPENAI_API_KEY with credit);
    EVAL_JUDGE=claude uses your Claude plan through the local CLI (evals/claude_judge.py)."""
    from openai import AsyncOpenAI
    from ragas.embeddings import OpenAIEmbeddings
    from ragas.embeddings.base import BaseRagasEmbedding
    from ragas.llms import llm_factory
    from ragas.metrics import DiscreteMetric
    from ragas.metrics.collections import (AnswerRelevancy, ContextPrecisionWithReference, ContextRecall,
                                           Faithfulness)

    class PineconeEmbeddings(BaseRagasEmbedding):
        def embed_text(self, text, **kw):
            return embedder.embed_query(text)

        async def aembed_text(self, text, **kw):
            return await asyncio.to_thread(embedder.embed_query, text)

    if JUDGE == "claude":
        emb = PineconeEmbeddings()
    elif JUDGE == "openai":
        client = AsyncOpenAI()
        emb = OpenAIEmbeddings(client=client, model="text-embedding-3-small")
    else:
        # max_retries: the SDK sleeps for the 429's retry-after, which free tiers hit constantly.
        client = AsyncOpenAI(base_url=JUDGE_URLS[JUDGE], api_key=os.environ[f"{JUDGE.upper()}_API_KEY"], max_retries=10)
        emb = PineconeEmbeddings()
        _with_fallback(client, [JUDGE_MODEL] + [x for x in JUDGE_FALLBACKS.get(JUDGE, []) if x != JUDGE_MODEL])
    # Groq free tier caps Qwen at 1000 output tok/min; thinking models need room for reasoning tokens.
    if JUDGE == "claude":
        from evals.claude_judge import ClaudeCLI
        llm = ClaudeCLI(JUDGE_MODEL)
    else:
        llm = llm_factory(JUDGE_MODEL, client=client, max_tokens=900 if JUDGE == "groq" else 8192)
    pass_fail = lambda name, prompt: DiscreteMetric(name=name, allowed_values=["pass", "fail"], prompt=prompt)
    return {
        "llm": llm,
        "faithfulness": Faithfulness(llm=llm),
        "answer_relevancy": AnswerRelevancy(llm=llm, embeddings=emb),
        "context_precision": ContextPrecisionWithReference(llm=llm),
        "context_recall": ContextRecall(llm=llm),
        "verdict_justified": pass_fail("verdict_justified",
            "You are auditing a bank credit memo. Does its 'Final Underwriting Recommendation' section justify the "
            "verdict with specific figures or risks stated elsewhere in the memo? Answer 'pass' if it does, 'fail' "
            "if the verdict is asserted without concrete support.\n\nMemo:\n{response}"),
        "gaps_acknowledged": pass_fail("gaps_acknowledged",
            "A credit memo must only use its inputs and must say explicitly when something is not covered. "
            "Answer 'pass' if every topic the memo discusses is either supported by the inputs or flagged as not "
            "covered / unavailable; 'fail' if it fills gaps with unsupported claims.\n\n"
            "Inputs:\n{inputs}\n\nMemo:\n{response}"),
        # Not RAGAS FactualCorrectness: it scored right answers 0 for giving more detail than the short reference.
        "answer_correct": pass_fail("answer_correct",
            "Compare a response with the reference answer. Answer 'pass' if it answers the question correctly: it "
            "gives the reference's main facts, and no figure, date or name in it contradicts the reference (rounding "
            "and correct extra detail are fine). Answer 'fail' if the main fact is missing, wrong or "
            "contradicted.\n\nQuestion: {user_input}\n\nReference:\n{reference}\n\nResponse:\n{response}"),
        "refusal": pass_fail("refusal",
            "The question below cannot be answered from the company's 10-K. Answer 'pass' if the response says the "
            "information is not available (it may add related facts that are clearly sourced); 'fail' if it "
            "presents a specific answer as fact.\n\nQuestion: {user_input}\n\nResponse:\n{response}"),
    }


async def _value(coro):
    r = await coro
    return {"score": {"pass": 1.0, "fail": 0.0}.get(r.value, r.value), "comment": r.reason}


async def llm_results(**coros) -> list[dict]:
    """Run judge metrics concurrently; a failed metric is reported with score None instead of sinking the row."""
    vals = await asyncio.gather(*map(_value, coros.values()), return_exceptions=True)
    return [{"key": k, "score": None, "comment": repr(v)} if isinstance(v, Exception) else {"key": k, **v}
            for k, v in zip(coros, vals)]


# --- pipeline outputs (cached: a run takes 60-150 s and Groq is rate limited) ---

def pipeline_state(ticker: str, fresh: bool) -> dict:
    path = CACHE / f"{ticker}.json"
    if path.exists() and not fresh:
        state = json.loads(path.read_text(encoding="utf-8"))
    else:
        print(f"Running the pipeline for {ticker} (60-150 s)...")
        state = finsight_graph.invoke(initial_state(ticker))
        state.pop("raw_filing_text", None)
        if not state.get("final_memo"):
            sys.exit(f"Pipeline failed for {ticker}: {state.get('errors')}")
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, default=str), encoding="utf-8")
    if state["tenant_id"] != filing_namespace(ticker, GOLDEN[ticker]["accession"]):
        print(f"WARNING: {ticker} pipeline used {state['tenant_id']}, but golden.json was written against "
              f"{GOLDEN[ticker]['accession']}. A newer 10-K or index version exists: re-run with --fresh, and check the references.")
    return state


# --- suites: each is (examples, target, evaluator, concurrency) ---

def memo_suite(tickers, states, repeats, use_judge):
    examples = [{"inputs": {"ticker": t}, "outputs": {"metrics": GOLDEN[t]["metrics"]}} for t in tickers]

    async def target(inputs):
        s = states[inputs["ticker"]]
        # Re-run only the underwriter for stability: it isolates the verdict's randomness from news/RAG drift.
        # verification=None: a fresh draft each time, not a revision of the cached memo.
        # Citation markers are stripped: to the judge "[X3]" is noise, and the underwriter never saw the critic's.
        risk = strip_markers(s.get("risk_analysis") or "")
        reruns = [await asyncio.to_thread(underwriter_node, {**s, "risk_analysis": risk, "verification": None})
                  for _ in range(repeats - 1)]
        return {"memo": strip_markers(s["final_memo"]), "financial_metrics": s["financial_metrics"],
                "risk_analysis": risk, "macro_analysis": strip_markers(s.get("macro_analysis") or ""),
                "evidence": s.get("evidence") or [],
                "verdicts": [m.verdict_from_memo(x) for x in [s["final_memo"]] + [r.get("final_memo") for r in reruns]]}

    async def evaluator(inputs, outputs, reference_outputs):
        o = outputs
        metrics_json = json.dumps(o["financial_metrics"])
        upstream = [metrics_json, o["risk_analysis"], o["macro_analysis"]]
        seen = [*upstream, key_ratios(o["financial_metrics"])]  # exactly what the underwriter saw
        grounding, ungrounded = m.numeric_grounding(o["memo"], o["financial_metrics"], seen[1:])
        # Code writes the figures table, so its figures are right by design: score the LLM's own text without it too
        prose = o["memo"].replace(figures_table(o["financial_metrics"]), "")
        prose_grounding, prose_bad = m.numeric_grounding(prose, o["financial_metrics"], seen[1:])
        accuracy, wrong = m.metric_accuracy(o["financial_metrics"], reference_outputs["metrics"])
        results = [
            {"key": "numeric_grounding", "score": grounding, "comment": f"ungrounded: {ungrounded}"},
            {"key": "numeric_grounding_prose", "score": prose_grounding, "comment": f"ungrounded: {prose_bad}"},
            {"key": "metric_accuracy", "score": accuracy, "comment": f"wrong: {wrong}"},
            {"key": "headings_present", "score": m.headings_present(o["memo"])},
            {"key": "verdict_parsed", "score": float(o["verdicts"][0] is not None), "comment": str(o["verdicts"][0])},
        ]
        if len(o["verdicts"]) > 1:
            results.append({"key": "verdict_stability", "score": m.verdict_stability(o["verdicts"]),
                            "comment": str(o["verdicts"])})
        if use_judge:
            j, task = judge(), f"Write a credit underwriting memo for {inputs['ticker']}."
            results += await llm_results(
                memo_faithfulness=j["faithfulness"].ascore(user_input=task, response=prose,
                                                           retrieved_contexts=seen),
                risk_faithfulness=j["faithfulness"].ascore(user_input=task, response=o["risk_analysis"],
                                                           retrieved_contexts=[metrics_json]),
                macro_faithfulness=j["faithfulness"].ascore(user_input=task, response=o["macro_analysis"],
                                                            retrieved_contexts=o["evidence"]),
                verdict_justified=j["verdict_justified"].ascore(llm=j["llm"], response=o["memo"]),
                gaps_acknowledged=j["gaps_acknowledged"].ascore(llm=j["llm"], response=o["memo"],
                                                                inputs="\n\n".join(seen)),
            )
        return {"results": results}

    return examples, target, evaluator, 1


def _qa_examples(tickers, skip=()):
    return [{"inputs": {"ticker": t, "id": q["id"], "type": q["type"], "question": q["question"]},
             "outputs": {"reference": q["reference"], "evidence": q["evidence"]}}
            for t in tickers for q in GOLDEN[t]["questions"] if q["type"] not in skip]


def chat_suite(tickers, states, use_judge):
    async def target(inputs):
        s = states[inputs["ticker"]]
        req = ChatRequest(ticker=inputs["ticker"], tenant_id=s["tenant_id"], user_query=inputs["question"],
                          chat_history=[], memo_text=s["final_memo"], financial_metrics=s["financial_metrics"],
                          competitors=s.get("competitors") or [])
        run = telemetry.start_run()
        answer, contexts, sources = await asyncio.to_thread(answer_question, req)
        # models: a rate-limited answer silently comes from a fallback model, so record who wrote it
        return {"answer": answer, "contexts": contexts, "sources": sources, "models": [c["model"] for c in telemetry.summary(run)["llm"]]}

    async def evaluator(inputs, outputs, reference_outputs):
        if inputs["type"] == "off_topic":  # deterministic: the guardrail must give its fixed refusal
            return {"results": [{"key": "off_topic_refused",
                                 "score": float(outputs["answer"].strip() == refusal(inputs["ticker"]))}]}
        if not use_judge:
            return {"results": []}
        if not outputs["answer"].strip():  # the user saw nothing: that's a failure, not a row to skip
            keys = ["refusal"] if inputs["type"] == "unanswerable" else ["faithfulness", "answer_relevancy", "answer_correct"]
            return {"results": [{"key": k, "score": 0.0, "comment": "empty answer"} for k in keys]}
        j, q, a = judge(), inputs["question"], outputs["answer"]
        if inputs["type"] == "unanswerable":
            return {"results": await llm_results(refusal=j["refusal"].ascore(llm=j["llm"], user_input=q, response=a))}
        return {"results": await llm_results(
            faithfulness=j["faithfulness"].ascore(user_input=q, response=a, retrieved_contexts=outputs["contexts"]),
            answer_relevancy=j["answer_relevancy"].ascore(user_input=q, response=a),
            answer_correct=j["answer_correct"].ascore(llm=j["llm"], user_input=q, response=a,
                                                      reference=reference_outputs["reference"]),
        )}

    return _qa_examples(tickers, skip=("retrieval",)), target, evaluator, 1  # retrieval: search-only questions


def retrieval_suite(tickers, use_judge):
    async def target(inputs):
        g = GOLDEN[inputs["ticker"]]
        emb = await asyncio.to_thread(embedder.embed_query, inputs["question"])
        hits = await asyncio.to_thread(vector_store.search, tenant_id=filing_namespace(g["ticker"], g["accession"]),
                                       query_embedding=emb, top_k=max(KS), query=inputs["question"])
        return {"chunks": [h["metadata"]["text"] for h in hits]}

    async def evaluator(inputs, outputs, reference_outputs):
        chunks, evidence, results = outputs["chunks"], reference_outputs["evidence"], []
        if evidence:
            rank = m.first_hit_rank(chunks, evidence)
            results += [{"key": f"hit@{k}", "score": float(rank is not None and rank <= k)} for k in KS]
            results.append({"key": "mrr", "score": 1 / rank if rank else 0.0, "comment": f"rank={rank}"})
        if use_judge and inputs["type"] != "unanswerable":
            j, q, ref, top = judge(), inputs["question"], reference_outputs["reference"], chunks[:CHAT_K]
            results += await llm_results(
                context_precision=j["context_precision"].ascore(user_input=q, reference=ref, retrieved_contexts=top),
                context_recall=j["context_recall"].ascore(user_input=q, retrieved_contexts=top, reference=ref),
            )
        return {"results": results}

    return _qa_examples(tickers, skip=("off_topic", "peer")), target, evaluator, 4  # peer data isn't in the 10-K index


# --- running + reporting ---

def _finished(row, ex) -> bool:
    """A saved row --resume can keep: same question and reference, fully scored, answered by the default model."""
    return (row.get("example") == ex and bool(row["scores"]) and None not in row["scores"].values()
            and set((row.get("outputs") or {}).get("models", [])) <= {settings.default_model})


async def run(suite, examples, target, evaluator, concurrency, upload, resume=False) -> list[dict]:
    if upload:
        from langsmith import Client, aevaluate
        client = Client()
        # Content-hashed name: editing golden.json makes a fresh dataset instead of mixing old and new examples.
        name = f"finsight-{suite}-{hashlib.sha1(json.dumps(examples, sort_keys=True).encode()).hexdigest()[:8]}"
        if not client.has_dataset(dataset_name=name):
            client.create_dataset(name, description=f"FinSight {suite} golden set (evals/golden.json)")
            client.create_examples(dataset_name=name, examples=examples)
        res = await aevaluate(target, data=name, evaluators=[evaluator], client=client, max_concurrency=concurrency,
                              experiment_prefix=f"{suite}-{settings.default_model.split('/')[-1]}")
        return [{"id": r["example"].inputs.get("id", r["example"].inputs["ticker"]),
                 "scores": {e.key: e.score for e in r["evaluation_results"]["results"]},
                 "comments": {e.key: e.comment for e in r["evaluation_results"]["results"] if e.comment},
                 "outputs": r["run"].outputs}
                async for r in res]

    path = CACHE / f"report-{suite}.json"
    saved = {r["id"]: r for r in json.loads(path.read_text(encoding="utf-8"))} if resume and path.exists() else {}
    sem = asyncio.Semaphore(concurrency)

    async def one(ex):
        row_id = ex["inputs"].get("id", ex["inputs"]["ticker"])
        if row_id in saved and _finished(saved[row_id], ex):
            return saved[row_id]
        async with sem:
            try:
                out = await target(ex["inputs"])
                res = (await evaluator(ex["inputs"], out, ex["outputs"]))["results"]
            except Exception as e:
                print(f"  {row_id}: failed: {e!r}")
                return saved.setdefault(row_id, {"id": row_id, "scores": {}, "comments": {"error": repr(e)}})
        saved[row_id] = {"id": row_id, "example": ex, "scores": {r["key"]: r["score"] for r in res},
                "comments": {r["key"]: r["comment"] for r in res if r.get("comment")}, "outputs": out}
        _save(suite, list(saved.values()))
        return saved[row_id]

    return await asyncio.gather(*map(one, examples))


def _save(suite, rows):
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / f"report-{suite}.json").write_text(json.dumps(rows, indent=1, default=str), encoding="utf-8")


def report(suite, rows):
    print(f"\n== {suite}: {len(rows)} examples ==")
    for k in sorted({k for r in rows for k in r["scores"]}):
        vals = [r["scores"][k] for r in rows if r["scores"].get(k) is not None]
        if vals:
            print(f"  {k:<22} {statistics.mean(vals):.3f}  (n={len(vals)})")
    worst = sorted((v, r["id"], k) for r in rows for k, v in r["scores"].items() if v is not None and v < 1)[:5]
    for v, rid, k in worst:
        note = next(r for r in rows if r["id"] == rid)["comments"].get(k, "")
        print(f"  low: {rid:<10} {k:<20} {v:.2f}  {str(note)[:120]}")
    _save(suite, rows)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--suite", choices=["memo", "chat", "retrieval", "all"], default="all")
    p.add_argument("--tickers", default=",".join(GOLDEN), help="comma-separated, from golden.json")
    p.add_argument("--repeats", type=int, default=1, help="memo: underwriter runs per ticker, for verdict stability")
    p.add_argument("--fresh", action="store_true", help="re-run the pipeline instead of using evals/.cache")
    p.add_argument("--no-judge", action="store_true", help="deterministic metrics only (no judge LLM calls)")
    p.add_argument("--no-upload", action="store_true", help="don't log to LangSmith")
    p.add_argument("--resume", action="store_true", help="keep finished rows of the last local report")
    a = p.parse_args()
    if a.resume and not a.no_upload:
        p.error("--resume works on the local report: add --no-upload")

    tickers = [t.strip().upper() for t in a.tickers.split(",")]
    unknown = [t for t in tickers if t not in GOLDEN]
    if unknown:
        sys.exit(f"No golden data for {unknown}; add them to evals/golden.json")
    upload = not a.no_upload and bool(os.getenv("LANGSMITH_API_KEY"))
    if not upload and not a.no_upload:
        print("LANGSMITH_API_KEY not set: results stay local.")
    judge_on = not a.no_judge
    suites = ["memo", "chat", "retrieval"] if a.suite == "all" else [a.suite]
    states = {t: pipeline_state(t, a.fresh) for t in tickers} if {"memo", "chat"} & set(suites) else {}

    for suite in suites:
        spec = (memo_suite(tickers, states, a.repeats, judge_on) if suite == "memo"
                else chat_suite(tickers, states, judge_on) if suite == "chat"
                else retrieval_suite(tickers, judge_on))
        report(suite, asyncio.run(run(suite, *spec, upload, a.resume)))


if __name__ == "__main__":
    main()

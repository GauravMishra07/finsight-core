# evals/metrics.py
"""Deterministic (no LLM) metrics for FinSight outputs."""
import re

# Shared with the runtime critic; re-exported so the eval code keeps importing from here.
from src.agents.grounding import (HEADINGS, _metric_values, dollar_amounts, headings_present,  # noqa: F401
                                  numeric_grounding, percents, verdict_from_memo)


def metric_accuracy(financial_metrics: dict, golden: dict) -> tuple[float, list[str]]:
    """Share of golden metrics whose latest extracted value is within 0.5%. Returns (score, wrong labels)."""
    series = _metric_values(financial_metrics)
    wrong = [k for k, v in golden.items() if k not in series or abs(series[k][-1] - v) > 0.005 * abs(v)]
    return 1 - len(wrong) / len(golden), wrong


def verdict_stability(verdicts: list[str | None]) -> float:
    """Share of runs that agree with the most common verdict."""
    return max(verdicts.count(v) for v in set(verdicts)) / len(verdicts)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).lower()


def first_hit_rank(chunks: list[str], evidence: str) -> int | None:
    """1-based rank of the first retrieved chunk containing the evidence phrase (whitespace/case-insensitive)."""
    e = _norm(evidence)
    return next((i for i, c in enumerate(chunks, 1) if e in _norm(c)), None)

# src/rag/hybrid.py
"""Keyword half of the filing search: BM25 over the vector search's candidates, merged by reciprocal rank fusion."""
import math
import re
from collections import Counter

RRF_K = 60  # standard RRF constant: damps the gap between neighbouring ranks


def _tokens(text: str) -> list[str]:
    """Lowercase words with plurals folded, so 'dividends' matches 'dividend'."""
    return [re.sub(r"ies$", "y", re.sub(r"(?<=[a-z]{3})(?<!ie)s$", "", w)) for w in re.findall(r"[a-z0-9]+", text.lower())]


_STOP = set(_tokens("a an and any are as at be by did do does for from has have how in is it its many much of on or s "
                    "that the this to was were what when which who with company"))


def hybrid_order(query: str, texts: list[str]) -> list[int]:
    """Indexes of texts (given in vector-rank order), best first by vector rank and BM25 rank combined."""
    # shortcut: BM25 only sees the vector top N, so a chunk vector search ranks below that is lost; add a sparse index
    # if evals show such misses.
    docs = [Counter(_tokens(t)) for t in texts]
    lengths = [sum(d.values()) for d in docs]
    avg = sum(lengths) / len(docs) if any(lengths) else 1
    scores = [0.0] * len(docs)
    for word in set(_tokens(query)) - _STOP:
        n = sum(word in d for d in docs)
        idf = math.log(1 + (len(docs) - n + 0.5) / (n + 0.5))
        for i, d in enumerate(docs):
            if d[word]:
                scores[i] += idf * d[word] * 2.2 / (d[word] + 1.2 * (0.25 + 0.75 * lengths[i] / avg))
    # Stable sorts: equal scores keep the vector order
    by_keyword = sorted(range(len(docs)), key=lambda i: -scores[i])
    keyword_rank = {i: r for r, i in enumerate(by_keyword)}
    return sorted(range(len(docs)), key=lambda i: -(1 / (RRF_K + i) + 1 / (RRF_K + keyword_rank[i])))

# tests/test_hybrid.py: offline, the keyword + vector ranking of filing chunks.
# Run: .venv/Scripts/python -m tests.test_hybrid
from src.rag.hybrid import _tokens, hybrid_order

FILLER = [f"General discussion of vehicle production and market risk, part {i}." for i in range(20)]


def test_exact_term_rises():
    # Real miss: vector search ranked this chunk 35th. Here it starts last of 21 and must reach the top half
    # (worst case: the fillers tie on keywords, so they keep their vector order in both rankings).
    order = hybrid_order("What is Lucid's accumulated deficit?", FILLER + ["Our accumulated deficit was $15.6 billion."])
    assert order.index(20) < 10, order


def test_plurals_match():
    assert _tokens("dividends liabilities") == _tokens("dividend liability")
    assert hybrid_order("Does it pay a dividend?", FILLER + ["We suspended dividends in 2020."]).index(20) < 10


def test_no_keyword_overlap_keeps_vector_order():
    assert hybrid_order("zebra", FILLER) == list(range(20))
    assert hybrid_order("what is the", FILLER) == list(range(20))  # stopwords only


def test_empty():
    assert hybrid_order("anything", []) == []
    assert hybrid_order("anything", ["", ""]) == [0, 1]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

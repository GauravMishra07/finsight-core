# tests/test_competitors.py
import sys
import os

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.agents import macro_reviewer as mr


def test_competitors_normalises_llm_output():
    real, mr.peer_metrics = mr.peer_metrics, lambda t, fresh=False: ("WALT DISNEY CO", {"Revenue": {"history": [1]}}) if t == "DIS" else None
    try:
        _check()
    finally:
        mr.peer_metrics = real


def _check():
    rows = mr._competitors([
        {"name": "Walt Disney", "ticker": " dis ", "threat": "high", "overlap": "Streaming", "note": "Disney+."},
        {"name": "Private Co", "ticker": None, "threat": "weird", "note": "x"},
        "Just a string",
        {"bad": 1},
    ])
    assert [r["name"] for r in rows] == ["Walt Disney", "Private Co", "Just a string"]
    assert rows[0]["ticker"] == "DIS" and rows[0]["threat"] == "High" and rows[0]["sec_name"] == "WALT DISNEY CO"
    assert rows[1]["threat"] is None and "metrics" not in rows[1]
    assert mr._competitors("not a list") == []


def test_competitor_text_is_markdown_bullets():
    text = mr._competitor_text([{"name": "A", "ticker": "AA", "threat": "Low", "overlap": "Ads", "note": "n"}])
    assert text == "- **A** (AA) — Low threat — Ads: n"
    assert mr._competitor_text([]) == "No competitor data found."


def test_peer_metrics_cached_and_rerun_refetches():
    from types import SimpleNamespace
    from src.agents import risk_analyst as ra
    fetches = []
    stubs = {"_xbrl_metrics": lambda cik: fetches.append(cik) or {"Revenue": {"value": "$1", "history": [1]}},
             "_market_cap": lambda cik, sym: {"value": "$9"}}
    saved = {k: getattr(ra, k) for k in stubs}
    real_lookup = ra.edgar_client.lookup_ticker
    ra.edgar_client.lookup_ticker = lambda t: SimpleNamespace(cik=42, name="PEER CO")
    for k, v in stubs.items():
        setattr(ra, k, v)
    ra._cache.clear()
    try:
        assert ra.peer_metrics("PEER")[1]["Market Cap"] == {"value": "$9"}
        ra.peer_metrics("PEER")
        assert fetches == [42]  # second run served from the cache
        ra.peer_metrics("PEER", fresh=True)
        assert fetches == [42, 42]  # Re-run went back to SEC
    finally:
        ra.edgar_client.lookup_ticker = real_lookup
        for k, v in saved.items():
            setattr(ra, k, v)
        ra._cache.clear()



def test_list_items_get_one_bullet():
    out = mr._as_text(["- a", "* b", "\u2022 c", "- - d", "e - f", "-5% margin"], None)
    assert out == "- a\n- b\n- c\n- d\n- e - f\n- -5% margin", out  # no "- - a" nested lists; signs kept


if __name__ == "__main__":
    test_competitors_normalises_llm_output()
    test_competitor_text_is_markdown_bullets()
    test_peer_metrics_cached_and_rerun_refetches()
    test_list_items_get_one_bullet()
    print("ok")

# tests/test_history.py
import sys
import os

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.agents.risk_analyst as ra
from src.agents.risk_analyst import _annual_series, _ebitda


def _row(end, val, filed, start=None, form="10-K", fp="FY"):
    return {"start": start or f"{int(end[:4]) - 1}{end[4:]}", "end": end, "val": val,
            "filed": filed, "form": form, "fp": fp}


def test_annual_series_filters_dedupes_and_caps():
    rows = [_row(f"{y}-06-30", y, f"{y}-08-01") for y in range(2015, 2024)]
    rows.append(_row("2023-06-30", 999, "2024-08-01"))                       # restated in a later 10-K
    rows.append(_row("2023-03-31", 5, "2023-05-01", start="2023-01-01"))     # stray quarter
    rows.append(_row("2022-12-31", 7, "2023-02-01", form="10-Q", fp="Q2"))   # not annual

    s = _annual_series(rows, is_flow=True)

    assert [x["fy"] for x in s] == ["2019", "2020", "2021", "2022", "2023"]
    assert s[-1]["val"] == 999


def test_balance_sheet_ignores_period_length():
    rows = [{"end": "2023-12-31", "val": 10, "filed": "2024-02-01", "form": "10-K", "fp": "FY"}]
    assert _annual_series(rows, is_flow=False) == [{"fy": "2023", "end": "2023-12-31", "val": 10}]


def test_ebitda_skips_stale_da_tag_and_matches_years():
    pts = lambda vals: [{"fy": str(y), "end": f"{y}-12-31", "val": v} for y, v in vals]
    series = {
        "OperatingIncomeLoss": pts([(2022, 100), (2023, 120)]),
        "DepreciationDepletionAndAmortization": pts([(2015, 9)]),        # stale: must be skipped
        "DepreciationAmortizationAndAccretionNet": pts([(2023, 30)]),    # covers only the latest year
    }
    real, ra._fetch_concept = ra._fetch_concept, lambda cik, tag, is_flow: series.get(tag, [])
    try:
        e = _ebitda(1)
    finally:
        ra._fetch_concept = real
    assert e["history"] == [{"fy": "2023", "end": "2023-12-31", "val": 150}]
    assert e["value"] == "$150"


def test_metrics_prefer_freshest_tag():
    pts = lambda vals: [{"fy": str(y), "end": f"{y}-12-31", "val": v} for y, v in vals]
    series = {
        "RevenueFromContractWithCustomerExcludingAssessedTax": pts([(2021, 10), (2022, 20)]),  # stale (NVDA)
        "Revenues": pts([(2025, 50), (2026, 90)]),
    }
    real, ra._fetch_concept = ra._fetch_concept, lambda cik, tag, is_flow: series.get(tag, [])
    try:
        m = ra._xbrl_metrics(1)
    finally:
        ra._fetch_concept = real
    assert m["Revenue"]["history"][-1]["fy"] == "2026"
    assert m["Revenue"]["value"] == "$90"


def test_missing_liabilities_are_derived_from_total_equity():
    pts = lambda vals: [{"fy": str(y), "end": f"{y}-12-31", "val": v} for y, v in vals]
    series = {
        "Assets": pts([(2023, 90), (2024, 100), (2025, 110)]),
        "Liabilities": pts([(2023, 61)]),  # tagged once, then dropped: the old value must not pass as the latest
        "StockholdersEquity": pts([(2023, 30), (2024, 32), (2025, 35)]),
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": pts([(2025, 38)]),  # KO: has minorities
    }
    real, ra._fetch_concept = ra._fetch_concept, lambda cik, tag, is_flow: series.get(tag, [])
    try:
        liab = ra._xbrl_metrics(1)["Total Liabilities"]
        series["Liabilities"] = pts([(2025, 70)])  # a current tag always wins, untouched
        tagged = ra._xbrl_metrics(1)["Total Liabilities"]
    finally:
        ra._fetch_concept = real
    assert [p["val"] for p in liab["history"]] == [61, 68, 72]
    assert liab["value"] == "$72" and "derived" in liab["source"]
    assert tagged["value"] == "$70" and "derived" not in tagged["source"]

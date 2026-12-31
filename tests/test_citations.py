# tests/test_citations.py: offline, source markers in memos and copilot answers.
# Run: .venv/Scripts/python -m tests.test_citations
from src.agents.citations import check_markers, cite_figures, label, strip_markers
from src.agents.macro_reviewer import _passages
from src.agents.risk_analyst import _debt

SRC = {"F1": {"title": "10-K passage", "text": "Other text here.\nWe rely on aircraft fuel suppliers and higher fuel prices would hurt margins."},
       "N1": {"title": "Shares slide", "text": "Shares slide (2026-12-01): Airline shares slide after weak bookings.", "url": "https://x.test/a"},
       "P1": {"title": "PepsiCo", "text": "PepsiCo PEP"}}


def test_fitting_markers_stay_with_a_verbatim_quote():
    text, cited = check_markers("Higher fuel prices would hurt margins [F1]. Airline shares slide on weak bookings【N1】.", SRC)
    assert text == "Higher fuel prices would hurt margins [F1]. Airline shares slide on weak bookings [N1]."
    assert cited["F1"]["quote"] == "We rely on aircraft fuel suppliers and higher fuel prices would hurt margins."
    assert cited["N1"]["url"] == "https://x.test/a"


def test_wrong_or_invented_markers_are_dropped():
    text, cited = check_markers("Antitrust scrutiny keeps growing [F1]. Fuel prices would hurt margins [F9]. Revenue rose [X1].", SRC)
    assert text == "Antitrust scrutiny keeps growing. Fuel prices would hurt margins. Revenue rose." and cited == {}


def test_marker_styles_are_normalised():
    text, _ = check_markers("- Fuel prices hurt airline margins and shares slide. [F1, N1]\n- Next", SRC)
    assert text == "- Fuel prices hurt airline margins and shares slide [F1] [N1].\n- Next"
    assert strip_markers(text) == "- Fuel prices hurt airline margins and shares slide.\n- Next"


def _metric(*vals):
    return {"value": f"${vals[-1][1]:,}", "source": "SEC XBRL (us-gaap:T)", "history": [{"fy": y, "end": y, "val": v} for y, v in vals]}


M = {"Revenue": _metric(("2024", 80e9), ("2025", 100e9)), "Net Income": _metric(("2024", 10e9), ("2025", 20e9)),
     "Cash": _metric(("2025", 5e9)), "Operating Cash Flow": _metric(("2025", 30e9))}


def test_figures_get_the_metrics_they_equal():
    text, cited = cite_figures("Revenue was **$100.0 billion** in 2025. Net margin was 20%.", M)
    assert text.startswith("Revenue was **$100.0 billion** [X1] in 2025. Net margin was 20%"), text
    assert "[X2]" in text and "[X1]" in text.split("2025.")[1]  # a ratio cites both of its metrics
    assert cited["X1"]["title"] == "Revenue" and "us-gaap:T" in cited["X1"]["quote"] and "FY2024 $80.0B · FY2025 $100.0B" in cited["X1"]["quote"]
    assert "[X4]" in cite_figures("Operating cash flow was $30 billion.", M)[0]
    assert "[X3]" not in cite_figures("Operating cash flow was $30 billion.", M)[0]  # not "Cash"


def test_real_memo_figures():
    # From live AMC and KO memos: a loss in brackets, a dash as minus sign, a multiple, and a difference that
    # equals another metric (free cash flow = operating cash flow - capex)
    m = {**M, "Net Income": _metric(("2025", -632_400_000)), "Capital Expenditure": _metric(("2025", 12e9)),
         "Free Cash Flow": _metric(("2025", 18e9)), "Total Debt": _metric(("2025", 60e9)), "EBITDA": _metric(("2025", 20e9))}
    ids = {k: f"X{i}" for i, k in enumerate(m, 1)}
    assert cite_figures("| Net Income | $(632,400,000) |", m)[0] == f"| Net Income | $(632,400,000) [{ids['Net Income']}] |"
    assert ids["Net Income"] in cite_figures("Net loss, i.e. net income, was $\u2011632.4 M.", m)[1]
    text = "Operating cash flow of $30 bn gave $18 bn of free cash flow after capital expenditure."
    assert list(cite_figures(text, m)[1]) == [ids["Operating Cash Flow"], ids["Free Cash Flow"]]
    assert set(cite_figures("Total Debt / EBITDA is 3.0\u00d7.", m)[1]) == {ids["Total Debt"], ids["EBITDA"]}
    assert cite_figures("Total Debt / EBITDA is 4.5x.", m)[1] == {}


def test_peer_markers_need_the_peers_name():
    src = {"P1": {"title": "AMD (AMD)", "text": "Revenue $34.6B (FY2025)", "url": "https://x.test"}}
    text, cited = check_markers("| AMD | $34.6 B [P1] |\n| NVIDIA | $215.9 B [P1] |", src)
    assert text == "| AMD | $34.6 B [P1] |\n| NVIDIA | $215.9 B |" and "$34.6B" in cited["P1"]["quote"]


def test_bold_markers_leave_no_stars():
    assert check_markers("- Fuel prices hurt margins **[F1]** **[N1]**.", SRC)[0] == "- Fuel prices hurt margins [F1]."


def test_unmatched_figures_get_no_marker():
    for t in ("Revenue was $90 billion in 2025.", "A fine of $100 billion was paid.", "Peers grew 25%."):
        assert cite_figures(t, M) == (t, {}), t
    assert cite_figures("Net margin was 20%.", M, dollars_only=True)[1] == {}


def test_prompt_labels_round_trip():
    passages = _passages(label(["first\nline", "second"], "F"), [{"title": "t", "text": "x", "url": None}])
    assert [(k, v["text"]) for k, v in passages.items()] == [("F1", "first\nline"), ("F2", "second"), ("N1", "x")]
    assert _passages("", []) == {}


def test_total_debt_from_real_tag_sets():
    B = "LongTermDebt"
    cases = [  # tags in $B from the latest 10-Ks -> total debt
        ({B + "Noncurrent": 31.07, B + "Current": 9.23, B: 40.29}, 40.30),  # MSFT
        ({B: 6.58, "DebtCurrent": 1.57}, 8.15),  # TSLA: LongTermDebt is only the non-current part
        ({B + "Noncurrent": 7.47, B + "Current": 1.0, B: 8.47, "DebtCurrent": 1.0}, 8.47),  # NVDA: not counted twice
        ({B + "AndCapitalLeaseObligations": 45.64, B: 53.85, "DebtCurrent": 8.46}, 54.10),  # BA
        ({B + "Noncurrent": 34.62, B + "Current": 3.54, "ShortTermBorrowings": 6.6}, 44.76),  # WMT
    ]
    for tags, total in cases:
        assert abs(_debt(tags) - total) < 0.02, (tags, _debt(tags))
    assert _debt({}) is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("citations: all checks passed")

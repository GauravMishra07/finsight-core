# tests/test_grounding.py — offline: the critic's figure checks (src/agents/grounding.check_figures, key_ratios).
# Run: .venv/Scripts/python -m tests.test_grounding
from src.agents.grounding import _money, check_figures, key_ratios, missing_data_claims


def h(*pairs):
    return [{"fy": fy, "end": "", "val": v} for fy, v in pairs]


M = {
    "Revenue": {"value": "$200", "history": h(("2022", 100e9), ("2026", 200e9))},
    "EBITDA": {"value": "$80", "history": h(("2022", 41.7e9), ("2026", 80e9))},
    "Total Liabilities": {"value": "$50", "history": h(("2022", 60e9), ("2026", 50e9))},
    "Stockholders Equity": {"value": "$150", "history": h(("2022", 50e9), ("2026", 150e9))},
    "Market Cap": {"value": "$3,000,000,000,000", "history": []},
}


def bad(memo, ctx=()):
    return [p["raw"] for p in check_figures(memo, M, list(ctx))[1]]


def test_wrong_historical_margin_is_caught_with_the_right_value():
    score, probs = check_figures("EBITDA margin rose from 51% in 2022 to 40% in 2026.", M, [])
    assert [p["raw"] for p in probs] == ["51%"] and score == 0.5
    assert probs[0]["expected"][0] == "EBITDA / Revenue (FY2022) = 41.7%"  # closest first: the value it should be


def test_correct_figures_pass():
    assert bad("EBITDA margin was 41.7% in FY2022 and 40% in FY2026.") == []
    assert bad("Revenue doubled, up 100% since 2022, to $200 billion.") == []  # growth + latest value
    assert bad("| **Revenue** | $100.0 B | $200.0 B |") == []  # a table row: its years are in the header row
    assert bad("Equity exceeds liabilities by $100 B, and by 200%.") == []  # gaps between two metrics
    assert bad("Market capitalization is $3.0 trillion.") == []  # no history: its one value
    assert bad("Equity rose 199% since 2022.") == []  # 200% rounded down is within tolerance
    assert bad("EBITDA margin stays above 35%.") == []  # a threshold the data satisfies
    assert bad("Analysts flagged a $7 billion fine.", ["regulators fined it $7 billion"]) == []  # analysts' figure
    # a margin and a balance-sheet ratio in one sentence: the ratio isn't forced to be "over Revenue"
    assert bad("Margins are strong (EBITDA margin 40% in 2026) and Liabilities/Equity is 33.3%.") == []
    assert bad("EBITDA margin 40% in 2026 and Liabilities/Equity is 45%.") == ["45%"]  # still checks it
    # Coincidence guard: across the whole sentence, Equity / Revenue (FY2022) is exactly 50%, but the figure is
    # checked against its own clause's metrics (EBITDA margin = 41.7%), not ones named elsewhere in the sentence.
    assert bad("EBITDA margin rose from 50% in 2022, and the balance sheet is solid (Liabilities/Equity 0.33).") == ["50%"]
    assert bad("EBITDA has trended down, reaching $80 B (40% of revenue) in FY2026.") == []  # subject in another clause
    # a nested list: the metric is in the parent bullet, the year and figure on the child line
    assert bad("- **EBITDA margin (EBITDA / Revenue):**\n  - FY2022: **41.7 %**\n  - FY2026: **40.0 %**") == []
    assert bad("- **EBITDA margin:**\n  - FY2022: **51 %**") == ["51 %"]  # ...and still checked against it
    # "net‑income" with a non-breaking hyphen still names Net Income; a full sentence never borrows the line above
    M2 = {**M, "Net Income": {"value": "$1", "history": h(("2022", 20e9), ("2026", 9.46e9))}}
    memo = "- Equity and liabilities are stable.\nThe decline shows in net\u2011income growth (\u221252.7 % FY2022\u2192FY2026)."
    assert check_figures(memo, M2, []) == (1.0, [])
    _, probs = check_figures(memo.replace("52.7", "50.7"), M2, [])
    assert probs[0]["expected"][0] == "Net Income growth FY2022→FY2026 = -52.7%"  # the right hint, not an equity ratio


def test_ratio_is_never_corrected_to_a_growth_rate():
    # Real case (TSLA): the critic had a correct 59.6% equity-to-asset ratio replaced by a 63.1% equity growth rate.
    M4 = {"Total Assets": {"value": "$1", "history": h(("2022", 82.3e9), ("2024", 122e9), ("2025", 137.806e9))},
          "Stockholders Equity": {"value": "$1", "history": h(("2022", 44.7e9), ("2024", 72.9e9), ("2025", 82.137e9))}}
    line = "- **Equity\u2011to\u2011Asset** ratio is **\u2248%s\u202f%%** ($82.137 bn / $137.806 bn)."
    assert check_figures(line % "59.6", M4, []) == (1.0, [])
    _, probs = check_figures(line % "75.0", M4, [])  # a wrong ratio is still caught, with the right ratio as the hint
    assert probs[0]["raw"].startswith("75.0") and "Stockholders Equity / Total Assets (FY2025) = 59.6%" in probs[0]["expected"]
    # the denominator has a name we don't know: no hint rather than a growth rate
    assert check_figures("Equity to capital employed is 59.6%.", M4, []) == (1.0, [])
    assert check_figures("Equity to capital employed is 90%.", M4, [])[1][0]["expected"] == []


def test_respectively_pairs_figures_across_clauses():
    # Real case (TSLA): the correct 4.0% net margin was flagged because its clause only named EBITDA.
    M5 = {"Revenue": {"value": "$1", "history": h(("2024", 97.69e9), ("2025", 94.827e9))},
          "Net Income": {"value": "$1", "history": h(("2024", 7.091e9), ("2025", 3.794e9))},
          "EBITDA": {"value": "$1", "history": h(("2024", 11.2e9), ("2025", 9.385e9))}}
    memo = "Net income and EBITDA margins fell to %s % and 9.9 % respectively in FY2025."
    assert check_figures(memo.replace("%s", "4.0"), M5, []) == (1.0, [])
    assert [p["raw"] for p in check_figures(memo.replace("%s", "25.0"), M5, [])[1]] == ["25.0 %"]


def test_bank_style_figures():
    M3 = {"Revenue": {"value": "$1", "history": h(("2023", 100e9), ("2024", 110e9), ("2025", 113.08e9))},
          "Net Income": {"value": "$1", "history": h(("2023", 29.3e9), ("2024", 33e9), ("2025", 35.4e9))},
          "Total Liabilities": {"value": "$1", "history": h(("2025", 3740e9))},
          "Stockholders Equity": {"value": "$1", "history": h(("2025", 333.6e9))}}
    ok = lambda memo: check_figures(memo, M3, [])[1] == []  # noqa: E731
    assert ok("Liabilities / Equity was 11.21x (1,121.1 %) in FY2025.")  # thousands separator in a percent
    assert ok("Revenue grew sharply FY2023→FY2024 (+10.0 %), slowing to +2.8 % YoY.")  # YoY step not named by year
    assert ok("Net margin stabilized around the low-30 % range.")  # approximate wording (31.3%)
    assert not ok("Net margin stabilized around 40 %.")  # ...but not anything


def test_margin_clause_only_matches_margins():
    # EBITDA grew 91.8% FY2022→FY2026; "margin ... roughly 92%" must still fail (the 2026 margin is 40%)
    assert bad("EBITDA margin was roughly 92% in 2026.") == ["92%"]


def test_wrong_or_unsupported_figures_fail():
    assert bad("EBITDA margin stays above 45%.") == ["45%"]  # threshold the data doesn't meet
    assert bad("Revenue was $250 billion in 2026.") == ["$250 billion"]
    assert bad("Fined $7 billion last year.") == ["$7 billion"]  # in no input at all
    assert check_figures("Fined $7 billion.", M, [])[1][0]["expected"] == []  # nothing to suggest: remove it


def test_hypotheticals_and_proposed_terms_are_not_checked():
    assert check_figures("A stress scenario with a 10-20% revenue decline.", M, []) == (None, [])
    assert check_figures("Covenant: minimum EBITDA margin of 8%.", M, []) == (None, [])


def test_key_ratios_by_year():
    text = key_ratios(M)
    assert "EBITDA margin (EBITDA / Revenue): FY2022 41.7%, FY2026 40.0%" in text
    assert "Liabilities / Equity: FY2022 1.20x (120.0%), FY2026 0.33x (33.3%)" in text
    assert "Revenue growth: FY2022→FY2026 +100.0%" in text
    assert key_ratios({}) == "Not available."


D = {**M, "Total Debt": {"value": "$90", "history": [{"fy": "2026", "end": "", "val": 90e9}]},
     "Cash": {"value": "$20", "history": [{"fy": "2026", "end": "", "val": 20e9}]},
     "Interest Expense": {"value": "N/A", "history": []}, "Operating Cash Flow": {"value": "N/A", "history": []}}


def test_debt_means_total_debt_when_known():
    # the hint names what the figure really is, so the label gets fixed
    assert check_figures("Total debt was $90 billion in 2026.", D, [])[1] == []
    liabilities = _money(M["Total Liabilities"]["history"][-1]["val"])
    assert check_figures(f"Debt was {liabilities} in 2026.", D, [])[1]  # liabilities passed off as debt
    assert check_figures(f"Total liabilities were {liabilities} in 2026.", D, [])[1] == []


def test_direction_of_a_change_is_checked():
    # INTC memo: "a 0.5% rebound" passed although revenue fell 0.5%
    R = {"Revenue": {"value": "$52.853", "history": [{"fy": "2023", "end": "", "val": 54.228e9}, {"fy": "2024", "end": "", "val": 53.101e9},
                                                     {"fy": "2025", "end": "", "val": 52.853e9}]}}
    wrong = check_figures("Revenue saw a 0.5% rebound in FY2025.", R, [])[1]
    assert wrong[0]["expected"] == ["Revenue growth FY2024→FY2025 = -0.5%"]
    for fine in ("Revenue fell 0.5% in FY2025.", "Revenue growth was -0.5% in FY2025.", "Revenue fell 0.5% after rising earlier.",
                 "Revenue changed by 0.5% in FY2025."):
        assert check_figures(fine, R, [])[1] == [], fine
    loss = {"Net Income": {"value": "$-2", "history": [{"fy": "2024", "end": "", "val": -1e9}, {"fy": "2025", "end": "", "val": -2e9}]}}
    assert check_figures("The net loss fell 100% in FY2025.", loss, [])[1] == []  # signs mean nothing for losses


def test_plural_margins_are_net_margins():
    # AMC memo: "Net margins remain deeply negative (-13.0% FY2025) despite modest EBITDA improvement" was flagged
    assert bad("Net margins were 30.0% in 2026 despite EBITDA growth.") == bad("Net margin was 30.0% in 2026 despite EBITDA growth.")


def test_negative_amounts_are_checked():
    loss = {"Net Income": {"value": "$-632,400,000", "history": [{"fy": "2025", "end": "", "val": -632_400_000}]}}
    assert check_figures("Net income was $(632,400,000).", loss, [])[1] == []
    assert check_figures("Net income was $\u2011632.4 M.", loss, [])[1] == []
    assert check_figures("Net income was $(832,400,000).", loss, [])[1]


def test_key_ratios_names_missing_data():
    assert "NOT AVAILABLE (say so if you discuss it, never estimate): Interest Expense, Operating Cash Flow" in key_ratios(D)


def test_claims_without_data_are_flagged():
    # Real memo sentences (KO, INTC, TSLA) written without any cash-flow or interest data
    for claim in ("The company has ample cash flow to protect senior creditors.", "EBITDA margin shows positive cash generation.",
                  "Moderate leverage indicates the company can meet near-term debt obligations."):
        assert missing_data_claims(claim, D) == [claim], claim
    for fine in ("Cash flow data is not available.", "Request a cash flow statement.", "Liquidity is backed by $20 billion of cash.",
                 "## Liquidity and debt service"):
        assert missing_data_claims(fine, D) == [], fine
    assert missing_data_claims("Strong cash generation.", M) == []  # reports from before these metrics existed



def test_right_figures_are_not_replaced():
    # INTC and AMC memos, 2027-01-01: the critic didn't recognise these right figures, and its hint made the writer
    # replace 20.8% by 2.3% (an interest / debt ratio) and total assets of $8.02 B by $2.3 B (a change in revenue)
    hist = lambda v: {"value": f"${v}", "history": [{"fy": "2025", "end": "", "val": v}]}
    intc = {"Total Debt": hist(46.585e9), "Operating Cash Flow": hist(9.697e9), "Interest Expense": hist(1.09e9), "EBITDA": hist(8.543e9),
            "Market Cap": {"value": "$295,088,800,000", "history": [], "source": "5,315,000,000 shares (SEC) x $55.52 (INTC, Yahoo Finance)"}}
    for fine in ("OCF comfortably covers interest (interest coverage 7.8x) relative to total debt (OCF/Total Debt = 20.8%).",
                 "| **Market Cap** | $295,088,800,000 | 5,315,000,000 shares @ $55.52 |"):
        assert check_figures(fine, intc, [])[1] == [], fine
    amc = {"Total Assets": hist(8.0178e9), "Total Liabilities": hist(9.9126e9), "Revenue": hist(4.8489e9)}
    assert check_figures("Liabilities exceed assets, **$9.91 B vs. $8.02 B**).", amc, [])[1] == []
    # A name we don't know: say what the figure is instead of offering only other values
    odd = check_figures("Cash generation against interest-bearing debt was 20.8%.", intc, [])[1]
    assert odd[0]["known_as"] == ["Operating Cash Flow / Total Debt (FY2025)"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("grounding: all checks passed")

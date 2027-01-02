# tests/test_grounding.py — offline: the critic's figure checks (src/agents/grounding.check_figures, key_ratios).
# Run: .venv/Scripts/python -m tests.test_grounding
from src.agents.grounding import (_change, _money, check_figures, figures_table, hedged_verdict, insert_figures, key_ratios,
                                  missing_data_claims, unsupported_claims)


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
    assert "never estimate): Interest Expense, Operating Cash Flow" in key_ratios(D)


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


def test_a_proposed_covenant_level_is_a_bound():
    # KO memo: this only passed because "Operating Cash Flow" also counted as "Cash"
    ko = {"Operating Cash Flow": {"value": "$1", "history": h(("2025", 7.408e9))}, "Total Debt": {"value": "$1", "history": h(("2025", 45.436e9))}}
    assert check_figures("**Operating Cash Flow / Total Debt** \u2265 12% (current 16.3%).", ko, [])[1] == []


def test_right_figures_from_the_phase_1_memos_pass():
    # TSLA, INTC and AMC, 2027-01-02: right figures that each cost a rewrite
    tsla = {"Revenue": {"value": "$1", "history": h(("2023", 96.773e9), ("2024", 97.69e9), ("2025", 94.827e9))},
            "Net Income": {"value": "$1", "history": h(("2023", 14.997e9), ("2024", 7.091e9), ("2025", 3.794e9))}}
    memo = "Net margin fell to **4.0%** (FY2025) from **%s** the prior year."
    assert check_figures(memo.replace("%s", "7.3%"), tsla, [])[1] == []
    assert check_figures(memo.replace("%s", "15.5%"), tsla, [])[1]  # that was two years before
    liquid = {"Cash": {"value": "$1", "history": h(("2025", 14.265e9))}, "Short-Term Investments": {"value": "$1", "history": h(("2025", 23.151e9))},
              "Cash and Short-Term Investments": {"value": "$1", "history": h(("2025", 37.416e9))},
              "Total Debt": {"value": "$1", "history": h(("2025", 46.585e9))}, "Debt Due in 12 Months": {"value": "$1", "history": h(("2025", 2.5e9))}}
    assert check_figures("OCF is fine, and cash\u2011and\u2011short\u2011term\u2011investments of $37.42 B exceed the debt due in the next 12 months by 14.97\u00d7.",
                         liquid, [])[1] == []
    assert check_figures("This gives a cash\u2011to\u2011short\u2011term\u2011debt coverage of 5.71x.", liquid, [])[1] == []


def test_multiples_are_checked_when_both_sides_are_named():
    amc = {"Total Debt": {"value": "$1", "history": h(("2024", 4.134e9), ("2025", 4.0385e9))},
           "Stockholders Equity": {"value": "$1", "history": h(("2024", -1.76e9), ("2025", -1.8948e9))},
           "EBITDA": {"value": "$1", "history": h(("2024", 240.2e6), ("2025", 296e6))},
           "Interest Expense": {"value": "$1", "history": h(("2024", 443.7e6), ("2025", 530.2e6))},
           "Cash": {"value": "$1", "history": h(("2024", 632e6), ("2025", 428.5e6))}}
    # Real AMC sentence, 2027-01-02: 13.6x is debt / EBITDA
    _, probs = check_figures("Debt is high, yielding a debt\u2011to\u2011equity ratio of roughly 13.6 \u00d7 (from \u201cTotal Debt / EBITDA\u201d of 13.6 \u00d7).", amc, [])
    assert len(probs) == 1 and probs[0]["expected"][0] == "Total Debt / Stockholders Equity (FY2025) = -2.13x"
    assert probs[0]["known_as"] == ["Total Debt / EBITDA (FY2025)"]
    assert check_figures("Interest coverage was 1.6x in FY2025.", amc, [])[1] and check_figures("Interest coverage is above 2x.", amc, [])[1]
    for fine in ("Total Debt/EBITDA is 13.6\u00d7 and interest coverage 0.6\u00d7.", "Debt is about 9.4 times cash.", "Debt/EBITDA was 17.2x in FY2024.",
                 "Interest coverage is below 1.0x.", "Interest coverage \u2265 1.5x.", "Covenant: minimum interest coverage of 3.0x.",
                 "Net debt / EBITDA is 12.2x.", "Leverage of 99x is unusual.", "Debt to EBITDA of 5x is the covenant limit [F3]."):
        assert check_figures(fine, amc, [])[1] == [], fine


# American Airlines FY2024-25: cash alone (1.06) looks far short of the debt due (3.64), but it holds 4.88 of investments
AAL = {"Total Assets": {"value": "$1", "history": h(("2024", 61.783e9), ("2025", 61.774e9))},
       "Total Liabilities": {"value": "$1", "history": h(("2024", 65.76e9), ("2025", 65.5e9))},
       "Cash": {"value": "$1", "history": h(("2024", 0.902e9), ("2025", 1.056e9))},
       "Total Debt": {"value": "$1", "history": h(("2024", 30.47e9), ("2025", 29.007e9))},
       "Free Cash Flow": {"value": "$1", "history": h(("2024", 1.3e9), ("2025", -0.68e9))},
       "Current Assets": {"value": "$1", "history": h(("2024", 13.154e9), ("2025", 12.205e9))},
       "Current Liabilities": {"value": "$1", "history": h(("2024", 24.295e9), ("2025", 24.492e9))},
       "Short-Term Investments": {"value": "$1", "history": h(("2024", 6.18e9), ("2025", 4.882e9))},
       "Cash and Short-Term Investments": {"value": "$1", "history": h(("2024", 7.082e9), ("2025", 5.938e9))},
       "Debt Due in 12 Months": {"value": "$1", "history": h(("2024", 5.196e9), ("2025", 3.641e9))},
       "Debt Due in Years 2-3": {"value": "N/A", "history": []}}


def test_longer_names_are_not_shorter_ones():
    ok = lambda memo: check_figures(memo, AAL, [])[1] == []  # noqa: E731
    assert ok("Current assets of $12.2 billion against current liabilities of $24.5 billion.")
    assert ok("Cash was $1.06 billion and short\u2011term investments were $4.88 billion, $5.94 billion in total.")
    assert ok("Cash and short-term investments of $5.9 billion cover the $3.6 billion of debt due within 12 months.")
    assert not ok("Current assets were $61.8 billion.")  # that is total assets
    assert not ok("Debt due in 12 months is $29.0 billion.")  # that is total debt
    assert not ok("Cash was $5.94 billion.")


def test_liquidity_ratios():
    text = key_ratios(AAL)
    assert "Current ratio (Current Assets / Current Liabilities): FY2024 0.54x, FY2025 0.50x" in text
    assert "Cash and Short-Term Investments / Debt Due in 12 Months: FY2024 1.36x, FY2025 1.63x" in text
    assert "never estimate): Debt Due in Years 2-3" in text
    cash_only = {k: v for k, v in AAL.items() if "Short-Term" not in k}
    assert "\nCash / Debt Due in 12 Months: FY2024 0.17x, FY2025 0.29x" in key_ratios(cash_only)
    assert "Free Cash Flow turned negative" in text and "Total Debt -4.8%" in text  # ready-made changes for every metric


def test_changes_read_the_right_way_round():
    assert [_change(*x) for x in ((100, 108.9), (100, 100), (200, 100), (0, 5), (5, 0))] == ["+8.9%", "+0.0%", "-50.0%", "n/a", "-100.0%"]
    assert [_change(*x) for x in ((-1, 2), (1, -2), (-1, -2), (-2, -1), (-1, -1))] == [
        "turned positive", "turned negative", "100.0% more negative", "50.0% less negative", "no change"]


def test_figures_table():
    m = {**AAL, "Market Cap": {"value": "$7,880,000,000", "as_of": "2027-01-01", "history": []},
         "Gap": {"value": "$1", "history": h(("2022", 5e6), ("2025", 6e6))}, "Zero": {"value": "$1", "history": h(("2024", 0), ("2025", 6e6))}}
    rows = figures_table(m).split("\n")
    assert "| Cash | $1.06B | FY2025 | +17.1% |" in rows
    assert "| Free Cash Flow | -$680.00M | FY2025 | turned negative |" in rows
    assert "| Debt Due in Years 2-3 | not available | n/a | n/a |" in rows
    assert "| Market Cap | $7.88B | price of 2027-01-01 | n/a |" in rows
    assert "| Gap | $6.00M | FY2025 | n/a |" in rows and "| Zero | $6.00M | FY2025 | n/a |" in rows  # no year before, or a zero
    assert len(rows) == len(m) + 2
    assert figures_table({}) == figures_table({"Cash": {"value": "N/A", "history": []}}) == ""


def test_figures_table_is_inserted_once():
    table = figures_table(AAL)
    for memo in ("# M\n## Quantitative Financial Health\nText.\n## Next\nEnd.", "# M\n## 2. Quantitative Financial Health  \n\nText.",
                 "No headings at all."):
        out = insert_figures(memo, AAL)
        assert out.count(table) == 1 and out.count("Quantitative Financial Health") == 1, memo
    assert insert_figures("## 2. Quantitative Financial Health\nText.", AAL) == f"## 2. Quantitative Financial Health\n\n{table}\n\nText."
    assert insert_figures("Memo.", {}) == "Memo."


def test_outside_standards_are_flagged():
    flagged = lambda t: len(unsupported_claims(t, M)) == 1  # noqa: E731
    for real in (  # from saved KO, TSLA, AAL, LCID, AMC and INTC memos
            "- **Interest coverage** of 9.0\u00d7 exceeds the typical covenant threshold of 3.0\u00d7, suggesting ample ability.",
            "Liquidity is sufficient, and debt\u2011service metrics comfortably exceed common covenant thresholds.",
            "* **Leverage** \u2013 Debt ratios (Debt/EBITDA 0.9x) remain well below typical covenant thresholds.",
            "| **Interest Coverage** | 2.1\u00d7 | Below typical investment\u2011grade comfort zone |",
            "EBITDA margin improved but is still far below industry norms.",
            "The ratio is 2.19x, comfortably below the 3x threshold commonly applied to large consumer\u2011goods firms.",
            "This implies modest leverage relative to peers."):
        assert flagged(real), real
    for fine in (  # also from saved memos
            "1. Suggested covenant: minimum interest coverage of at least 4.0\u00d7 (current 9.0\u00d7).",
            "**Approve** with standard covenant monitoring, focusing on debt service coverage.",
            "Given negative equity, the Company does not meet the minimum credit standards for approval.",
            "The credit is unbankable under standard underwriting guidelines.", "No industry benchmark is given, so none is compared.",
            "Margins are below the sector average, the filing says [F3].", "Operating cash flow comfortably exceeds capital expenditures."):
        assert unsupported_claims(fine, M) == [], fine


def test_false_turning_points_are_flagged():
    amc = {"EBITDA": {"value": "$1", "history": h(("2021", -505e6), ("2022", -125e6), ("2023", 290.7e6), ("2024", 240.2e6), ("2025", 296e6))}}
    _, why = unsupported_claims("| **EBITDA** | EBITDA margin 6.1%; first positive EBITDA after years of deficits. |", amc)[0]
    assert why.startswith("EBITDA was already positive in FY2023 ($290.7M) and FY2024 ($240.2M).")
    assert unsupported_claims("EBITDA turned positive in FY2025 ($296 M) after years of deficits, yet cash is short.", amc)
    for fine in ("EBITDA turned positive in FY2023 and reached $296 M in FY2025.", "EBITDA has turned positive since 2023.",
                 "EBITDA turned positive only recently, reaching $296 M.", "FY2023 brought the first positive EBITDA in FY2023."):
        assert unsupported_claims(fine, amc) == [], fine


def test_a_trend_must_hold_every_year():
    # Real MSFT sentence, 2027-01-02; net income fell in FY2023
    msft = {"Revenue": {"value": "$1", "history": h(("2022", 198.3e9), ("2023", 211.9e9), ("2024", 245.1e9), ("2025", 281.7e9), ("2026", 331.8e9))},
            "Net Income": {"value": "$1", "history": h(("2022", 72.7e9), ("2023", 72.4e9), ("2024", 88.1e9), ("2025", 101.8e9), ("2026", 133.0e9))}}
    _, why = unsupported_claims("Profitability has improved each year, with net income rising to $133.0 B.", msft)[0]
    assert why == "Net Income fell in FY2023. Correct or remove this claim."
    assert unsupported_claims("Net margin has steadily improved.", msft)[0][1].startswith("Net Income / Revenue fell in FY2023")
    for fine in ("Revenue has grown every year.", "Net income grew each year from FY2023 to FY2026.", "Net income is consistently positive.",
                 "Covenants are tested each year.", "Net income rose and then fell, reviewed every year."):
        assert unsupported_claims(fine, msft) == [], fine
    intc = {"Revenue": {"value": "$1", "history": h(("2021", 79e9), ("2022", 63e9), ("2023", 54.2e9), ("2024", 53.1e9), ("2025", 52.9e9))}}
    assert unsupported_claims("Revenue has declined consecutively each year, with FY2024\u2192FY2025 down 0.5%.", intc) == []


def test_not_reported_is_not_none():
    amc = {**D, "Short-Term Investments": {"value": "N/A", "history": []}, "Cash and Short-Term Investments": {"value": "N/A", "history": []}}
    claim = "Cash covers the debt due, but the absence of short\u2011term investments limits additional liquidity buffers."  # AMC, 2027-01-02
    assert missing_data_claims(claim, amc) == [claim]
    for fine in ("No short-term investments are reported.", "Short-term investments are not available.", "There is no cash shortfall."):
        assert missing_data_claims(fine, amc) == [], fine
    assert missing_data_claims(claim, AAL) == []  # the figure is there


def test_two_verdicts_at_once_are_flagged():
    memo = "## Final Underwriting Recommendation (Approve, Review, or Decline with justification)  \n\n%s"
    for real in ("**Approve with Review** \u2013 Intel\u2019s liquidity is strong.", "**Review \u2013 Conditional Approval**  \nThe revenue base is large."):
        assert hedged_verdict(memo % real), real
    for fine in ("**Approve** credit exposure, subject to periodic covenant review.", "**Recommendation: Decline**", "**Review** \u2013 The losses are severe.",
                 "**Review** \u2013 A deeper review of covenants is required before approval."):
        assert hedged_verdict(memo % fine) is None, fine


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("grounding: all checks passed")

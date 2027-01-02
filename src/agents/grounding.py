# src/agents/grounding.py
"""Deterministic (no LLM) checks on memo figures and structure. Used by the critic node at runtime
and by evals/metrics.py (evals/ is not in the Docker image, so the shared code lives here)."""
import re
from itertools import combinations, permutations

# Must match the headings the underwriter prompt asks for (src/agents/underwriter.py).
HEADINGS = ["Executive Summary", "Quantitative Financial Health",
            "Macroeconomic & Sector Headwinds", "Final Underwriting Recommendation"]

SCALE = {"trillion": 1e12, "tn": 1e12, "t": 1e12, "billion": 1e9, "bn": 1e9, "b": 1e9,
         "million": 1e6, "mm": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}
# The optional sign covers losses: "$(632,400,000)", "$-119.8 M" (any dash). Values are compared without sign.
_DOLLAR = re.compile(r"\$\s?(?:[(\-\u2010-\u2015\u2212]\s?)?(\d[\d,]*(?:\.\d+)?)\s*(trillion|billion|million|thousand|tn|bn|mm|[tbmk])?\b", re.I)
_TIMES = re.compile(r"(\d+(?:\.\d+)?)\s?(?:[x×]|times\b)(?!\w)", re.I)
_PCT = re.compile(r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?(?:%|percent\b)", re.I)  # "1,120.9 %" too


def _num(raw: str, unit: str | None) -> tuple[float, float]:
    """(value, tolerance): tolerance is half a unit of the last digit written, so '$331.8 billion' matches 331,839M."""
    decimals = len(raw.split(".")[1]) if "." in raw else 0
    scale = SCALE[unit.lower()] if unit else 1
    return float(raw.replace(",", "")) * scale, 0.5 * 10 ** -decimals * scale


def dollar_amounts(text: str) -> list[tuple[str, float, float]]:
    return [(m.group(0), *_num(m.group(1), m.group(2))) for m in _DOLLAR.finditer(text or "")]


def percents(text: str) -> list[tuple[str, float, float]]:
    return [(m.group(0), *_num(m.group(1), None)) for m in _PCT.finditer(text or "")]


def _metric_values(financial_metrics: dict) -> dict[str, list[float]]:
    """label -> values oldest first. Falls back to the formatted value ('$1,234') when there's no history."""
    out = {}
    for label, m in (financial_metrics or {}).items():
        vals = [p["val"] for p in m.get("history") or []]
        if not vals and m.get("value", "N/A") != "N/A":
            vals = [float(m["value"].replace("$", "").replace(",", ""))]
        if vals:
            out[label] = vals
    return out


def numeric_grounding(memo: str, financial_metrics: dict, contexts: list[str]) -> tuple[float | None, list[str]]:
    """Share of $ and % figures in the memo found in the metrics, ratios/YoY derived from them, or the upstream texts.
    Returns (score, ungrounded figures); score is None when the memo has no figures."""
    series = _metric_values(financial_metrics)
    dollars = [v for vals in series.values() for v in vals]
    latest = [vals[-1] for k, vals in series.items() if k not in CREDIT]
    pcts = [a / b * 100 for a, b in permutations(latest, 2) if b]
    pcts += [(b / a - 1) * 100 for vals in series.values() for a, b in combinations(vals, 2) if a]  # any-year growth
    for c in contexts:
        dollars += [v for _, v, _ in dollar_amounts(c)]
        pcts += [v for _, v, _ in percents(c)]

    def grounded(x, tol, pool):
        return any(abs(x - abs(v)) <= tol for v in pool)  # memo writes "fell 3%", sources may say -3

    found = [(raw, grounded(x, tol, dollars)) for raw, x, tol in dollar_amounts(memo)]
    found += [(raw, grounded(x, tol, pcts)) for raw, x, tol in percents(memo)]
    if not found:
        return None, []
    return sum(ok for _, ok in found) / len(found), [raw for raw, ok in found if not ok]


# --- Context-aware check for the critic -------------------------------------------------------------------------
# numeric_grounding above asks "is this number anywhere in the inputs?". The critic asks "is it right for what the
# sentence says it is?": the metrics and fiscal years a sentence names pick the exact values to compare with, so a
# wrong figure can't pass by matching some unrelated ratio, and the revision is told the correct value.

# Words that name a metric in a sentence (labels: risk_analyst.METRICS plus the derived EBITDA and Market Cap).
ALIASES = {
    "Revenue": ("revenue", "revenues", "sales", "top line", "top-line"),
    "Net Income": ("net income", "net profit", "net earnings", "net margin", "profit margin", "net margins", "profit margins",
                   "net loss", "net losses"),
    "EBITDA": ("ebitda", "interest coverage"),
    "Total Assets": ("total assets", "assets", "asset"),
    "Total Liabilities": ("liabilities", "liability", "debt"),
    "Stockholders Equity": ("equity", "net worth", "book value"),
    "Market Cap": ("market cap", "market capitalization", "market value"),
    "Cash": ("cash",),
    "Total Debt": ("debt", "borrowings"),
    "Interest Expense": ("interest expense", "interest", "interest cost", "interest coverage"),
    "Operating Cash Flow": ("operating cash flow", "operating cash flows", "cash flow from operations", "cash from operations", "ocf"),
    "Capital Expenditure": ("capital expenditure", "capital expenditures", "capex", "capital spending"),
    "Free Cash Flow": ("free cash flow", "fcf"),
    "Current Assets": ("current assets", "current ratio"),
    "Current Liabilities": ("current liabilities", "current ratio"),
    "Short-Term Investments": ("short-term investments", "marketable securities"),
    "Cash and Short-Term Investments": ("cash and short-term investments", "cash plus short-term investments",
                                        "cash & short-term investments", "liquid funds"),
    "Debt Due in 12 Months": ("debt due", "debt maturing", "debt maturities", "current portion of long-term debt", "near-term debt", "short-term debt",
                              "current maturities", "near-term maturities"),
    "Debt Due in Years 2-3": ("debt due in years 2", "debt maturities", "years 2-3", "years 2 and 3", "years two and three",
                              "following two years"),
}
# One pattern, longest name first, so "current assets" isn't also "assets" and "operating cash flow" isn't also "cash".
_WORDS: dict[str, list[str]] = {}
for _label, _names in ALIASES.items():
    for _name in _names:
        _WORDS.setdefault(_name.replace("-", " "), []).append(_label)
_ALIAS = re.compile(r"\b(?:" + "|".join(re.escape(w).replace(r"\ ", r"[\s-]+") for w in sorted(_WORDS, key=len, reverse=True)) + r")\b")
# Cash, debt and cash flow (risk_analyst._credit_metrics). Kept out of the "any ratio of anything" pools below: with
# them in, almost every percentage would match something by chance.
LIQUIDITY = ("Current Assets", "Current Liabilities", "Short-Term Investments", "Cash and Short-Term Investments",
             "Debt Due in 12 Months", "Debt Due in Years 2-3")
CREDIT = ("Cash", "Total Debt", "Interest Expense", "Operating Cash Flow", "Capital Expenditure", "Free Cash Flow", *LIQUIDITY)
_YEAR = re.compile(r"\b(?:FY\s?|fiscal\s+(?:year\s+)?)?(20\d\d)\b", re.I)
# Hypotheticals and proposed terms (covenants, targets) aren't claims about the data, so they aren't checked.
_SCENARIO = re.compile(r"\b(scenario|stress|sensitivity|hypothetical|assum\w*|simulat\w*|what[- ]if|shock|downside case|"
                       r"covenant\w*|minimum|maximum|target\w*|threshold\w*|trigger\w*|pro forma)\b", re.I)
_APPROX = re.compile(r"(around|roughly|about|approximately|nearly|almost|~|≈|low|mid|high)[\s\-\u2010-\u2015*]*\$?$", re.I)
_AT_LEAST = re.compile(r"(above|over|more than|greater than|exceed(?:s|ing)?|at least|north of|>|≥)\W*(?:roughly|about|around|approximately|nearly|~|≈)?\s*\$?$", re.I)
_AT_MOST = re.compile(r"(below|under|less than|lower than|at most|<|≤)\W*(?:roughly|about|around|approximately|nearly|~|≈)?\s*\$?$", re.I)


def _series(financial_metrics: dict) -> dict[str, dict[str, float]]:
    """label -> {fiscal year: value}; a metric without history (Market Cap, scraped pages) is {'latest': value}."""
    out = {}
    for label, m in (financial_metrics or {}).items():
        if not isinstance(m, dict):
            continue
        hist = {str(p["fy"]): p["val"] for p in m.get("history") or [] if p.get("val") is not None}
        if not hist and str(m.get("value", "N/A")) != "N/A":
            try:
                hist = {"latest": float(str(m["value"]).replace("$", "").replace(",", ""))}
            except ValueError:
                pass
        if hist:
            out[label] = hist
    return out


def _at(series: dict[str, float], year: str | None) -> float | None:
    if not year:
        return series[max(series)]  # the latest year
    return series.get(year, series.get("latest"))  # Market Cap has no history: its one value stands for any year


def _fy(y: str | None) -> str:
    return f" (FY{y})" if y and y != "latest" else ""


def _money(v: float, digits: int = 1) -> str:
    for unit, scale in (("T", 1e12), ("B", 1e9), ("M", 1e6)):
        if abs(v) >= scale:
            return f"${v / scale:,.{digits}f}{unit}"
    return f"${v:,.0f}"


def _change(prev: float, cur: float) -> str:
    """A year-on-year change in words that can't mislead: a percentage of a negative number reads the wrong way round."""
    if not prev:
        return "n/a"
    if prev > 0 > cur or prev < 0 < cur:
        return "turned negative" if cur < 0 else "turned positive"
    pct = round((cur / prev - 1) * 100, 1) + 0.0  # + 0.0: no "-0.0%"
    return f"{pct:+,.1f}%" if prev > 0 else f"{abs(pct):,.1f}% {'more' if pct > 0 else 'less'} negative" if pct else "no change"


def _latest_change(series: dict[str, float]) -> str:
    """Change of the latest fiscal year on the year before it; "n/a" without both."""
    y = max(series)
    prev = series.get(str(int(y) - 1)) if y != "latest" else None
    return _change(prev, series[y]) if prev is not None else "n/a"


def figures_table(financial_metrics: dict) -> str:
    """The memo's table of figures as Markdown. Written by code, so no figure in it can be wrong."""
    s = _series(financial_metrics)
    rows = []
    for name in financial_metrics if s else ():
        if name not in s:
            rows.append(f"| {name} | not available | n/a | n/a |")
            continue
        y = max(s[name])
        v = s[name][y]
        as_of = financial_metrics[name].get("as_of")
        year = f"FY{y}" if y != "latest" else f"price of {as_of}" if as_of else "latest 10-K"
        rows.append(f"| {name} | {'-' if v < 0 else ''}{_money(abs(v), 2)} | {year} | {_latest_change(s[name])} |")
    return "\n".join(["| Metric | Latest value | Period | Change on previous year |", "|---|---|---|---|", *rows]) if rows else ""


def insert_figures(memo: str, financial_metrics: dict) -> str:
    """The memo with figures_table under its Quantitative heading; at the end, under its own heading, if that is missing."""
    table = figures_table(financial_metrics)
    if not table:
        return memo
    heading = re.search(r"^#+\s*(\d+\.\s*)?Quantitative Financial Health.*$", memo, re.I | re.M)
    if not heading:
        return f"{memo.rstrip()}\n\n## Quantitative Financial Health\n\n{table}\n"
    return f"{memo[:heading.end()]}\n\n{table}\n\n{memo[heading.end():].lstrip()}"


def key_ratios(financial_metrics: dict) -> str:
    """Exact ratios by fiscal year for the underwriter's prompt, so it quotes them instead of computing its own."""
    s = _series(financial_metrics)
    lines = []

    def ratio(name, a, b, as_x=False, years=5):
        if a in s and b in s:
            vals = {y: s[a][y] / s[b][y] * 100 for y in sorted(s[a])[-years:] if y in s[b] and s[b][y] and y != "latest"}
            if vals:
                lines.append(f"{name}: " + ", ".join(
                    f"FY{y} {v / 100:.2f}x ({v:.1f}%)" if as_x else f"FY{y} {v:.1f}%" for y, v in vals.items()))

    def multiple(name, a, b, years=5, digits=1):
        if a in s and b in s:
            vals = [(y, s[a][y], s[b][y]) for y in sorted(s[a])[-years:] if y in s[b] and y != "latest"]
            if vals:
                lines.append(f"{name}: " + ", ".join(
                    f"FY{y} {va / vb:,.{digits}f}x" if va > 0 and vb > 0 else f"FY{y} not meaningful" for y, va, vb in vals))

    def growth(name, a):
        ys = sorted(y for y in s.get(a, {}) if y != "latest")
        vals = [(y0, y1, _change(s[a][y0], s[a][y1])) for y0, y1 in zip(ys, ys[1:]) if s[a][y0]]
        if vals:
            lines.append(f"{name}: " + ", ".join(f"FY{y0}→FY{y1} {v}" for y0, y1, v in vals))

    ratio("Net margin (Net Income / Revenue)", "Net Income", "Revenue")
    ratio("EBITDA margin (EBITDA / Revenue)", "EBITDA", "Revenue")
    ratio("Liabilities / Equity", "Total Liabilities", "Stockholders Equity", as_x=True, years=2)
    ratio("Liabilities / Assets", "Total Liabilities", "Total Assets", years=2)
    multiple("Interest coverage (EBITDA / Interest Expense)", "EBITDA", "Interest Expense")
    multiple("Total Debt / EBITDA", "Total Debt", "EBITDA")
    ratio("Operating Cash Flow / Total Debt", "Operating Cash Flow", "Total Debt", years=2)
    multiple("Current ratio (Current Assets / Current Liabilities)", "Current Assets", "Current Liabilities", years=2, digits=2)
    # Cash alone understates what a filer with unrecognised short-term investments holds, so the name says which it is
    liquid = "Cash and Short-Term Investments" if "Cash and Short-Term Investments" in s else "Cash"
    multiple(f"{liquid} / Debt Due in 12 Months", liquid, "Debt Due in 12 Months", years=2, digits=2)
    growth("Revenue growth", "Revenue")
    growth("Net income growth", "Net Income")
    changes: dict[str, list[str]] = {}
    for name, series in s.items():
        if (change := _latest_change(series)) != "n/a" and name not in ("Revenue", "Net Income"):
            changes.setdefault(max(series), []).append(f"{name} {change}")
    for y, items in changes.items():
        lines.append(f"Change FY{int(y) - 1}→FY{y}: " + "; ".join(items))
    missing = [k for k in CREDIT if k in (financial_metrics or {}) and k not in s]
    if missing:
        lines.append("NOT AVAILABLE (not reported, which is not the same as zero; say so if you discuss it, never estimate): " + ", ".join(missing))
    return "\n".join(lines) or "Not available."


def _sentence(text: str, start: int) -> str:
    """The sentence (or table row) around position `start`; a full stop before a digit isn't a sentence end."""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", start)
    line = text[line_start:line_end if line_end >= 0 else len(text)]
    pos = start - line_start
    ends = [m.end() for m in re.finditer(r"(?<!\bvs)(?<!\bapprox)(?<!\bInc)(?<!\bCorp)(?<!\bU\.S)(?<!\be\.g)(?<!\bi\.e)[.!?](?!\d)\s+", line)]
    begin = max([e for e in ends if e <= pos], default=0)
    end = min([e for e in ends if e > pos], default=len(line))
    return line[begin:end].strip()


# "cash and short-term investments" is one name, so that "and" doesn't start a clause
_CLAUSE_BREAK = re.compile(r",\s|[;()|]|\b(?:and(?!\W+short\W?term\W+investments)|while|whereas|but)\b", re.I)


def _clause(memo: str, start: int, sentence: str) -> str:
    """The clause of `sentence` around the figure at memo position `start`: "EBITDA margin rose from 51% in 2022"
    out of "..., and the balance sheet (Debt-to-Equity 0.31) ...", so metrics named elsewhere in the sentence
    can't vouch for it by coincidence. "A and B were 1% and 2%, respectively" pairs across clauses: use it whole."""
    if re.search(r"\brespectively\b", sentence, re.I):
        return sentence
    line_start = memo.rfind("\n", 0, start) + 1
    pos = memo[line_start:].find(sentence)
    pos = start - line_start - pos if pos >= 0 else 0
    cuts = [m.start() for m in _CLAUSE_BREAK.finditer(sentence)] + [len(sentence)]
    begin = max([c for c in cuts if c <= pos], default=0)
    end = min([c for c in cuts if c > pos], default=len(sentence))
    return sentence[begin:end]


def _parent(memo: str, start: int, s: dict) -> str:
    """For a line that names no metric ("- FY2021: 10.3%"), the nearest line above that does: its parent bullet or
    heading ("- Net margin (Net Income / Revenue):"). Looks back at most 8 lines."""
    lines = memo[:memo.rfind("\n", 0, start) + 1].splitlines()
    for line in reversed(lines[-8:]):
        if _named(line, s):
            return line.strip()
    return ""


_DASHES = re.compile(r"[\u2010-\u2015\u2212]")  # models write "net‑income" with non-breaking or en dashes
_GROWTH = re.compile(r"\b(grow\w*|grew|ris\w*|rose|fell|fall\w*|declin\w*|increas\w*|decreas\w*|chang\w*|up|down|"
                     r"yoy|year[- ]over[- ]year|cagr|doubl\w*|contract\w*|expan\w*|rebound\w*)\b", re.I)

_ROSE = re.compile(r"\b(grew|growth of|rose|ris(?:es?|ing)|increas\w*|rebound\w*|climb\w*|jump\w*|surg\w*)\b", re.I)
_FELL = re.compile(r"\b(fell|fall(?:s|ing)?|declin\w*|decreas\w*|drop\w*|shr[aiu]nk\w*|contracted)\b", re.I)


def _wrong_way(clause: str, equal: list[tuple[str, float]], s: dict) -> bool:
    """"A 0.5% rebound" when revenue fell 0.5%: the figure only fits a change in the opposite direction. Not judged
    when the clause says both or neither, or when a value is negative (a loss that "grew" has a falling net income)."""
    rose, fell = bool(_ROSE.search(clause)), bool(_FELL.search(clause))
    if rose == fell or not equal:
        return False
    return all(" growth FY" in lbl and (v < 0) == rose and v and min(s[lbl.split(" growth FY")[0]].values()) > 0
               for lbl, v in equal)


def _named(text: str, s: dict) -> list[str]:
    found = set()
    for m in _ALIAS.finditer(_DASHES.sub("-", text.lower())):
        word = re.sub(r"[\s-]+", " ", m[0])
        found.update(["Total Debt"] if word == "debt" and "Total Debt" in s else _WORDS[word])
    if {"Cash", "Short-Term Investments"} <= found:  # "cash of $1.1B plus short-term investments, $5.9B in all"
        found.add("Cash and Short-Term Investments")
    return [k for k in ALIASES if k in found and k in s]


def _candidates(sentence: str, clause: str, kind: str, s: dict) -> list[tuple[str, float]]:
    """(label, value) pairs the figure may equal: values, ratios, growth and "A exceeds B by" gaps of the metrics the
    sentence names. Each must involve a metric named in the figure's own clause (when it names one), so "(9.9% of
    revenue)" can be EBITDA / Revenue but a ratio of two metrics from another clause can't vouch for it by chance.
    Named fiscal years (the clause's, else the sentence's; plus the latest) narrow it; with none, any year counts
    (table rows carry their years in the header row)."""
    named = _named(sentence, s)
    if not named:
        return []
    margin = "margin" in sentence.lower() and "Revenue" in s
    focus = set(_named(clause, s)) or set(named)  # Revenue implied by "margin" doesn't count: "EBITDA margin" is EBITDA's
    all_years = sorted({y for k in named for y in s[k] if y != "latest"})
    named_years = {y for y in (_YEAR.findall(clause) or _YEAR.findall(sentence)) if y in all_years}
    if named_years and _PRIOR.search(sentence):  # "4.0% (FY2025) from 7.3% the prior year"
        named_years |= {str(int(y) - 1) for y in named_years} & set(all_years)
    years = sorted(named_years | {all_years[-1]}) if named_years and all_years else all_years
    dens = named + (["Revenue"] if margin and "Revenue" not in named else [])
    out = []
    for y in years or [None]:
        val = {k: _at(s[k], y) for k in dens}
        for a in named:
            for b in dens:
                va, vb = val.get(a), val.get(b)
                if a == b or va is None or not vb or not ({a, b} & focus):
                    continue
                if kind == "pct":
                    out.append((f"{a} / {b}{_fy(y)}", va / vb * 100))
                    if b in named:  # "A exceeds B by X%" needs both named; Revenue may only be implied by "margin"
                        out.append((f"{a} above {b}{_fy(y)}", (va / vb - 1) * 100))
                elif b in named:
                    out.append((f"{a} minus {b}{_fy(y)}", va - vb))
            if kind == "dollar" and a in focus and val.get(a) is not None:
                out.append((f"{a}{_fy(y)}", val[a]))
    for a in named:  # change between two candidate years, or any year-on-year step: growth (%) or difference ($)
        if a not in focus:
            continue
        ys = sorted(y for y in s[a] if y != "latest")
        since_first = [(ys[0], y) for y in years if y in ys and y != ys[0]] if ys else []  # "↑ 26%" in a table
        for y0, y1 in dict.fromkeys(list(combinations([y for y in years if y in s[a]], 2)) + list(zip(ys, ys[1:]))
                                    + since_first):
            v0, v1 = s[a][y0], s[a][y1]
            if kind == "pct" and v0:
                out.append((f"{a} growth FY{y0}→FY{y1}", (v1 / v0 - 1) * 100))
            elif kind == "dollar":
                out.append((f"change in {a} FY{y0}→FY{y1}", v1 - v0))
    return list(dict(out).items())


_RATIO = re.compile(r"FY(\d{4}) (?:-?[\d.,]+x \()?([+-]?[\d.,]+)%")
_PRIOR = re.compile(r"\b(?:prior|previous|preceding|last)[\s-]+(?:fiscal[\s-]+)?year\b|\byear[\s-]+(?:earlier|before|ago)\b", re.I)
_SOURCED_BY = re.compile(r"\[[FN]\d")
_RATIO_X = re.compile(r"FY(\d{4}) (-?[\d.,]+)x")


def _known_as(x: float, tol: float, kind: str, s: dict, ratios: str) -> list[str]:
    """What a flagged figure is in the data the writer was given: a metric's value, or one of its key ratios. The
    sentence may just name it in a way we don't recognise, and a hint with only other values would break a right figure."""
    if kind == "dollar":
        return [f"{k}{_fy(y)}" for k, v in s.items() for y, val in v.items() if abs(x - abs(val)) <= tol][-3:]
    return [f"{line.split(': ')[0]}{_fy(y)}" for line in ratios.splitlines() for y, v in (_RATIO_X if kind == "times" else _RATIO).findall(line)
            if abs(x - abs(float(v.replace(",", "")))) <= tol][-3:]


def check_figures(memo: str, financial_metrics: dict, contexts: list[str],
                  matches: list | None = None) -> tuple[float | None, list[dict]]:
    """(share of checked $, % and x figures that are right, problems). A problem is {raw, sentence, expected, known_as}:
    expected lists what the inputs give for the metrics/years its sentence names ([] when nothing supports it at all),
    known_as what the figure itself is in the inputs (_known_as).
    Figures in scenario/stress-test sentences are hypothetical, so they're skipped. Score is None with no figures.
    A multiple ("3.1x") is only checked when its own clause names both sides of the ratio.
    `matches` collects (end position, label) of each figure that equals a value its sentence names (for citations)."""
    s = _series(financial_metrics)
    # For a figure whose context names no metric: anything in the data, any year. Lenient on purpose: flagging a
    # true number makes the revision delete it, which is worse than letting one through.
    years = sorted({y for v in s.values() for y in v})
    core = [v for k, v in s.items() if k not in CREDIT]
    same_year = [[v.get(y, v.get("latest")) for v in core if v.get(y, v.get("latest"))] for y in years]
    pool = {"dollar": [x for v in s.values() for x in v.values()],
            "pct": [a / b * 100 for vals in same_year for a, b in permutations(vals, 2) if b]
            + [(b / a - 1) * 100 for v in core for a, b in combinations(v.values(), 2) if a]}
    quoted = {"dollar": [v for c in contexts for _, v, _ in dollar_amounts(c)],  # the analysts' own figures
              "pct": [v for c in contexts for _, v, _ in percents(c)]}
    price = (financial_metrics or {}).get("Market Cap")  # its source line carries the share price
    quoted["dollar"] += [v for _, v, _ in dollar_amounts(price.get("source") or "")] if isinstance(price, dict) else []
    ratios = key_ratios(financial_metrics)

    def near(x, tol, vals):
        return any(abs(x - abs(v)) <= tol for v in vals)

    figures = [(m, "dollar", _num(m.group(1), m.group(2))) for m in _DOLLAR.finditer(memo or "")]
    figures += [(m, "pct", _num(m.group(1), None)) for m in _PCT.finditer(memo or "")]
    checked, problems = 0, []
    for m, kind, (x, tol) in sorted(figures, key=lambda f: f[0].start()):
        exact = tol
        tol = max(tol, 0.01 * x)  # "165%" for 165.6%: writers round down as often as to the nearest unit
        if _APPROX.search(memo[max(0, m.start() - 16):m.start()]):
            tol = max(tol, 0.05 * x)  # "around the low-30% range" for 31.3%
        sentence = _sentence(memo, m.start())
        if _SCENARIO.search(sentence):
            continue
        checked += 1
        in_notes = near(x, tol, quoted[kind])
        if in_notes and matches is None:
            continue
        # A short list item ("- FY2021: 10.3%") gets its metric from the parent bullet; a full sentence never does,
        # since a neighbouring line's metric would make the hint confidently wrong.
        short = len(re.sub(r"[*_`#|\-\s]", "", sentence)) < 30
        context = f"{_parent(memo, m.start(), s)} {sentence}" if short and not _named(sentence, s) else sentence
        cands = _candidates(context, _clause(memo, m.start(), sentence), kind, s)
        if kind == "pct" and not _GROWTH.search(context) and all(" growth " in c[0] for c in cands):
            cands = []  # a ratio to something we don't recognise: a growth rate would be a confidently wrong hint
        if cands:
            if "margin" in _clause(memo, m.start(), sentence).lower():  # "margin rose from 51%": a margin, not a growth rate
                cands = [c for c in cands if " / Revenue" in c[0]] or cands
            before = memo[max(0, m.start() - 30):m.start()]
            # "margin above 35%" is about a margin, not any growth rate that happens to exceed 35%
            bound = [v for lbl, v in cands if " / Revenue" in lbl] if "margin" in sentence.lower() else [v for _, v in cands]
            equal = [c for c in cands if near(x, tol, [c[1]])]
            if kind == "pct" and _wrong_way(_clause(memo, m.start(), sentence), equal, s):
                problems.append({"raw": m.group(0), "sentence": sentence[:240],
                                 "expected": [f"{label} = {v:+.1f}%" for label, v in equal[:4]]})
                continue
            if equal and matches is not None:
                # The metric itself before a sum that happens to equal it (free cash flow = operating cash flow - capex)
                matches.append((m.end(), min(equal, key=lambda c: (c[0].split(" (FY")[0] not in s, abs(abs(c[1]) - x)))[0]))
            ok = bool(equal) or in_notes \
                or (_AT_LEAST.search(before) and any(abs(v) >= x - tol for v in bound)) \
                or (_AT_MOST.search(before) and any(abs(v) <= x + tol for v in bound))
        else:
            ok = in_notes or near(x, tol, pool[kind])  # the sentence names no metric: anywhere in the data will do
        if not ok:
            fmt = (lambda v: f"{v:.1f}%") if kind == "pct" else _money
            # Most likely meaning first: growth when the sentence talks about change, margins when it says
            # "margin", other ratios when it's a plain percentage, then the closest value.
            margin, growth = "margin" in context.lower(), bool(_GROWTH.search(context))

            def likely(c):
                return (not ((growth and ("growth" in c[0] or "change in" in c[0])) or (margin and " / Revenue" in c[0])
                             or (kind == "pct" and not growth and not margin and " / " in c[0])),
                        abs(abs(c[1]) - x))
            closest = sorted(cands, key=likely)[:4]
            problems.append({"raw": m.group(0), "sentence": sentence[:240],
                             "expected": [f"{label} = {fmt(v)}" for label, v in closest],
                             "known_as": _known_as(x, exact, kind, s, ratios)})
    for m in _TIMES.finditer(memo or ""):
        x, tol = _num(m.group(1), None)
        sentence = _sentence(memo, m.start())
        if _SCENARIO.search(sentence):
            continue
        clause = _clause(memo, m.start(), sentence)
        multiples = [(lbl, v / 100) for lbl, v in _candidates(sentence, clause, "pct", s) if " / " in lbl]
        # The ratio its clause names before one that happens to equal it (AAL: debt due / interest is 2.1x too), then the latest year
        named = set(_named(clause, s))
        own = [c for c in multiples if set(c[0].split(" (FY")[0].split(" / ")) <= named
               and not (re.search(r"coverage|current\s+ratio", clause, re.I)  # these two names fix which side is on top
                        and c[0].startswith(("Interest Expense / EBITDA", "Current Liabilities / Current Assets")))]
        equal = [c[0] for c in own if near(x, tol, [c[1]])] or [c[0] for c in multiples if near(x, tol, [c[1]])]
        if equal and matches is not None:
            matches.append((m.end(), equal[-1]))
        before = memo[max(0, m.start() - 30):m.start()]
        # Net debt isn't a metric we have, "\u2265 1.5x" is a proposed covenant, and a cited passage has its own figures
        if not own or re.search(r"\bnet[\s-]+debt\b", _DASHES.sub("-", clause), re.I) or re.search(r"[\u2265\u2264]\W*$", before) \
                or _SOURCED_BY.search(sentence):
            continue
        checked += 1
        near_x = max(tol, (0.05 if _APPROX.search(before) else 0.01) * x)
        if not (near(x, near_x, [v for _, v in own]) or (_AT_LEAST.search(before) and any(abs(v) >= x - tol for _, v in own))
                or (_AT_MOST.search(before) and any(abs(v) <= x + tol for _, v in own))):
            # The latest year first: the figure is usually another ratio, so the closest value would be a random old year
            closest = sorted(sorted(own, key=lambda c: abs(abs(c[1]) - x)), key=lambda c: c[0][-7:], reverse=True)[:4]
            problems.append({"raw": m.group(0), "sentence": sentence[:240], "expected": [f"{lbl} = {v:.2f}x" for lbl, v in closest],
                             "known_as": _known_as(x, tol, "times", s, ratios)})
    if not checked:
        return None, []
    return (checked - len(problems)) / checked, problems


# Topic -> the metrics that could support a claim about it
_NEEDS = [(re.compile(r"\b(interest coverage|debt[- ]service|service (?:its |the )?debt|debt obligations)\b", re.I),
           ("Interest Expense", "Operating Cash Flow")),
          (re.compile(r"\b(cash[- ]flows?|cash generation|cash[- ]generati\w+|cash burn)\b", re.I), ("Operating Cash Flow",)),
          (re.compile(r"\b(liquidity|cash (?:balance|position|reserves?|on hand))\b", re.I), ("Cash",)),
          (re.compile(r"\bcurrent (?:ratio|assets|liabilities)\b", re.I), ("Current Assets", "Current Liabilities")),
          (re.compile(r"\b(?:near[- ]term|upcoming) (?:debt )?maturities\b", re.I), ("Debt Due in 12 Months",))]
_ADMITS = re.compile(r"\b(not|no|un\w+able|unknown|absen\w+|missing|lack\w*|cannot|without|n/a|requir\w*|request\w*|obtain|"
                     r"provide|monitor\w*|covenant\w*|subject to|should|if)\b", re.I)


_NONE = re.compile(r"\b(?:absence of|lack of|no|without)\s+(?:any\s+)?(" + _ALIAS.pattern + ")", re.I)
_DATA = re.compile(r"\b(?:data|figures?|report\w*|disclos\w*|available|unavailable|information|provided)\b", re.I)


def missing_data_claims(memo: str, financial_metrics: dict) -> list[str]:
    """Sentences that judge cash, cash flow or debt service although the data for it is missing and that don't say so.
    Only for metrics that were looked up and not found: reports without these rows aren't checked."""
    s = _series(financial_metrics)
    gone = {k for k in CREDIT if k in (financial_metrics or {}) and k not in s}
    out = []
    for topic, needs in _NEEDS if gone else []:
        if not all(k in gone for k in needs):
            continue
        for m in topic.finditer(memo or ""):
            sentence = _sentence(memo, m.start())
            if not sentence.startswith("#") and not _ADMITS.search(sentence) and sentence not in out:
                out.append(sentence)
    for m in _NONE.finditer(_DASHES.sub("-", memo or "")) if gone else ():  # "the absence of short-term investments": not reported isn't none
        sentence = _sentence(memo, m.start())
        if set(_WORDS[re.sub(r"[\s-]+", " ", m[1].lower())]) <= gone and not _DATA.search(sentence) and sentence not in out:
            out.append(sentence)
    return out


# A comparison with a standard nobody supplied: "above typical covenant thresholds", "below industry averages",
# "low relative to peers". The bank's own proposals ("covenant: coverage of at least 4.0x") have no such adjective.
_GAP = r"(?:[\s-]+[\w.%$×]+){0,3}?[\s-]+"
_THAN = r"\b(?:above|below|beyond|exceed\w*|within|outside|than|versus|vs\.?|in line with|relative to|compared (?:with|to))"
_NORM = r"(?:threshold|covenant|benchmark|norm|average|median|comfort|level|range|standard|margin|ratio|multiple)s?\b"
_STANDARD = re.compile(
    _THAN + _GAP + r"(?:typical|common|conventional|customary|normal|usual|standard|industry|sector|peer|investment[\s-]grade|"
    r"high[\s-]leverage)" + _GAP + _NORM
    + "|" + _THAN + _GAP + r"(?:threshold|benchmark|level|range)s?\s+(?:commonly|typically|usually|normally)\b"
    + "|" + _THAN + r"(?:[\s-]+(?:its|the|industry|sector|most|other|many))*[\s-]+peers\b", re.I)
_SOURCED = re.compile(r"\b(?:no|not|without|cannot|unavailable)\b|\[[FN]\d", re.I)  # says there is none, or cites one
_TURNED = re.compile(r"\b(first(?:[\s-]+time)?[\s-]+(?:positive|profit\w*)|(?:turned|returned to)[\s-]+(?:positive|profit\w*))", re.I)
_ALWAYS = re.compile(r"\b(?:(?:each|every)\s+(?:fiscal\s+)?year|year\s+after\s+year|consecutively|stead(?:y|ily)|consistently|continuously|uninterrupted)\b", re.I)
_UP = re.compile(r"\b(?:improv\w*|grow\w*|grew|ris(?:e|es|en|ing)|rose|increas\w*|climb\w*|expan\w*|strengthen\w*)\b", re.I)
_DOWN = re.compile(r"\b(?:fell|fall\w*|declin\w*|decreas\w*|deteriorat\w*|shr[aiu]nk\w*|contract\w*|worsen\w*|weaken\w*)\b", re.I)
_SIGNED = ("Net Income", "EBITDA", "Operating Cash Flow", "Free Cash Flow")


def unsupported_claims(text: str, financial_metrics: dict) -> list[tuple[str, str]]:
    """(sentence, how to fix it) for claims without a wrong figure in them that the inputs still don't support: outside
    standards, and "turned positive in FY2025" when the year before was positive too."""
    s = _series(financial_metrics)
    flat = _DASHES.sub("-", text or "").replace("*", " ")  # one character for one: positions still fit `text`
    out = {}
    for m in _STANDARD.finditer(flat):
        sentence = _sentence(text, m.start())
        if not _SOURCED.search(sentence):
            out[sentence] = "the inputs give no such standard. Remove the comparison and keep the company's own figure."
    for m in _TURNED.finditer(flat):
        sentence = _sentence(text, m.start())
        clause = _clause(text, m.start(), sentence)
        if re.search(r"\b(?:since|recent\w*|not|if)\b", clause, re.I) and not _YEAR.search(clause):
            continue
        names = [k for k in _named(clause, s) if k in _SIGNED] or (["Net Income"] if "profit" in m[0].lower() and "Net Income" in s else [])
        for name in names:
            years = sorted(y for y in s[name] if y != "latest")
            year = next((y for y in _YEAR.findall(clause) if y in years), years[-1] if years else "")
            before = [y for y in years if y < year and s[name][y] > 0]
            if not m[0].lower().startswith("first"):
                before = [y for y in before if y == str(int(year) - 1)]
            if before:
                out[sentence] = (f"{name} was already positive in " + " and ".join(f"FY{y} ({_money(s[name][y])})" for y in before)
                                 + ". Correct or remove this claim.")
    for m in _ALWAYS.finditer(flat):  # "profitability has improved each year" when one year went the other way
        sentence = _sentence(text, m.start())
        clause = _clause(text, m.start(), sentence)
        up = bool(_UP.search(clause))
        if up == bool(_DOWN.search(clause)):
            continue
        for name in _named(clause, s) or (["Net Income"] if "profitab" in clause.lower() and "Net Income" in s else []):
            values = {y: v for y, v in s[name].items() if y != "latest"}
            if "margin" in clause.lower() and "Revenue" in s:
                name, values = f"{name} / Revenue", {y: v / s["Revenue"][y] for y, v in values.items() if s["Revenue"].get(y)}
            span = [y for y in _YEAR.findall(sentence) if y in values]
            if len(set(span)) > 1:
                values = {y: v for y, v in values.items() if min(span) <= y <= max(span)}
            years = sorted(values)
            if len(years) < 3 or min(values.values()) <= 0:  # too short to be a trend; a loss that "improves" has a rising value
                continue
            broke = [b for a, b in zip(years, years[1:]) if (values[b] < values[a] if up else values[b] > values[a])]
            if broke:
                out[sentence] = f"{name} {'fell' if up else 'rose'} in {' and '.join('FY' + y for y in broke)}. Correct or remove this claim."
    return list(out.items())


def hedged_verdict(memo: str) -> str | None:
    """"Approve with Review" or "Review - Conditional Approval": two verdicts at once, which readers and the site's badge take
    for the first one. Only the opening words count: a later "subject to covenant review" is a condition, not a verdict."""
    m = re.search(r"^#+\s*(?:\d+\.\s*)?Final Underwriting Recommendation.*\n\s*(.{0,120})", memo or "", re.I | re.M)
    pair = m and re.search(r"\b(approv\w*|review|declin\w*)\W+(?:\w+\W+)?(approv\w*|review|declin\w*)\b", m[1], re.I)
    return pair[0] if pair and pair[1][:5].lower() != pair[2][:5].lower() else None


def headings_present(memo: str) -> float:
    # Numbered headings ("## 4. Final ...") count, as in the frontend's verdict parser.
    return sum(bool(re.search(rf"^#+\s*(\d+\.\s*)?{re.escape(h)}", memo or "", re.I | re.M))
               for h in HEADINGS) / len(HEADINGS)


def verdict_from_memo(memo: str | None) -> str | None:
    """Python port of verdictFromMemo in finsight-web/lib/finance.ts; keep the two in sync."""
    if not memo:
        return None
    m = re.search(r"#+\s*(\d+\.\s*)?Final Underwriting Recommendation", memo, re.I)
    if not m:
        return None
    body = "\n".join(memo[m.start():].split("\n")[1:])  # skip the heading, which lists all three options
    hit = re.search(r"\b(approve|approved|approval|decline|declined|review)\b", body, re.I)
    if not hit:
        return None
    w = hit.group(1).lower()
    return "Approve" if w.startswith("appro") else "Decline" if w.startswith("decl") else "Review"

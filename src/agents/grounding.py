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
_DOLLAR = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s*(trillion|billion|million|thousand|tn|bn|mm|[tbmk])?\b", re.I)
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
    latest = [vals[-1] for vals in series.values()]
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
    "Net Income": ("net income", "net profit", "net earnings", "net margin", "profit margin"),
    "EBITDA": ("ebitda",),
    "Total Assets": ("total assets", "assets", "asset"),
    "Total Liabilities": ("liabilities", "liability", "debt"),
    "Stockholders Equity": ("equity", "net worth", "book value"),
    "Market Cap": ("market cap", "market capitalization", "market value"),
}
_YEAR = re.compile(r"\b(?:FY\s?|fiscal\s+(?:year\s+)?)?(20\d\d)\b", re.I)
# Hypotheticals and proposed terms (covenants, targets) aren't claims about the data, so they aren't checked.
_SCENARIO = re.compile(r"\b(scenario|stress|sensitivity|hypothetical|assum\w*|simulat\w*|what[- ]if|shock|downside case|"
                       r"covenant\w*|minimum|maximum|target\w*|threshold\w*|trigger\w*|pro forma)\b", re.I)
_APPROX = re.compile(r"(around|roughly|about|approximately|nearly|almost|~|≈|low|mid|high)[\s\-\u2010-\u2015*]*\$?$", re.I)
_AT_LEAST = re.compile(r"(above|over|more than|greater than|exceed(?:s|ing)?|at least|north of|>)\W*(?:roughly|about|around|approximately|nearly|~|≈)?\s*\$?$", re.I)
_AT_MOST = re.compile(r"(below|under|less than|lower than|at most|<)\W*(?:roughly|about|around|approximately|nearly|~|≈)?\s*\$?$", re.I)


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


def _money(v: float) -> str:
    for unit, scale in (("T", 1e12), ("B", 1e9), ("M", 1e6)):
        if abs(v) >= scale:
            return f"${v / scale:,.1f}{unit}"
    return f"${v:,.0f}"


def key_ratios(financial_metrics: dict) -> str:
    """Exact ratios by fiscal year for the underwriter's prompt, so it quotes them instead of computing its own."""
    s = _series(financial_metrics)
    lines = []

    def ratio(name, a, b, as_x=False):
        if a in s and b in s:
            vals = {y: s[a][y] / s[b][y] * 100 for y in sorted(s[a]) if y in s[b] and s[b][y] and y != "latest"}
            if vals:
                lines.append(f"{name}: " + ", ".join(
                    f"FY{y} {v / 100:.2f}x ({v:.1f}%)" if as_x else f"FY{y} {v:.1f}%" for y, v in vals.items()))

    def growth(name, a):
        ys = sorted(y for y in s.get(a, {}) if y != "latest")
        vals = [(y0, y1, (s[a][y1] / s[a][y0] - 1) * 100) for y0, y1 in zip(ys, ys[1:]) if s[a][y0]]
        if vals:
            lines.append(f"{name}: " + ", ".join(f"FY{y0}→FY{y1} {v:+.1f}%" for y0, y1, v in vals))

    ratio("Net margin (Net Income / Revenue)", "Net Income", "Revenue")
    ratio("EBITDA margin (EBITDA / Revenue)", "EBITDA", "Revenue")
    ratio("Liabilities / Equity", "Total Liabilities", "Stockholders Equity", as_x=True)
    ratio("Liabilities / Assets", "Total Liabilities", "Total Assets")
    growth("Revenue growth", "Revenue")
    growth("Net income growth", "Net Income")
    return "\n".join(lines) or "Not available."


def _sentence(text: str, start: int) -> str:
    """The sentence (or table row) around position `start`; a full stop before a digit isn't a sentence end."""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", start)
    line = text[line_start:line_end if line_end >= 0 else len(text)]
    pos = start - line_start
    ends = [m.end() for m in re.finditer(r"[.!?](?!\d)\s+", line)]
    begin = max([e for e in ends if e <= pos], default=0)
    end = min([e for e in ends if e > pos], default=len(line))
    return line[begin:end].strip()


_CLAUSE_BREAK = re.compile(r",\s|[;()|]|\b(?:and|while|whereas|but)\b", re.I)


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
                     r"yoy|year[- ]over[- ]year|cagr|doubl\w*|contract\w*|expan\w*)\b", re.I)


def _named(text: str, s: dict) -> list[str]:
    low = _DASHES.sub("-", text.lower())
    return [k for k, words in ALIASES.items() if k in s and any(
        re.search(r"\b" + re.escape(w).replace(r"\ ", r"[\s-]+") + r"\b", low) for w in words)]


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


def check_figures(memo: str, financial_metrics: dict, contexts: list[str]) -> tuple[float | None, list[dict]]:
    """(share of checked $ and % figures that are right, problems). A problem is {raw, sentence, expected}: expected
    lists what the inputs give for the metrics/years its sentence names ([] when nothing supports it at all).
    Figures in scenario/stress-test sentences are hypothetical, so they're skipped. Score is None with no figures."""
    s = _series(financial_metrics)
    # For a figure whose context names no metric: anything in the data, any year. Lenient on purpose: flagging a
    # true number makes the revision delete it, which is worse than letting one through.
    years = sorted({y for v in s.values() for y in v})
    same_year = [[v.get(y, v.get("latest")) for v in s.values() if v.get(y, v.get("latest"))] for y in years]
    pool = {"dollar": [x for v in s.values() for x in v.values()],
            "pct": [a / b * 100 for vals in same_year for a, b in permutations(vals, 2) if b]
            + [(b / a - 1) * 100 for v in s.values() for a, b in combinations(v.values(), 2) if a]}
    quoted = {"dollar": [v for c in contexts for _, v, _ in dollar_amounts(c)],  # the analysts' own figures
              "pct": [v for c in contexts for _, v, _ in percents(c)]}

    def near(x, tol, vals):
        return any(abs(x - abs(v)) <= tol for v in vals)

    figures = [(m, "dollar", _num(m.group(1), m.group(2))) for m in _DOLLAR.finditer(memo or "")]
    figures += [(m, "pct", _num(m.group(1), None)) for m in _PCT.finditer(memo or "")]
    checked, problems = 0, []
    for m, kind, (x, tol) in sorted(figures, key=lambda f: f[0].start()):
        tol = max(tol, 0.01 * x)  # "165%" for 165.6%: writers round down as often as to the nearest unit
        if _APPROX.search(memo[max(0, m.start() - 16):m.start()]):
            tol = max(tol, 0.05 * x)  # "around the low-30% range" for 31.3%
        sentence = _sentence(memo, m.start())
        if _SCENARIO.search(sentence):
            continue
        checked += 1
        if near(x, tol, quoted[kind]):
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
            ok = near(x, tol, [v for _, v in cands]) \
                or (_AT_LEAST.search(before) and any(abs(v) >= x - tol for v in bound)) \
                or (_AT_MOST.search(before) and any(abs(v) <= x + tol for v in bound))
        else:
            ok = near(x, tol, pool[kind])  # the sentence names no metric: anywhere in the data will do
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
                             "expected": [f"{label} = {fmt(v)}" for label, v in closest]})
    if not checked:
        return None, []
    return (checked - len(problems)) / checked, problems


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

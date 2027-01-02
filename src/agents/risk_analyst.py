# src/agents/risk_analyst.py
import json
import gc
import threading
import time
from datetime import date

import requests

from src.agents.grounding import CREDIT, LIQUIDITY, unsupported_claims
from src.agents.state import AgentState
from src.mcp.tools.edgar_client import edgar_client
from config.settings import settings
from config.logger import setup_logger
from config.llm import chat
from config.telemetry import pmap, span, step
from config.cache import TTLCache
import re
from bs4 import BeautifulSoup

logger = setup_logger(__name__)

IDENTITY = settings.edgar_identity

# Each metric tries several tags, because companies tag the same thing differently.
# (label, source, [tags in priority order], is_flow)
METRICS = [
    ("Revenue", "SEC XBRL Income Statement",
     ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
      "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"], True),
    ("Net Income", "SEC XBRL Income Statement", ["NetIncomeLoss", "ProfitLoss"], True),
    ("Total Assets", "SEC XBRL Balance Sheet", ["Assets"], False),
    ("Total Liabilities", "SEC XBRL Balance Sheet", ["Liabilities"], False),
    ("Stockholders Equity", "SEC XBRL Balance Sheet",
     ["StockholdersEquity",
      "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"], False),
]

_session = requests.Session()
# cik -> XBRL metrics, for the analysed company and its peers (peers repeat across runs). XBRL only changes when
# the company files; Market Cap is never cached. Re-run (fresh) skips the lookup but refreshes the entry.
_cache = TTLCache(maxsize=128, ttl=6 * 3600)

SEC_GAP = 0.12  # SEC fair access allows 10 requests/s; the parallel XBRL and peer fetches share this pace
_sec_lock = threading.Lock()
_sec_next = 0.0


def _get(url: str, **kw):
    """_session.get, paced for sec.gov hosts so parallel fetches stay under SEC's rate limit."""
    global _sec_next
    if "sec.gov" in url:
        with _sec_lock:
            now = time.monotonic()
            wait = _sec_next - now
            _sec_next = max(_sec_next, now) + SEC_GAP
        if wait > 0:
            time.sleep(wait)
    return _session.get(url, **kw)


HISTORY_YEARS = 5


def _annual_series(rows: list, is_flow: bool) -> list:
    """Last HISTORY_YEARS annual values, oldest first: [{"fy", "end", "val"}].
    One row per period end; restatements resolve to the latest filing."""
    by_end = {}
    for x in rows:
        if x.get("form") not in ("10-K", "10-K/A") or x.get("fp") != "FY":
            continue
        if is_flow:  # keep only ~12-month periods, not stray quarters
            try:
                days = (date.fromisoformat(x["end"]) - date.fromisoformat(x["start"])).days
            except Exception:
                continue
            if not 350 <= days <= 380:
                continue
        prev = by_end.get(x["end"])
        if prev is None or x.get("filed", "") >= prev.get("filed", ""):
            by_end[x["end"]] = x
    ends = sorted(by_end)[-HISTORY_YEARS:]
    return [{"fy": e[:4], "end": e, "val": by_end[e]["val"]} for e in ends]


@step("sec.xbrl_concept")
def _fetch_concept(cik: int, tag: str, is_flow: bool) -> list:
    """Annual (10-K, full-year) USD series for one tag. Response is a few KB."""
    url = f"https://data.sec.gov/api/xbrl/companyconcept/CIK{int(cik):010d}/us-gaap/{tag}.json"
    r = _get(url, headers={"User-Agent": IDENTITY}, timeout=20)
    if r.status_code != 200:
        return []
    rows = r.json().get("units", {}).get("USD", [])
    if not isinstance(rows, list) or not rows:
       logger.warning(f"SEC XBRL {tag}: empty payload for CIK {cik}")
       return []
    return _annual_series(rows, is_flow)


# EBITDA isn't a GAAP tag, so it's derived: operating income + D&A.
DA_TAGS = ["DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
           "DepreciationAndAmortization", "DepreciationAmortizationAndOther", "Depreciation"]


def _ebitda(cik: int) -> dict:
    op, da = [], {}
    try:
        op = _fetch_concept(cik, "OperatingIncomeLoss", True)
        for tag in DA_TAGS if op else []:
            s = _fetch_concept(cik, tag, True)
            if s and s[-1]["end"] == op[-1]["end"]:  # skip stale tags (AAPL's DepreciationAndAmortization ends in 2016)
                da = {p["end"]: p["val"] for p in s}
                break
    except Exception as e:
        logger.warning(f"EBITDA fetch failed for CIK {cik}: {e}")
    series = [{**p, "val": p["val"] + da[p["end"]]} for p in op if p["end"] in da]
    return {"value": _fmt(series[-1]["val"] if series else None),
            "source": "Derived: SEC XBRL operating income + depreciation & amortization", "history": series}


@step("market_cap")
def _market_cap(cik: int, symbol: str | None) -> dict:
    """Latest SEC shares outstanding x last traded price. Not cached: the price moves."""
    out = {"value": "N/A", "source": "Shares outstanding (SEC) x last price (Yahoo Finance)", "history": []}
    if not symbol:
        return out
    try:
        shares = None
        # dei is the 10-K/10-Q cover page; multi-class filers (GOOGL) only report it per class, so fall back to us-gaap
        for tax, tag in (("dei", "EntityCommonStockSharesOutstanding"), ("us-gaap", "CommonStockSharesOutstanding")):
            r = _get(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{int(cik):010d}/{tax}/{tag}.json",
                             headers={"User-Agent": IDENTITY}, timeout=20)
            rows = r.json().get("units", {}).get("shares", []) if r.status_code == 200 else []
            if rows:
                shares = max(rows, key=lambda x: (x["end"], x.get("filed", "")))
                break
        if not shares:
            return out
        r = _get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol.replace('.', '-')}",
                         params={"range": "1d", "interval": "1d"}, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        meta = r.json()["chart"]["result"][0]["meta"]
        if meta.get("currency") != "USD" or not meta.get("regularMarketPrice"):
            return out
        price, as_of = meta["regularMarketPrice"], date.fromtimestamp(meta["regularMarketTime"]).isoformat()
        # Multi-class filers (BRK) report one class's count against another class's price; the SEC public
        # float (non-affiliate value, usually most of the cap) catches that, so show N/A rather than a wrong number.
        r = _get(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{int(cik):010d}/dei/EntityPublicFloat.json",
                         headers={"User-Agent": IDENTITY}, timeout=20)
        floats = r.json().get("units", {}).get("USD", []) if r.status_code == 200 else []
        if floats and shares["val"] * price < 0.2 * max(floats, key=lambda x: x["end"])["val"]:
            logger.warning(f"Market cap for {symbol} fails the public-float check; share classes likely mismatched.")
            return out
        return {"value": _fmt(shares["val"] * price), "as_of": as_of, "history": [],
                "source": f"{shares['val']:,} shares (SEC, {shares['end']}) x ${price:,.2f} ({symbol}, Yahoo Finance, {as_of})"}
    except Exception as e:
        logger.warning(f"Market cap failed for {symbol}: {e}")
        return out


def _fmt(v):
    return f"${v:,.0f}" if v is not None else "N/A"

def _sec_get(url: str) -> str:
    r = _get(url, headers={"User-Agent": IDENTITY}, timeout=20)
    r.raise_for_status()
    return r.text


def _parse_num(s: str):
    s = s.replace("$", "").replace(",", "").strip()
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()").strip()
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


def _statement_rows(url: str) -> dict:
    """{label_lower: first numeric value, scaled to dollars} for one statement page."""
    soup = BeautifulSoup(_sec_get(url), "html.parser")
    head = soup.get_text(" ", strip=True)[:500].lower()
    scale = 1_000_000 if "in millions" in head else 1_000 if "in thousands" in head else 1
    rows = {}
    for tr in soup.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
        if len(cells) < 2:
            continue
        label = cells[0].lower().strip()
        for c in cells[1:]:
            v = _parse_num(c)
            if v is not None:
                rows.setdefault(label, v * scale)
                break
    return rows


def _pick(rows: dict, patterns: list):
    for pat in patterns:
        for label, v in rows.items():
            if re.match(pat, label):
                return v
    return None


@step("sec.filing_pages")
def _metrics_from_filing_pages(ticker: str) -> dict:
    company, filing = edgar_client.get_latest_10k_filing(ticker)
    base = (f"https://www.sec.gov/Archives/edgar/data/{int(company.cik)}/"
            f"{filing.accession_no.replace('-', '')}/")

    summary = BeautifulSoup(_sec_get(base + "FilingSummary.xml"), "html.parser")
    pages = {}
    for rep in summary.find_all("report"):
        name_tag, file_tag = rep.find("shortname"), rep.find("htmlfilename")
        if not name_tag or not file_tag:
            continue
        name = name_tag.get_text().lower()
        if "parenthetical" in name or "comprehensive" in name:
            continue
        url = base + file_tag.get_text(strip=True)
        if re.search(r"balance sheet|financial position|financial condition", name):
            pages.setdefault("bs", url)
        elif re.search(r"statements? of (income|operations|earnings)|income statements?", name):
            pages.setdefault("is", url)

    bs = _statement_rows(pages["bs"]) if "bs" in pages else {}
    inc = _statement_rows(pages["is"]) if "is" in pages else {}

    revenue = _pick(inc, [r"^net (operating )?revenues?", r"^(total )?revenues?",
                          r"^(total )?net sales"])
    net_income = _pick(inc, [r"^net (income|earnings) attributable to (?!non)",
                             r"^(consolidated )?net (income|earnings)"])
    assets = _pick(bs, [r"^total assets"])
    liabilities = _pick(bs, [r"^total liabilities$"])
    equity = _pick(bs, [r"^total (shareowners|shareholders|stockholders)['’]? equity",
                        r"^equity attributable to (shareowners|shareholders|stockholders)",
                        r"^total equity"])
    total_equity = _pick(bs, [r"^total equity",
                              r"^total (shareowners|shareholders|stockholders)['’]? equity"])

    src_is, src_bs = "SEC filing income statement", "SEC filing balance sheet"
    if liabilities is None and assets is not None and total_equity is not None:
        liabilities = assets - total_equity
        src_liab = src_bs + " (derived: assets - total equity)"
    else:
        src_liab = src_bs

    return {
        "Revenue": {"value": _fmt(revenue), "source": src_is, "history": []},
        "Net Income": {"value": _fmt(net_income), "source": src_is, "history": []},
        "Total Assets": {"value": _fmt(assets), "source": src_bs, "history": []},
        "Total Liabilities": {"value": _fmt(liabilities), "source": src_liab, "history": []},
        "Stockholders Equity": {"value": _fmt(equity), "source": src_bs, "history": []},
    }

def _get_metrics(ticker: str, fresh: bool = False) -> dict:
    company = edgar_client.resolve_company(ticker)
    cik = int(company.cik)
    symbol = (getattr(company, "tickers", None) or [None])[0]
    cached = None if fresh else _cache.get(cik)
    if cached and "Total Debt" in cached:  # an entry made for a peer has no credit metrics
        return {**cached, "Market Cap": _market_cap(cik, symbol)}

    out = _xbrl_metrics(cik)
    out.update(_credit_metrics(cik, out["Total Assets"]["history"]))

    # Fallback: SEC concept API returned nothing (e.g. KO), so read the filing's statement pages
    if all(m["value"] == "N/A" for m in out.values()):
        logger.warning(f"SEC concept API returned no data for {ticker}; using filing statement pages.")
        try:
            out = _metrics_from_filing_pages(ticker)
        except Exception:
            logger.exception("Filing-page fallback failed")

    if any(m["value"] != "N/A" for m in out.values()):
        _cache.set(cik, out)
    return {**out, "Market Cap": _market_cap(cik, symbol)}


@step("peer_metrics")
def peer_metrics(ticker: str, fresh: bool = False):
    """(SEC name, XBRL metrics) for a competitor, or None. No filing-page fallback (too heavy per peer).
    Exact ticker lookup only: the fuzzy name search can return the wrong company."""
    try:
        company = edgar_client.lookup_ticker(ticker)
        cik = int(company.cik)
    except Exception:
        return None
    m = (None if fresh else _cache.get(cik)) or _xbrl_metrics(cik)
    if not any(v["history"] for v in m.values()):
        return None
    if "Total Debt" not in m:
        _cache.set(cik, m)
    m = {k: v for k, v in m.items() if k not in CREDIT}  # peers are compared on size and margins only
    return company.name, {**m, "Market Cap": _market_cap(cik, ticker.strip().upper())}


def _xbrl_metrics(cik: int) -> dict:
    def fetch(job):
        if job is None:
            return _ebitda(cik)  # longest chain (operating income, then D&A tags), so it is queued first
        tag, is_flow = job
        try:
            return _fetch_concept(cik, tag, is_flow)
        except Exception as e:
            logger.warning(f"XBRL fetch failed for {tag}: {e}")
            return []

    jobs = [(tag, is_flow) for _, _, tags, is_flow in METRICS for tag in tags]
    ebitda, *results = pmap(fetch, [None] + jobs)
    fetched = dict(zip(jobs, results))

    out = {}
    for label, source, tags, is_flow in METRICS:
        series, used = [], None
        for tag in tags:
            s = fetched[(tag, is_flow)]
            # Filers switch tags over time (NVDA's RevenueFromContract... stops in 2022), so keep the freshest series.
            if s and (not series or s[-1]["end"] > series[-1]["end"]):
                series, used = s, tag
        val = series[-1]["val"] if series else None
        out[label] = {"value": _fmt(val), "source": f"{source} (us-gaap:{used})" if series else source, "history": series}
    _fill_liabilities(out, fetched[("StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", False)])
    out["EBITDA"] = ebitda
    return out


# Debt is tagged differently by almost every filer, so it is assembled per fiscal year (see _debt).
DEBT_TAGS = ["LongTermDebtNoncurrent", "LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligations",
             "LongTermDebtAndCapitalLeaseObligationsCurrent", "LongTermDebt",
             "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "DebtLongtermAndShorttermCombinedAmount",
             "DebtAndCapitalLeaseObligations", "DebtCurrent", "ShortTermBorrowings", "CommercialPaper"]
CREDIT_TAGS = {
    "Cash": (["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"], False),
    "Interest Expense": (["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"], True),
    "Operating Cash Flow": (["NetCashProvidedByUsedInOperatingActivities",
                             "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"], True),
    "Capital Expenditure": (["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"], True),
    "Current Assets": (["AssetsCurrent"], False),
    "Current Liabilities": (["LiabilitiesCurrent"], False),
    # The first tag that fits, never a sum: several can count the same investments (AAL has only the last one)
    "Short-Term Investments": (["ShortTermInvestments", "MarketableSecuritiesCurrent", "OtherShortTermInvestments",
                                "AvailableForSaleSecuritiesDebtSecuritiesCurrent"], False),
}
MATURITY_TAGS = [f"LongTermDebtMaturitiesRepaymentsOfPrincipalIn{p}" for p in ("NextTwelveMonths", "YearTwo", "YearThree")]


def _debt(v: dict) -> float | None:
    """Total debt from one year's tags {tag: value}. Takes the most complete total: understating debt is the
    dangerous mistake in a credit memo. None when nothing is tagged."""
    lt, cur, ltl, curl, ltd, incl, combined, all_in, dcur, stb, cp = (v.get(t) for t in DEBT_TAGS)
    noncurrent = max((x for x in (lt, ltl) if x is not None), default=None)
    long_term = [x for x in (ltd, incl) if x is not None]
    long_term += [a + (b or 0) for a, b in ((lt, cur), (ltl, curl)) if a is not None]
    totals = [x for x in (combined, all_in) if x is not None]
    if long_term:
        totals.append(max(long_term) + max(stb or 0, cp or 0))
    if dcur is not None:  # DebtCurrent already includes short-term borrowings
        base = noncurrent if noncurrent is not None else ltd  # TSLA tags its non-current part as LongTermDebt
        totals.append((base or 0) + dcur)
    return max(totals, default=None)


def _debt_due(v: dict) -> float | None:
    """Debt due within 12 months from one year's tags: long-term debt maturing plus short-term borrowings (KO's
    commercial paper isn't in its maturity table). None when no long-term part is tagged."""
    long_term = next((v[t] for t in (MATURITY_TAGS[0], "LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent")
                      if t in v), None)
    totals = [v["DebtCurrent"]] if "DebtCurrent" in v else []
    if long_term is not None:
        totals.append(long_term + max(v.get("ShortTermBorrowings", 0), v.get("CommercialPaper", 0)))
    return max(totals, default=None)


def _credit_metrics(cik: int, assets: list) -> dict:
    """Cash, debt, interest, cash flow and liquidity for the balance sheet's fiscal years. A metric with no value for the latest
    year is N/A as a whole: an old figure would read as the current one."""
    jobs = [(t, False) for t in DEBT_TAGS + MATURITY_TAGS] + [(t, flow) for tags, flow in CREDIT_TAGS.values() for t in tags]

    def fetch(job):
        try:
            return {p["end"]: p["val"] for p in _fetch_concept(cik, *job)}
        except Exception as e:
            logger.warning(f"XBRL fetch failed for {job[0]}: {e}")
            return {}
    got = dict(zip([t for t, _ in jobs], pmap(fetch, jobs)))

    def metric(value_at, source):
        series = [{**p, "val": v} for p in assets if (v := value_at(p["end"])) is not None]
        if not series or series[-1]["end"] != assets[-1]["end"]:
            return {"value": "N/A", "source": source + ": not reported for the latest year", "history": []}
        return {"value": _fmt(series[-1]["val"]), "source": source, "history": series}

    out = {}
    for name, (tags, _) in CREDIT_TAGS.items():
        used = [t for t in tags if assets and assets[-1]["end"] in got[t]][:1] or tags[:1]
        out[name] = metric(lambda end: next((got[t][end] for t in used + tags if end in got[t]), None),
                           f"SEC XBRL (us-gaap:{used[0]})")
    out["Total Debt"] = metric(lambda end: _debt({t: got[t][end] for t in DEBT_TAGS if end in got[t]}),
                               "Derived: SEC XBRL long-term debt + current portion + short-term borrowings")
    ocf, capex = ({p["end"]: p["val"] for p in out[k]["history"]} for k in ("Operating Cash Flow", "Capital Expenditure"))
    out["Free Cash Flow"] = metric(lambda end: ocf[end] - capex[end] if end in ocf and end in capex else None,
                                   "Derived: SEC XBRL operating cash flow - capital expenditure")
    cash, short = ({p["end"]: p["val"] for p in out[k]["history"]} for k in ("Cash", "Short-Term Investments"))
    out["Cash and Short-Term Investments"] = metric(lambda end: cash[end] + short[end] if end in cash and end in short else None,
                                                    "Derived: SEC XBRL cash + short-term investments")
    out["Debt Due in 12 Months"] = metric(lambda end: _debt_due({t: got[t][end] for t in DEBT_TAGS + MATURITY_TAGS if end in got[t]}),
                                          "Derived: SEC XBRL long-term debt maturing within 12 months + short-term borrowings")
    out["Debt Due in Years 2-3"] = metric(
        lambda end: sum(got[t][end] for t in MATURITY_TAGS[1:]) if all(end in got[t] for t in MATURITY_TAGS[1:]) else None,
        "Derived: SEC XBRL long-term debt maturing in years two and three")
    for k in LIQUIDITY:  # the latest year and its change are all the memo uses; five years would add ~200 tokens per prompt
        out[k]["history"] = out[k]["history"][-2:]
    return {k: out[k] for k in CREDIT}


def _fill_liabilities(out: dict, total_equity: list):
    """Many filers (KO, INTC, NKE, AAL) never tag total liabilities: derive the missing years as assets - total equity.
    Total equity includes minority interests when the filer has them, else it's the stockholders' equity."""
    liab = out["Total Liabilities"]
    tagged = {p["end"]: p for p in liab["history"]}
    equity = {p["end"]: p["val"] for p in out["Stockholders Equity"]["history"] + total_equity}  # total equity wins
    series = [tagged.get(p["end"]) or {**p, "val": p["val"] - equity[p["end"]]}
              for p in out["Total Assets"]["history"] if p["end"] in tagged or p["end"] in equity]
    if not series or series[-1]["end"] in tagged:
        return
    out["Total Liabilities"] = {"value": _fmt(series[-1]["val"]), "history": series,
                                "source": liab["source"] + " (derived: assets - total equity)"}


def prompt_metrics(metrics: dict) -> str:
    """financial_metrics as compact JSON for prompts: every number kept, history as {fy: val}, no per-row end
    dates or generic source labels. About half the tokens of json.dumps(indent=2). Tolerates client-sent shapes."""
    def row(m):
        if not isinstance(m, dict):
            return m
        hist = m.get("history")
        if hist and isinstance(hist, list):
            try:
                return {"value": f"{m.get('value')} (FY{hist[-1]['fy']})", "history": {p["fy"]: p["val"] for p in hist}}
            except (TypeError, KeyError):
                pass
        return {k: v for k, v in m.items() if k != "history"}  # Market Cap / scraped: source holds shares, price, date
    return json.dumps({k: row(m) for k, m in (metrics or {}).items()}, separators=(",", ":"), default=str)


def risk_analyst_node(state: AgentState) -> dict:
    """Node 2: Quantitative Agent. Lightweight XBRL lookups, no RAG."""
    ticker = state.get("ticker")
    logger.info(f"[Quantitative Agent] Fetching audited XBRL financials for {ticker}...")
    gc.collect()  # release leftovers from the extractor before continuing

    metrics_dict = {}
    try:
        with span("risk.sec_data"):  # wall clock for the parallel XBRL requests + market cap
            metrics_dict = _get_metrics(ticker, bool(state.get("fresh")))
        if all(m["value"] == "N/A" for m in metrics_dict.values()):
            logger.warning("No structured XBRL financials found.")
    except Exception:
        logger.exception("Failed to fetch XBRL financials")

    prompt = f"""
    You are an expert commercial credit underwriter.
    Review these exact audited financial metrics for {state.get("company_name") or ticker} ({ticker}):
    {prompt_metrics(metrics_dict)}

    Write a concise, 2-paragraph analysis of their financial health, leverage, and profitability based ONLY on these numbers.
    Total Liabilities is not debt: only Total Debt is. If a value is N/A, say it is not available and don't assess it.
    Never compare with a typical, industry or peer level: none is given.
    Return a single JSON object (not an array) in this format: {{"analysis": "your summary here"}}
    """

    try:
        response = chat(
            messages=[
                {"role": "system", "content": "You are a financial API returning valid JSON."},
                {"role": "user", "content": prompt},
            ],
            response_format={"type": "json_object"},
            temperature=0.1,
        )
        raw = json.loads(response.choices[0].message.content)
        if isinstance(raw, list):
            raw = next((x for x in raw if isinstance(x, dict)), {})
        analysis = raw.get("analysis") if isinstance(raw, dict) else None
        if isinstance(analysis, (list, dict)):
            analysis = json.dumps(analysis, indent=2)
        for claim, why in unsupported_claims(analysis or "", metrics_dict):  # dropped here, or the memo would repeat it
            logger.info(f"[Quantitative Agent] Dropped a claim: {claim!r}: {why}")
            analysis = analysis.replace(claim, "").strip()

        return {
            "financial_metrics": metrics_dict,
            "risk_analysis": analysis or "No analysis provided.",
        }
    except Exception as e:
        logger.exception("Quant Agent failed")
        return {"errors": [f"Quant Agent Failed: {e}"]}
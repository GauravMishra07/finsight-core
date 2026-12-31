# src/mcp/tools/edgar_client.py
# Direct SEC client (requests only). Replaces edgartools, whose pandas/pyarrow imports cost ~100 MB of Render's 512 MB.
import gc
import html as html_lib
import re
import time
from typing import NamedTuple, Optional

import requests

from config.logger import setup_logger
from config.settings import settings
from config.telemetry import step

logger = setup_logger(__name__)

MAX_CHARS = 1_200_000    # the longest filings seen (big banks, utilities) are ~1.2M; a lower cap cuts off the debt notes
MIN_CHARS = 50_000       # real 10-Ks are far larger; rejects partial amendments

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"
VIEWER_URL = "https://www.sec.gov/cgi-bin/viewer?action=view&cik={cik}&accession_number={acc}&xbrl_type=v"


class Company(NamedTuple):
    name: str
    cik: int
    tickers: list


class Filing(NamedTuple):
    accession_no: str   # with dashes, e.g. 0000320193-24-000123
    primary_doc: str
    cik: int


def filing_links(filing: Filing) -> dict:
    """Pages a reader can open: the 10-K itself and SEC's viewer of its tagged financial statements."""
    return {"url": ARCHIVE_URL.format(cik=filing.cik, acc=filing.accession_no.replace("-", ""), doc=filing.primary_doc),
            "viewer": VIEWER_URL.format(cik=filing.cik, acc=filing.accession_no)}


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


_BLOCK = re.compile(r"/?(?:p|div|br|li|tr|table|h[1-6])", re.I)


@step("parse.strip_html")
def _strip_html(html: str) -> str:
    # ix:header is inline XBRL's hidden block (tag codes, contexts): invisible in a browser, 5-20% of the text here
    html = re.sub(r"(?is)<(script|style|ix:header)\b.*?</\1>", " ", html)
    # One line per paragraph and per table row, so the chunker cuts between them and not inside them.
    # Bare block tags first: everything after that works on ~1/8 of the page (Render has 512 MB).
    html = re.sub(r"<(/?\w+)?[^>]*>", lambda t: f"<{t[1]}>" if t[1] and _BLOCK.fullmatch(t[1]) else " ", html)
    html = re.sub(r"\s+", " ", html)
    html = re.sub(r"(?i)<table>.*?</table>", lambda t: re.sub(r"(?i)</?(?:p|div|br)>", " ", t[0]), html)
    text = html_lib.unescape(re.sub(r"<[^>]+>", "\n", html)).replace("\u200b", "")
    return re.sub(r" ?\n\s*", "\n", re.sub(r"[^\S\n]+", " ", text))


class EdgarDataClient:
    """Client for SEC EDGAR filing lookups and text extraction."""

    def __init__(self, identity: Optional[str] = None):
        """
        SEC requires a declared identity (Name + real email) as the User-Agent.
        Set EDGAR_IDENTITY in your .env and on Render.
        """
        self.identity = identity or settings.edgar_identity
        self._session = requests.Session()
        self._session.headers["User-Agent"] = self.identity
        self._tickers: Optional[list] = None   # [(TICKER, cik, title)], loaded once
        logger.info(f"Initialized SEC EDGAR client with identity: {self.identity}")

    def _get(self, url: str) -> requests.Response:
        r = self._session.get(url, timeout=30)
        r.raise_for_status()
        return r

    def _ticker_rows(self) -> list:
        if self._tickers is None:
            data = self._get(TICKERS_URL).json()
            self._tickers = [(v["ticker"].upper(), int(v["cik_str"]), v["title"]) for v in data.values()]
            del data
        return self._tickers

    def lookup_ticker(self, ticker: str) -> Company:
        """Exact ticker match only (used for peers, where a fuzzy name match could pick the wrong company)."""
        t = ticker.strip().upper()
        for sym, cik, title in self._ticker_rows():
            if sym == t:
                return Company(title, cik, [sym])
        raise ValueError(f"No SEC registered company found for ticker '{t}'.")

    def resolve_company(self, identifier: str) -> Company:
        clean = identifier.strip()
        try:
            return self.lookup_ticker(clean)
        except ValueError:
            pass

        # Fallback: company name (prefix match first, then substring). Letters and digits only, so
        # "JP Morgan Chase" matches SEC's "JPMORGAN CHASE & CO".
        q = _norm(clean)
        rows = self._ticker_rows()
        hit = q and (next((r for r in rows if _norm(r[2]).startswith(q)), None)
                     or next((r for r in rows if q in _norm(r[2])), None))
        if hit:
            return Company(hit[2], hit[1], [hit[0]])
        raise ValueError(f"No SEC registered company found for '{clean}'.")

    @step("sec.latest_10k")
    def get_latest_10k_filing(self, ticker_or_name: str):
        """
        Cheap call: returns (company, filing) without downloading the document.
        Prefers original 10-K filings; falls back to a 10-K/A only if no original exists.
        """
        company = self.resolve_company(ticker_or_name)
        logger.info(f"Resolved to company: {company.name}")

        recent = self._get(SUBMISSIONS_URL.format(cik=company.cik)).json()["filings"]["recent"]
        # Columnar and newest first, so the first match is the latest filing
        rows = list(zip(recent["form"], recent["accessionNumber"], recent["primaryDocument"]))
        del recent
        for form in ("10-K", "10-K/A"):
            hit = next((r for r in rows if r[0] == form), None)
            if hit:
                if form == "10-K/A":
                    logger.warning(f"No original 10-K for {company.name}; using latest 10-K/A.")
                return company, Filing(hit[1], hit[2], company.cik)

        logger.warning(f"No 10-K filings found for {company.name}")
        return company, None

    @step("sec.download")
    def _download(self, url: str) -> str:
        return self._get(url).text

    def _filing_text(self, filing: Filing) -> str:
        url = ARCHIVE_URL.format(cik=filing.cik, acc=filing.accession_no.replace("-", ""), doc=filing.primary_doc)
        raw = self._download(url)
        text = _strip_html(raw)
        del raw
        return text

    @step("sec.filing_text")
    def get_filing_text(self, filing) -> Optional[str]:
        """Expensive call: download + strip. Returns capped plain text or None."""
        for attempt in range(2):
            try:
                text = self._filing_text(filing)
            except Exception as e:
                logger.warning(f"Filing download failed (attempt {attempt + 1}): {e}")
                text = None

            if text and len(text) < MIN_CHARS:
                logger.warning(f"Filing returned only {len(text)} chars; too short, skipping.")
            elif text:
                if len(text) > MAX_CHARS:
                    logger.info(f"Truncated filing from {len(text)} to {MAX_CHARS} characters.")
                    text = text[:MAX_CHARS]
                else:
                    logger.info(f"Retrieved 10-K ({len(text)} characters).")
                gc.collect()
                return text
            time.sleep(2)  # brief pause before retrying, in case of throttling

        return None

    def fetch_latest_10k_text(self, ticker_or_name: str) -> Optional[str]:
        """Backward-compatible wrapper for any code still calling the old method."""
        try:
            _, filing = self.get_latest_10k_filing(ticker_or_name)
            return self.get_filing_text(filing) if filing else None
        except Exception:
            logger.exception(f"Failed to fetch 10-K for {ticker_or_name}")
            return None


edgar_client = EdgarDataClient()

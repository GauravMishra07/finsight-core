# tests/test_edgar_client.py (offline: SEC calls are stubbed)
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.mcp.tools.edgar_client import EdgarDataClient, _strip_html

TICKERS = {"0": {"cik_str": 1, "ticker": "AAA", "title": "Alpha Corp"},
           "1": {"cik_str": 2, "ticker": "BBB", "title": "Beta Holdings Inc"},
           "2": {"cik_str": 3, "ticker": "JPM", "title": "JPMORGAN CHASE & CO"}}


def _client(submissions):
    c = EdgarDataClient("test test@example.com")
    c._get = lambda url: type("R", (), {"json": lambda s: TICKERS if "company_tickers" in url else submissions})()
    return c


def _recent(forms):
    return {"filings": {"recent": {"form": forms, "accessionNumber": [f"0-0-{i}" for i in range(len(forms))],
                                   "primaryDocument": [f"d{i}.htm" for i in range(len(forms))]}}}


def test_lookup_and_name_fallback():
    c = _client(None)
    assert c.resolve_company("aaa").cik == 1
    assert c.resolve_company("beta hold").cik == 2     # name prefix
    assert c.resolve_company("holdings").cik == 2      # name substring
    assert c.resolve_company("JP MORGAN CHASE").cik == 3  # spacing and punctuation ignored
    assert c.resolve_company("jpmorgan chase & co.").cik == 3
    for bad in ("&", "zzz corp"):                      # punctuation alone must not match everything
        try:
            c.resolve_company(bad)
            assert False, bad
        except ValueError:
            pass
    try:
        c.lookup_ticker("beta")                        # exact only
        assert False
    except ValueError:
        pass


def test_latest_10k_prefers_original_over_amendment():
    _, f = _client(_recent(["8-K", "10-K/A", "10-K", "10-K"])).get_latest_10k_filing("AAA")
    assert (f.accession_no, f.primary_doc) == ("0-0-2", "d2.htm")


def test_falls_back_to_amendment_then_none():
    assert _client(_recent(["8-K", "10-K/A"])).get_latest_10k_filing("AAA")[1].accession_no == "0-0-1"
    assert _client(_recent(["8-K"])).get_latest_10k_filing("AAA")[1] is None



def test_strip_html_drops_hidden_xbrl_and_decodes():
    html = ('<div style="display:none"><ix:header><ix:hidden>0000006201 us-gaap:SecuredDebtMember</ix:hidden></ix:header></div>'
            '<style>p{}</style><p>Debt was&#160;<ix:nonFraction name="us-gaap:Debt">$4</ix:nonFraction> billion</p>'
            '<p>rates &lt;5%\n &#8211; AT&amp;T</p>'
            '<table><tr><td><div>2026</div></td><td><p>$</p></td><td>3,641</td></tr><tr><td>2027</td><td>4,455</td></tr></table>')
    # a paragraph or a table row is one line: the chunker splits on newlines
    assert _strip_html(html).strip() == "Debt was $4 billion\nrates <5% \u2013 AT&T\n2026 $ 3,641\n2027 4,455"


if __name__ == "__main__":
    test_strip_html_drops_hidden_xbrl_and_decodes()
    test_lookup_and_name_fallback()
    test_latest_10k_prefers_original_over_amendment()
    test_falls_back_to_amendment_then_none()
    print("ok")

# src/agents/macro_reviewer.py
import re
import json

from ddgs import DDGS
from config.llm import chat

from src.agents.state import AgentState
from src.rag.embedder import embedder
from src.rag.vector_store import vector_store
from src.mcp.tools.edgar_client import edgar_client
from src.agents.citations import check_markers, label, strip_markers
from src.agents.risk_analyst import peer_metrics
from config.settings import settings
from config.logger import setup_logger
from config.telemetry import pmap, span, step

logger = setup_logger(__name__)

_name_cache: dict = {}


def _company_name(ticker: str) -> str:
    """'COSTCO WHOLESALE CORP /NEW' -> 'Costco Wholesale Corp'. Falls back to the ticker."""
    key = ticker.upper()
    if key in _name_cache:
        return _name_cache[key]
    try:
        name = edgar_client.resolve_company(ticker).name or ticker
    except Exception:
        logger.warning(f"Could not resolve company name for {ticker}; using ticker in news search.")
        name = ticker
    name = re.sub(r"\s*/[^/]*$", "", name).strip()   # drop suffixes like "/NEW" or "/DE"
    name = name.title() if name.isupper() else name
    _name_cache[key] = name
    return name


@step("news.ddg")
def _fetch_news(name: str, ticker: str) -> list[dict]:
    """[{title, text, url}] from the news endpoint, else general web search. Never raises."""
    query = f"{name} ({ticker}) stock news"
    attempts = [
        ("news", lambda d: d.news(query, max_results=6)),
        ("text", lambda d: d.text(f"{name} {ticker} upcoming projects market trends", max_results=6)),
    ]
    for kind, fn in attempts:
        try:
            results = fn(DDGS()) or []
            lines = []
            for r in results:
                if not isinstance(r, dict):
                    continue
                title = r.get("title", "")
                body = r.get("body", "")
                date = r.get("date", "")
                url = str(r.get("url") or r.get("href") or "")
                lines.append({"title": title, "text": f"{title}{f' ({date})' if date else ''}: {body}",
                              "url": url if url.startswith(("https://", "http://")) else None})
            if lines:
                return lines
            logger.info(f"DDG {kind} search returned nothing for '{query}'.")
        except Exception as e:
            logger.warning(f"DDG {kind} search failed: {e}")
    return []


_BULLET = re.compile(r"^\s*(?:[-*\u2022]\s+)+")  # the model sometimes writes "- item" inside a JSON list


def _as_text(v, default):
    if not v:
        return default
    if isinstance(v, list):
        return "\n".join(f"- {_BULLET.sub('', i)}" if isinstance(i, str) else f"- {json.dumps(i)}" for i in v)
    if isinstance(v, dict):
        return json.dumps(v, indent=2)
    return str(v)


MAX_PEERS = 4  # each peer costs ~4-8 small SEC requests


def _competitors(raw, fresh: bool = False) -> list:
    """LLM competitor objects -> [{name, ticker, threat, overlap, note, sec_name?, metrics?}].
    Up to MAX_PEERS listed peers get XBRL numbers. Never raises."""
    rows = []
    for c in raw if isinstance(raw, list) else []:
        if isinstance(c, str):
            c = {"name": c}
        if not isinstance(c, dict) or not c.get("name"):
            continue
        threat = str(c.get("threat") or "").title()
        ticker = c.get("ticker")
        rows.append({
            "name": str(c["name"]),
            "ticker": ticker.strip().upper() if isinstance(ticker, str) and ticker.strip() else None,
            "threat": threat if threat in ("High", "Medium", "Low") else None,
            "overlap": str(c.get("overlap") or ""),
            "note": str(c.get("note") or ""),
        })
    def fetch(t):
        try:
            return peer_metrics(t, fresh)
        except Exception:
            logger.exception(f"Peer metrics failed for {t}")
            return None

    peers = [r for r in rows if r["ticker"]][:MAX_PEERS]
    with span("macro.peer_data"):  # wall clock; the per-peer steps run in parallel
        hits = pmap(fetch, [r["ticker"] for r in peers])
    for r, hit in zip(peers, hits):
        if hit:
            r["sec_name"], r["metrics"] = hit
    return rows


def _competitor_text(rows: list) -> str:
    """Markdown bullets of the structured rows (fed to the memo and the chat copilot)."""
    if not rows:
        return "No competitor data found."
    lines = []
    for r in rows:
        head = f"**{r['name']}**" + (f" ({r['ticker']})" if r["ticker"] else "")
        tags = " — ".join(t for t in (f"{r['threat']} threat" if r["threat"] else "", r["overlap"]) if t)
        lines.append(f"- {head}{' — ' + tags if tags else ''}: {r['note']}")
    return "\n".join(lines)


def news_node(state: AgentState) -> dict:
    """Starts with the extractor (needs only the ticker), so a cold ingest hides the DDG latency. Never raises."""
    ticker = state.get("ticker")
    name = _company_name(ticker)
    logger.info(f"[Qualitative Agent] Fetching real-time news for '{name}' via DuckDuckGo...")
    items = _fetch_news(name, ticker)
    return {"news": label([n["text"] for n in items], "N") or "No recent news found.", "news_items": items,
            "company_name": name}


@step("filing_search")
def filing_search(tenant_id: str) -> str:
    """Official 10-K context from Pinecone (top 15 chunks, marked [F1] to [F15]). Never raises."""
    try:
        query_embedding = embedder.embed_query(
            "strategic initiatives, upcoming projects, new products, research and development pipeline, competitors, market risks"
        )
        matches = vector_store.search(tenant_id=tenant_id, query_embedding=query_embedding, top_k=15)
        return label([m["metadata"]["text"] for m in matches if m.get("metadata", {}).get("text")], "F")
    except Exception:
        logger.exception("Vector search failed in macro reviewer")
        return ""


def _passages(filing_context: str, news: list[dict]) -> dict[str, dict]:
    """marker id -> {title, text, url} of everything the prompt shows."""
    parts = re.split(r"(?:^|\n\.\.\.\n)\[(F\d+)\] ", filing_context)  # ['', 'F1', text, 'F2', text, ...]
    out = {i: {"title": "10-K passage", "text": t} for i, t in zip(parts[1::2], parts[2::2])}
    out.update({f"N{i}": n for i, n in enumerate(news, 1)})
    return out


def macro_reviewer_node(state: AgentState) -> dict:
    ticker = state.get("ticker")
    name = _company_name(ticker)
    retrieved_context = state.get("filing_context") or ""
    realtime_news = state.get("news") or "No recent news found."

    # 3. LLM synthesis
    prompt = f"""
    You are an expert Strategic Equity Analyst evaluating {name} (ticker: {ticker}).
    Based on BOTH the official 10-K filing text and the LIVE real-time news below, output a STRICT JSON object
    (a single object, not an array) with four keys:

    - "company_overview": 2-3 plain sentences on what the company does, its main segments or products, and where it sells. No opinions or figures.
    - "macro_analysis": Up to 2 paragraphs on the industry headwinds, regulatory risks and market sentiment that the sources describe.
    - "competitors": An array of up to 6 competitor objects, most threatening first, each with:
      "name" (company name), "ticker" (its US stock ticker, or null if private or non-US listed),
      "threat" ("High", "Medium" or "Low"), "overlap" (the segment or product where they compete, a few words),
      "note" (one sentence on why they matter to this company's credit profile).
    - "projects": A detailed bulleted list of upcoming projects, R&D focus areas, and new product pipelines. Incorporate recent developments from the live news where available.

    GROUNDING (company_overview, macro_analysis and projects): every statement must be stated in the excerpts or news below.
    Do not add general industry knowledge, causes, analyst views or sentiment they don't state; a headline supports only
    what it literally says. Leave out any topic they don't cover, even if that makes a section short.

    MARKERS: each source below starts with a marker such as [F3] (10-K excerpt) or [N2] (news). In company_overview,
    macro_analysis and projects, end every statement with the marker of the source that states it,
    copied exactly, before the full stop. Use at most two markers per statement and only markers shown below.
    Competitors are the exception to both rules: always list the main ones from your own knowledge of the industry, and
    mark a note only when a source states it.

    If the live news says no results were found, rely on the SEC excerpts only and do not invent current events.

    [OFFICIAL SEC EXCERPTS (Historical)]
    {retrieved_context}

    [LIVE REAL-TIME NEWS (Current Events)]
    {realtime_news}
    """

    try:
        response = chat(
            messages=[
                {"role": "system", "content": "You are a financial API returning valid JSON."},
                {"role": "user", "content": prompt},
            ],
            response_format={"type": "json_object"},
            temperature=0.3,
        )

        raw = json.loads(response.choices[0].message.content)
        if isinstance(raw, list):
            raw = next((x for x in raw if isinstance(x, dict)), {})
        if not isinstance(raw, dict):
            raw = {}

        passages, sources = _passages(retrieved_context, state.get("news_items") or []), {}

        def cite(text):
            text, cited = check_markers(text, passages) if text else (text, {})
            for i, src in cited.items():
                sources.setdefault(i, src)
            return text

        competitors = _competitors(raw.get("competitors"), bool(state.get("fresh")))
        for c in competitors:
            c["note"] = cite(c["note"])
        return {
            "company_overview": cite(_as_text(raw.get("company_overview"), None)),
            "macro_analysis": cite(_as_text(raw.get("macro_analysis"), "Not available.")),
            "competitors": competitors,
            "competitor_analysis": strip_markers(_competitor_text(competitors)),
            "upcoming_projects": cite(_as_text(raw.get("projects"), "No project data found.")),
            "passages": passages,
            "sources": sources,
            "evidence": [retrieved_context, realtime_news],
        }
    except Exception as e:
        logger.exception("Macro reviewer failed")
        return {"errors": [f"Macro Reviewer Failed: {e}"]}
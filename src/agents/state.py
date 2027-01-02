# src/agents/state.py
from typing import TypedDict, Annotated, Dict, Any, Optional, List
import operator

class AgentState(TypedDict):
    tenant_id: str
    ticker: str
    fresh: bool  # Re-run: skip the XBRL caches (the filing embeddings are keyed by accession)
    
    raw_filing_text: Optional[str]
    filing_chunks_indexed: bool
    
    financial_metrics: Dict[str, Any]
    risk_analysis: Optional[str]
    
    company_name: Optional[str]  # for the prompts, or the model invents one from the ticker; not sent to the UI
    company_overview: Optional[str]  # 2-3 sentence business description for the report header
    macro_analysis: Optional[str]
    competitor_analysis: Optional[str] # NEW: Stores competitor intel
    competitors: Optional[List[Dict[str, Any]]]  # structured peers; listed ones carry XBRL history
    upcoming_projects: Optional[str] # NEW: Stores future initiatives
    news: Optional[str]  # DDG headlines, fetched while the extractor runs
    filing_context: Optional[str]  # top-15 10-K chunks for the macro reviewer
    news_items: Optional[List[Dict[str, Any]]]  # the same headlines as {title, text, url}, for citations
    filing: Optional[Dict[str, str]]  # {url, viewer}: links to the 10-K on sec.gov
    passages: Optional[Dict[str, Dict[str, Any]]]  # marker id -> {title, text, url} the macro reviewer could cite; not sent to the UI
    sources: Optional[Dict[str, Dict[str, Any]]]  # marker id -> {id, title, quote, url} actually cited in the report
    evidence: Optional[List[str]]  # macro reviewer's SEC excerpts + news, for evals; never sent to the UI

    
    final_memo: Optional[str]
    verification: Optional[Dict[str, Any]]  # critic: {grounding, ungrounded, issues, revisions}
    best_draft: Optional[Dict[str, Any]]  # critic's best-scoring memo so far; never sent to the UI
    errors: Annotated[List[str], operator.add]
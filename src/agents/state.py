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
    
    company_overview: Optional[str]  # 2-3 sentence business description for the report header
    macro_analysis: Optional[str]
    competitor_analysis: Optional[str] # NEW: Stores competitor intel
    competitors: Optional[List[Dict[str, Any]]]  # structured peers; listed ones carry XBRL history
    upcoming_projects: Optional[str] # NEW: Stores future initiatives
    news: Optional[str]  # DDG headlines, fetched while the extractor runs
    filing_context: Optional[str]  # top-15 10-K chunks for the macro reviewer
    evidence: Optional[List[str]]  # macro reviewer's SEC excerpts + news, for evals; never sent to the UI

    
    final_memo: Optional[str]
    verification: Optional[Dict[str, Any]]  # critic: {grounding, ungrounded, issues, revisions}
    best_draft: Optional[Dict[str, Any]]  # critic's best-scoring memo so far; never sent to the UI
    errors: Annotated[List[str], operator.add]
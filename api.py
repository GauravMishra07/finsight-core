# api.py
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Dict, Optional, Any
import json
import sys
import os

# Ensure Python can find the src directory
sys.path.append(os.path.abspath(os.path.dirname(__file__)))

from src.agents.graph import finsight_graph
from src.rag.embedder import embedder
from src.rag.vector_store import vector_store
from config.settings import settings
from config.llm import chat
from config.logger import setup_logger
from config import telemetry

logger = setup_logger(__name__)

app = FastAPI(title="FinSight Underwriting API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(",") if o.strip()],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

# --- Pydantic Data Models ---
class AnalyzeRequest(BaseModel):
    ticker: str

class ChatRequest(BaseModel):
    ticker: str
    tenant_id: str
    user_query: str
    chat_history: List[Dict[str, str]]
    memo_text: str
    financial_metrics: Dict[str, Any] = {}

# --- API Endpoints ---
@app.api_route("/health", methods=["GET", "HEAD"])  # HEAD: UptimeRobot's free monitors ping with HEAD
def health():
    """Cheap ping the frontend uses to wake Render's free tier."""
    return {"status": "ok"}

def _log_telemetry(endpoint: str, ticker: str, run) -> dict:
    """One structured log line per request (greppable in Render logs); returns the summary for the response."""
    t = telemetry.summary(run)
    logger.info("telemetry " + json.dumps({
        "endpoint": endpoint, "ticker": ticker, "total_ms": t["total_ms"], "nodes": t["nodes"],
        "cost_usd": t["cost_usd"], "tokens": t["tokens"], "fallbacks": t["fallbacks"],
        "rate_limit_wait_ms": t["rate_limit_wait_ms"]}))
    return t

def initial_state(ticker: str) -> dict:
    """Pipeline input; also used by evals/run_evals.py."""
    return {
        "tenant_id": f"tenant_{ticker.lower()}_api",
        "ticker": ticker,
        "raw_filing_text": None,
        "filing_chunks_indexed": False,
        "financial_metrics": {},
        "risk_analysis": None,
        "company_overview": None,
        "macro_analysis": None,
        "competitor_analysis": None,
        "competitors": [],
        "upcoming_projects": None,
        "final_memo": None,
        "errors": []
    }

@app.post("/api/v1/analyze")
def generate_memo(request: AnalyzeRequest):
    """Triggers the LangGraph multi-agent pipeline."""
    run = telemetry.start_run()
    try:
        # Run LangGraph pipeline
        final_state = finsight_graph.invoke(initial_state(request.ticker))
        final_state["telemetry"] = _log_telemetry("analyze", request.ticker, run)

        if not final_state.get("filing_chunks_indexed"):
            raise HTTPException(
                status_code=502,
                detail=f"Could not ingest the SEC filing: {final_state.get('errors')}",
            )
        if not final_state.get("final_memo"):
            raise HTTPException(status_code=500, detail=str(final_state.get("errors")))
        final_state.pop("raw_filing_text", None)  # ~50 KB the UI never uses
        final_state.pop("evidence", None)  # eval-only context, ~20 KB
        return final_state # includes "errors" so the UI can show them as warnings
    
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Analyze pipeline failed")
        raise HTTPException(status_code=500, detail=str(e))

def answer_question(request: ChatRequest) -> tuple[str, list[str]]:
    """(answer, contexts the model saw). Shared by the chat endpoint and evals/run_evals.py."""
    # 1. Search Pinecone
    query_emb = embedder.embed_query(request.user_query)
    matches = vector_store.search(
        tenant_id=request.tenant_id,
        query_embedding=query_emb,
        top_k=6
    )
    chunks = [m["metadata"]["text"] for m in matches]
    retrieved_context = "\n...\n".join(chunks)

    # 2. Build Prompt
    system_prompt = f"""
        You are FinSight Copilot, an expert AI financial analyst.

        FORMAT (answers are read in a narrow side panel):
        Lead with a one or two sentence answer. Then use short bullets or short paragraphs with **bold** key figures.
        Use a Markdown table only for genuinely tabular numbers, with at most 4 columns and compact values ($24.9B, 18.2%).
        Use ### for section headings, never # or ##. No preamble, and don't repeat the question.

        CRITICAL INSTRUCTION FOR FINANCIAL METRICS:
        Always use the following audited XBRL data for baseline quantitative questions (Revenue, Net Income, Assets, etc.):
        {request.financial_metrics}

        Context from SEC 10-K Vector Search:
        {retrieved_context}
        
        Memo Summary (Includes Real-Time DuckDuckGo News):
        {request.memo_text[:3000]}
        """

    messages_for_llm = [{"role": "system", "content": system_prompt}]
    for msg in request.chat_history[-6:]:
        messages_for_llm.append(msg)

    messages_for_llm.append({"role": "user", "content": request.user_query})

    # 3. Call Groq
    response = chat(
        messages=messages_for_llm,
        temperature=0.2
    )
    contexts = chunks + [json.dumps(request.financial_metrics), request.memo_text[:3000]]
    return response.choices[0].message.content, contexts


@app.post("/api/v1/chat")
async def chat_assistant(request: ChatRequest):
    """Handles RAG-based follow-up questions."""
    run = telemetry.start_run()
    try:
        answer, _ = answer_question(request)
        return {"answer": answer, "telemetry": _log_telemetry("chat", request.ticker, run)}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Analyze pipeline failed")
        raise HTTPException(status_code=500, detail=str(e))
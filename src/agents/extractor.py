# src/agents/extractor.py
import gc
import time

from src.agents.state import AgentState
from src.mcp.tools.edgar_client import edgar_client, filing_links
from src.rag.chunker import chunker
from src.rag.embedder import embedder
from src.rag.vector_store import vector_store
from config.logger import setup_logger
from config.telemetry import pmap, span

logger = setup_logger(__name__)

BATCH_SIZE = 96  # chunks per embed + upsert call; 96 is Pinecone's max inputs per multilingual-e5-large request
INGEST_WORKERS = 3  # batches in flight; on Render 2 was slower (38.8 s vs 32.6 s for J): Pinecone latency, not CPU, is the limit
BATCH_TRIES = 5  # waits 5+10+20+40 s: a very long filing passes Pinecone's 250k embedding tokens/minute (429)
INDEX_VERSION = "v3"  # bump when the extracted text or chunking changes, so indexed filings are rebuilt


def filing_namespace(ticker: str, accession: str) -> str:
    return f"{ticker.upper()}__{accession}__{INDEX_VERSION}"


def extractor_node(state: AgentState) -> dict:
    ticker = state.get("ticker")
    logger.info(f"[Extractor Agent] Starting data pipeline for {ticker}")

    # 1. Cheap lookup: which filing is the latest?
    try:
        company, filing = edgar_client.get_latest_10k_filing(ticker)
    except Exception as e:
        msg = f"Extractor Failed: could not resolve {ticker}: {e}"
        logger.error(msg)
        return {"errors": [msg], "filing_chunks_indexed": False}

    if filing is None:
        msg = f"Extractor Failed: no 10-K found for {ticker}."
        logger.error(msg)
        return {"errors": [msg], "filing_chunks_indexed": False}

    accession = filing.accession_no
    namespace = filing_namespace(ticker, accession)
    links = filing_links(filing)
    document_id = f"{ticker.upper()}_{accession}"

    # 2. Cache hit: this exact filing is already embedded
    if vector_store.has_document(namespace, document_id):
        logger.info(f"[Extractor Agent] Cache hit for {namespace}. Skipping download and embedding.")
        return {"tenant_id": namespace, "filing_chunks_indexed": True, "filing": links}

    # 3. Cache miss: full pipeline
    raw_text = edgar_client.get_filing_text(filing)
    if not raw_text:
        msg = f"Extractor Failed: could not retrieve 10-K text for {ticker}."
        logger.error(msg)
        return {"errors": [msg], "filing_chunks_indexed": False}

    try:
        preview = raw_text[:50000]
        chunks = chunker.chunk_text(raw_text)
        del raw_text, filing, company   # free the big objects before embedding
        gc.collect()

        total = len(chunks)
        logger.info(f"[Extractor Agent] Embedding + upserting {total} chunks in batches of {BATCH_SIZE}...")

        def index_batch(start: int):
            batch = chunks[start:start + BATCH_SIZE]
            for attempt in range(BATCH_TRIES):  # re-upserting is safe: chunk IDs are deterministic
                try:
                    vector_store.upsert_chunks(tenant_id=namespace, document_id=document_id, chunks=batch,
                                               embeddings=embedder.embed_documents(batch), start_index=start)
                    return
                except Exception:
                    if attempt == BATCH_TRIES - 1:
                        raise
                    logger.warning(f"[Extractor Agent] Batch at chunk {start} failed (try {attempt + 1}); retrying")
                    time.sleep(5 * 2 ** attempt)

        # Batch 0 only after every other batch is in, so chunk_0 is written LAST (the cache check relies on this)
        starts = list(range(0, total, BATCH_SIZE))
        with span("ingest.embed_and_store"):  # wall clock; the per-batch embed/upsert steps overlap and add up to more
            pmap(index_batch, starts[1:], workers=INGEST_WORKERS)
            index_batch(0)
        gc.collect()

        logger.info("[Extractor Agent] Extraction and indexing complete.")
        return {
            "tenant_id": namespace,
            "raw_filing_text": preview,
            "filing_chunks_indexed": True,
            "filing": links,
        }

    except Exception as e:
        logger.exception("Extractor pipeline failed")
        # Don't leave a half-filled namespace that a later request would mistake for a cache hit
        vector_store.delete_namespace(namespace)
        return {
            "errors": [f"Extractor Failed during chunking/embedding pipeline: {e}"],
            "filing_chunks_indexed": False,
        }
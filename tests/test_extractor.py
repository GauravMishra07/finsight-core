# tests/test_extractor.py
# Offline: SEC, Pinecone and the embedder are stubbed. Run: .venv/Scripts/python -m tests.test_extractor
import threading
import time
from types import SimpleNamespace

from src.agents import extractor as ex


def _run(fail_once_at=None):
    upserts, lock, failed = [], threading.Lock(), set()

    def upsert_chunks(tenant_id, document_id, chunks, embeddings, start_index):
        time.sleep(0.01)  # let parallel batches interleave
        if start_index == fail_once_at and start_index not in failed:
            failed.add(start_index)
            raise RuntimeError("429")
        assert len(chunks) == len(embeddings)
        with lock:
            upserts.append((start_index, len(chunks)))

    stubs = [
        (ex.edgar_client, "get_latest_10k_filing", lambda t: (None, SimpleNamespace(accession_no="0000-26-1", cik=1, primary_doc="d.htm"))),
        (ex.edgar_client, "get_filing_text", lambda f: "x"),
        (ex.vector_store, "has_document", lambda ns, d: False),
        (ex.vector_store, "upsert_chunks", upsert_chunks),
        (ex.chunker, "chunk_text", lambda raw: [f"c{i}" for i in range(500)]),
        (ex.embedder, "embed_documents", lambda texts: [[0.0]] * len(texts)),
        (ex.time, "sleep", lambda s: None),
    ]
    saved = [(o, n, getattr(o, n)) for o, n, _ in stubs]
    for o, n, f in stubs:
        setattr(o, n, f)
    try:
        out = ex.extractor_node({"ticker": "TEST"})
    finally:
        for o, n, f in saved:
            setattr(o, n, f)
    return out, upserts


def test_every_chunk_indexed_once_and_chunk0_last():
    out, upserts = _run()
    assert out["filing_chunks_indexed"] and out["tenant_id"] == f"TEST__0000-26-1__{ex.INDEX_VERSION}"
    assert out["filing"]["url"].endswith("/1/0000261/d.htm")  # citations link here
    assert sorted(upserts) == [(s, min(ex.BATCH_SIZE, 500 - s)) for s in range(0, 500, ex.BATCH_SIZE)]
    assert upserts[-1][0] == 0  # the cache check treats chunk_0 as "fully indexed"


def test_failed_batch_is_retried():
    out, upserts = _run(fail_once_at=ex.BATCH_SIZE)
    assert out["filing_chunks_indexed"]
    assert sorted(s for s, _ in upserts) == list(range(0, 500, ex.BATCH_SIZE))


if __name__ == "__main__":
    test_every_chunk_indexed_once_and_chunk0_last()
    test_failed_batch_is_retried()
    print("extractor: all checks passed")

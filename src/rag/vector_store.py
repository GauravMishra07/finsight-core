# src/rag/vector_store.py
import time
from pinecone import Pinecone, ServerlessSpec
from config.settings import settings
from config.logger import setup_logger
from config.telemetry import step
from src.rag.hybrid import hybrid_order
from typing import List, Dict, Any

logger = setup_logger(__name__)

class PineconeManager:
    CANDIDATES = 50  # vector matches re-ranked when search() gets the query text
    EMBEDDING_DIM = 1024  # must match the embedder (multilingual-e5-large)

    def __init__(self):
        self.pc = Pinecone(api_key=settings.pinecone_api_key)
        self.index_name = settings.pinecone_index_name

        existing_indexes = [index.name for index in self.pc.list_indexes()]

        if self.index_name not in existing_indexes:
            logger.info(f"Index '{self.index_name}' not found. Creating it now...")
            self.pc.create_index(
                name=self.index_name,
                dimension=self.EMBEDDING_DIM,
                metric="cosine",
                spec=ServerlessSpec(cloud="aws", region="us-east-1"),
            )
            while not self.pc.describe_index(self.index_name).status["ready"]:
                time.sleep(1)
            logger.info(f"Index '{self.index_name}' successfully created!")
        else:
            # Fail at startup instead of on the first user request
            actual = self.pc.describe_index(self.index_name).dimension
            if actual != self.EMBEDDING_DIM:
                raise RuntimeError(
                    f"Index '{self.index_name}' has dimension {actual}, "
                    f"but embeddings are {self.EMBEDDING_DIM}-dim."
                )

        self.index = self.pc.Index(self.index_name)
        logger.info(f"Connected to Pinecone index: {self.index_name}")

    @step("pinecone.cache_check")
    def has_document(self, namespace: str, document_id: str) -> bool:
        """True only if the document was fully upserted (chunk_0 is written last)."""
        try:
            res = self.index.fetch(ids=[f"{document_id}_chunk_0"], namespace=namespace)
            return bool(res.vectors)
        except Exception as e:
            logger.warning(f"Cache check failed for {namespace}: {e}")
            return False  # on doubt, treat as a miss

    def delete_namespace(self, namespace: str):
        try:
            self.index.delete(delete_all=True, namespace=namespace)
        except Exception as e:
            logger.warning(f"Could not delete namespace {namespace}: {e}")

    @step("pinecone.upsert")
    def upsert_chunks(self, tenant_id: str, document_id: str, chunks: List[str],embeddings: List[List[float]], start_index: int = 0):
        """Upsert ONE batch. IDs stay deterministic: {document_id}_chunk_{global index}."""
        vectors = [
            {
                "id": f"{document_id}_chunk_{start_index + i}",
                "values": emb,
                "metadata": {"text": chunk, "document_id": document_id},
            }
            for i, (chunk, emb) in enumerate(zip(chunks, embeddings))
        ]
        self.index.upsert(vectors=vectors, namespace=tenant_id)
        logger.info(f"Upserted chunks {start_index} to {start_index + len(vectors)} into '{tenant_id}'")

        logger.info(f"Successfully upserted {len(vectors)} chunks into namespace '{tenant_id}' ({document_id})")

    @step("pinecone.search", "retriever")
    def search(self, tenant_id: str, query_embedding: List[float], top_k: int = 5,
               query: str = "") -> List[Dict[str, Any]]:
        """
        Searches ONLY within the specific tenant's namespace. With `query`, ranks by vector and keywords combined.
        """
        response = self.index.query(
            namespace=tenant_id,
            vector=query_embedding,
            top_k=max(top_k, self.CANDIDATES) if query else top_k,
            include_metadata=True
        )
        matches = response.get("matches", [])
        if query:
            order = hybrid_order(query, [(m.get("metadata") or {}).get("text", "") for m in matches])
            matches = [matches[i] for i in order[:top_k]]
        return matches

# Singleton instance
vector_store = PineconeManager()
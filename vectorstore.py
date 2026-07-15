import chromadb
from pathlib import Path
from typing import Optional, List, Dict, Any

DB_PATH = str(Path(__file__).parent / "chroma_db")

_client = None
_collection = None


def _get_collection():
    global _client, _collection
    if _collection is None:
        _client = chromadb.PersistentClient(path=DB_PATH)
        _collection = _client.get_or_create_collection(
            name="agency_docs",
            metadata={"hnsw:space": "cosine"},
        )
    return _collection


def add_documents(chunks: List[Dict[str, Any]]) -> None:
    col = _get_collection()
    col.add(
        ids=[c["id"] for c in chunks],
        documents=[c["text"] for c in chunks],
        metadatas=[c["metadata"] for c in chunks],
    )


def query_docs(text: str, agency_name: Optional[str] = None, n_results: int = 5) -> List[Dict[str, Any]]:
    col = _get_collection()
    count = col.count()
    if count == 0:
        return []

    n = min(n_results, count)
    where = {"agency_name": {"$eq": agency_name}} if agency_name else None

    try:
        results = col.query(
            query_texts=[text],
            n_results=n,
            where=where,
        )
    except Exception:
        # If no results for this agency, fall back to global search
        try:
            results = col.query(query_texts=[text], n_results=n)
        except Exception:
            return []

    chunks = []
    if results["documents"] and results["documents"][0]:
        for doc, meta, dist in zip(
            results["documents"][0],
            results["metadatas"][0],
            results["distances"][0],
        ):
            chunks.append({"text": doc, "metadata": meta, "relevance": round(1 - dist, 3)})
    return chunks


def get_stats() -> dict:
    col = _get_collection()
    count = col.count()
    agencies_indexed = 0
    if count > 0:
        all_meta = col.get(include=["metadatas"])["metadatas"]
        agencies_indexed = len({m.get("agency_name", "") for m in all_meta if m})
    return {"total_chunks": count, "agencies_indexed": agencies_indexed}


def delete_collection() -> None:
    global _collection
    if _client:
        _client.delete_collection("agency_docs")
        _collection = None

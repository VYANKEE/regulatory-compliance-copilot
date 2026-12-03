"""
Cross-encoder reranker.

Retrieval (BM25/dense) embeds the query and the document SEPARATELY and then
compares them: fast, but less accurate (the query and document never "see"
each other while the embeddings are built). A cross-encoder feeds the query
and document into the model TOGETHER, so it is more accurate but slower (one
forward pass per candidate). That is why it runs after retrieval, only on
the TOP-N candidates rather than on every document.
"""

from langchain_core.documents import Document
from sentence_transformers import CrossEncoder

_model = None


def get_model() -> CrossEncoder:
    global _model
    if _model is None:
        _model = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")
    return _model


def rerank(query: str, docs: list[Document], top_k: int = 5) -> list[Document]:
    """Reranks docs (candidates from retrieval) against the query and returns
    the top_k best."""
    if not docs:
        return []
    pairs = [(query, d.page_content) for d in docs]
    scores = get_model().predict(pairs)
    ranked = sorted(zip(docs, scores), key=lambda x: x[1], reverse=True)
    return [doc for doc, _ in ranked[:top_k]]


if __name__ == "__main__":
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parent))
    from bm25_retriever import build_bm25_retriever

    candidates = build_bm25_retriever(k=10).invoke("What is the DLG cap?")
    print("Before rerank:")
    for d in candidates[:5]:
        print(" ", d.metadata["chunk_id"])

    reranked = rerank("What is the DLG cap?", candidates, top_k=3)
    print("\nAfter rerank (top 3):")
    for d in reranked:
        print(" ", d.metadata["chunk_id"], "-", d.page_content[:80])

"""
Hybrid search: BM25 (keyword) + dense (Chroma embeddings) combined via RRF
(Reciprocal Rank Fusion), written by hand (LangChain's EnsembleRetriever has
moved and changed across versions, and an explicit implementation is easier
to reason about).

RRF does not average raw similarity SCORES (BM25 scores and cosine
similarities are on different scales, so mixing them directly is wrong).
Instead it uses each retriever's RANKING (1st, 2nd, 3rd...):
score = sum(weight / (60 + rank)) across retrievers. A document ranked high
by both retrievers gets the highest combined score. 60 is the standard
constant from the original paper; it stops top ranks from dominating.
"""

from langchain_core.documents import Document

from bm25_retriever import build_bm25_retriever
from vectorstore import load_vectorstore

RRF_K = 60


def reciprocal_rank_fusion(ranked_lists: list[list[Document]], weights: list[float]) -> list[Document]:
    scores: dict[str, float] = {}
    doc_by_id: dict[str, Document] = {}
    for docs, weight in zip(ranked_lists, weights):
        for rank, doc in enumerate(docs):
            cid = doc.metadata["chunk_id"]
            doc_by_id[cid] = doc
            scores[cid] = scores.get(cid, 0.0) + weight / (RRF_K + rank + 1)
    ranked_ids = sorted(scores, key=scores.get, reverse=True)
    return [doc_by_id[cid] for cid in ranked_ids]


class HybridRetriever:
    def __init__(self, k: int = 10, bm25_weight: float = 0.4, dense_weight: float = 0.6):
        self.bm25 = build_bm25_retriever(k=k)
        self.dense = load_vectorstore().as_retriever(search_kwargs={"k": k})
        self.weights = [bm25_weight, dense_weight]

    def invoke(self, query: str) -> list[Document]:
        bm25_results = self.bm25.invoke(query)
        dense_results = self.dense.invoke(query)
        return reciprocal_rank_fusion([bm25_results, dense_results], self.weights)


def build_hybrid_retriever(k: int = 10, bm25_weight: float = 0.4, dense_weight: float = 0.6) -> HybridRetriever:
    """bm25_weight/dense_weight: how much each retriever's vote counts in RRF.
    Dense gets slightly more weight because our questions are mostly natural
    language rather than keyword-heavy."""
    return HybridRetriever(k=k, bm25_weight=bm25_weight, dense_weight=dense_weight)


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv()
    retriever = build_hybrid_retriever(k=5)
    for doc in retriever.invoke("What is the DLG cap?"):
        print(f"[{doc.metadata['chunk_id']}] {doc.page_content[:100]}...")

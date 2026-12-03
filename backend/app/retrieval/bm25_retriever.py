"""
BM25 = keyword/lexical search. Dense (Chroma) embeddings match documents by
meaning, so they sometimes miss exact terms (e.g. "Para 23" or "CIMS
portal"). BM25 catches those exact matches but can miss semantic ones. Each
covers the other's weakness, which is why the two are combined in
hybrid_retriever.py.
"""

import json
from pathlib import Path

from langchain_community.retrievers import BM25Retriever
from langchain_core.documents import Document

ROOT = Path(__file__).resolve().parents[3]
CHUNKS_PATH = ROOT / "data" / "processed" / "chunks.jsonl"


def load_documents() -> list[Document]:
    docs = []
    with open(CHUNKS_PATH, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            c = json.loads(line)
            docs.append(
                Document(
                    page_content=c["text"],
                    metadata={
                        "chunk_id": c["chunk_id"],
                        "circular_ref": c["circular_ref"],
                        "status": c["status"],
                        "para_no": c["para_no"] or "",
                    },
                )
            )
    return docs


def build_bm25_retriever(k: int = 5) -> BM25Retriever:
    retriever = BM25Retriever.from_documents(load_documents())
    retriever.k = k
    return retriever


if __name__ == "__main__":
    retriever = build_bm25_retriever(k=3)
    for doc in retriever.invoke("DLG cap 5%"):
        print(f"[{doc.metadata['chunk_id']}] {doc.page_content[:100]}...")

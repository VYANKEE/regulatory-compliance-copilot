"""
Top-k similarity search wrapper.

This is PURE semantic (dense embedding) search, with no keyword/BM25
matching, so it scores worse when a question depends on an exact number or
term (e.g. "Para 23"). The hybrid retriever (BM25 + dense) addresses this
weakness; this module is kept as the measured baseline.
"""

from langchain_chroma import Chroma
from langchain_core.documents import Document


def retrieve(store: Chroma, query: str, k: int = 5) -> list[Document]:
    """Returns the top-k chunks most relevant to the query."""
    return store.similarity_search(query, k=k)


if __name__ == "__main__":
    from dotenv import load_dotenv

    from vectorstore import load_vectorstore

    load_dotenv()
    store = load_vectorstore()
    results = retrieve(store, "What is the DLG cap?", k=3)
    for doc in results:
        print(f"[{doc.metadata['chunk_id']}] {doc.page_content[:150]}...\n")

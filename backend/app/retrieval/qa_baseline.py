"""
Baseline RAG: retrieve top-k -> one direct LLM call -> answer with citations.

This is the simplest version, built before the Verifier Agent: it trusts
retrieval completely, with no independent fact-check. The prompt is
deliberately strict ("answer only from the given context; if the context
does not contain the answer, say you don't know") to reduce hallucination,
but that is not a guarantee (the Verifier Agent provides that check).
"""

from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI

from retriever import retrieve

PROMPT = ChatPromptTemplate.from_template(
    """You are a compliance assistant. Answer the question using only the
CONTEXT of RBI circular clauses below.

Rules:
- Use only what is written in the CONTEXT; do not add anything of your own.
- Cite the chunk_id for every fact, for example [RBI/2025-26/36::10].
- If the CONTEXT does not contain the answer, say exactly "I don't know --
  this corpus does not contain the answer." Do not guess.

CONTEXT:
{context}

SAWAAL: {question}

JAWAB:"""
)


def format_context(docs) -> str:
    return "\n\n".join(f"[{d.metadata['chunk_id']}] {d.page_content}" for d in docs)



def _content_to_text(content) -> str:
    """Gemini sometimes returns response.content as a list of parts instead
    of a plain string (multi-part / AFC response shape). Always normalize it
    to a plain string so downstream scoring (metrics.py) stays safe."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(item.get("text", ""))
        return "".join(parts)
    return str(content)

def answer(store, question: str, k: int = 5) -> dict:
    docs = retrieve(store, question, k=k)
    llm = ChatGoogleGenerativeAI(model="gemini-3.1-flash-lite", temperature=0)
    chain = PROMPT | llm
    response = chain.invoke({"context": format_context(docs), "question": question})
    return {
        "question": question,
        "answer": _content_to_text(response.content),
        "retrieved_chunk_ids": [d.metadata["chunk_id"] for d in docs],
    }


if __name__ == "__main__":
    from dotenv import load_dotenv

    from vectorstore import load_vectorstore

    load_dotenv()
    store = load_vectorstore()
    result = answer(store, "What is the DLG cap?")
    print(result["answer"])
    print("\nRetrieved:", result["retrieved_chunk_ids"])

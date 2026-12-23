"""When NVIDIA's embedding model is down, retrieval falls back to BM25 keyword
search and the memo discloses it."""

import sys
import types

import pytest
from langchain_core.documents import Document
from langchain_core.runnables import RunnableLambda

import retrieval_agent
from app.core.config import Settings
from report_agent import compile_report
from retrieval_agent import RetrievalAgent


class DownStore:
    def similarity_search(self, query, k):
        raise RuntimeError("[400] Bad Request: DEGRADED function cannot be invoked")


@pytest.fixture
def agent(monkeypatch):
    docs = [
        Document(page_content="new", metadata={"chunk_id": "N::1", "status": "current"}),
        Document(page_content="old", metadata={"chunk_id": "O::1", "status": "repealed"}),
    ]
    fake = types.SimpleNamespace(build_bm25_retriever=lambda k: RunnableLambda(lambda _query: docs[:k]))
    monkeypatch.setitem(sys.modules, "bm25_retriever", fake)
    retrieval_agent._bm25.cache_clear()
    a = RetrievalAgent.__new__(RetrievalAgent)  # skip __init__: no index or MCP server needed
    a._mcp, a.store, a.transport = None, DownStore(), "direct"
    yield a
    retrieval_agent._bm25.cache_clear()


def _use_fallback(monkeypatch, value):
    settings = Settings(_env_file=None, retrieval_fallback=value)
    monkeypatch.setattr(retrieval_agent, "get_settings", lambda: settings)


@pytest.mark.parametrize("transport", ["direct", "mcp"])
def test_embedding_outage_falls_back_to_keyword_search(agent, monkeypatch, transport):
    _use_fallback(monkeypatch, "bm25")
    if transport == "mcp":
        agent._mcp = types.SimpleNamespace(search=DownStore().similarity_search)
    ctx = agent.get_context("DLG cap")
    assert ctx["retrieval_mode"] == "keyword"
    assert [d.metadata["chunk_id"] for d in ctx["current"] + ctx["repealed"]] == ["N::1", "O::1"]


def test_fallback_can_be_switched_off(agent, monkeypatch):
    _use_fallback(monkeypatch, "none")
    with pytest.raises(RuntimeError, match="DEGRADED"):
        agent.get_context("DLG cap")


def test_memo_discloses_keyword_retrieval():
    diffs = [{"topic": t, "diff_text": "x"} for t in ("A", "B")]
    assert "semantic search" not in compile_report("ref", diffs, [], 0)
    assert "retrieval was used for this run" in compile_report("ref", diffs, [], 0, ["A", "B"])
    assert "retrieval was used for these topics: B" in compile_report("ref", diffs, [], 0, ["B"])

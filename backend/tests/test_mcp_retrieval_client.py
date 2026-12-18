from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from mcp_retrieval_client import MCPRetrievalClient, MCPRetrievalError
from retrieval_agent import RetrievalAgent

FAKE_SERVER = Path(__file__).resolve().parent / "fixtures" / "fake_retrieval_server.py"


@pytest.fixture(scope="module")
def client():
    c = MCPRetrievalClient(server_script=FAKE_SERVER, timeout_s=60)
    yield c
    c.close()


def test_server_tools_are_discovered(client):
    assert "search_circulars" in client.tool_names


def test_search_returns_langchain_documents_with_metadata(client):
    docs = client.search("DLG cap", k=4)
    assert [d.metadata["chunk_id"] for d in docs] == ["FAKE::0", "FAKE::1", "FAKE::2", "FAKE::3"]
    assert docs[0].page_content == "DLG cap clause 0"
    assert docs[1].metadata["status"] == "repealed"


def test_one_session_serves_concurrent_worker_threads(client):
    # graph.py calls retrieval from up to 6 threads at once.
    with ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(lambda q: client.search(q, k=3), [f"topic {i}" for i in range(6)]))
    assert all(len(r) == 3 for r in results)
    assert results[5][0].page_content == "topic 5 clause 0"


def test_retrieval_agent_splits_mcp_results_by_status(client):
    agent = RetrievalAgent.__new__(RetrievalAgent)  # skip __init__: reuse the test client
    agent._mcp, agent.store, agent.transport = client, None, "mcp"
    ctx = agent.get_context("KFS", k=5)
    assert [d.metadata["chunk_id"] for d in ctx["current"]] == ["FAKE::0", "FAKE::2", "FAKE::4"]
    assert [d.metadata["chunk_id"] for d in ctx["repealed"]] == ["FAKE::1", "FAKE::3"]


def test_missing_server_raises_a_clear_error(tmp_path):
    with pytest.raises(MCPRetrievalError):
        MCPRetrievalClient(server_script=tmp_path / "does_not_exist.py", timeout_s=20)

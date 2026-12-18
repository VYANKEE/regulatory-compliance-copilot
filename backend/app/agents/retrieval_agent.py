"""
Retrieval Agent -- does status-aware retrieval, not plain top-k: for a topic
like "DLG cap" it needs both the repealed circular's clause and the current
one's, so the Diff Agent can compare them.

Two transports, same result:
- MCP (default, RETRIEVAL_VIA_MCP=true): calls the `search_circulars` tool
  on the retrieval MCP server (mcp_servers/retrieval_server.py) through
  mcp_retrieval_client.py. If the server cannot start, it logs a warning and
  falls back to direct mode instead of failing the whole analysis.
- Direct (RETRIEVAL_VIA_MCP=false): queries the vector store in-process.
  The MCP server itself always runs in this mode.

Uses plain dense similarity (not the hybrid+rerank pipeline) since hybrid
measured lower on eval (82% -> 77%) -- a measured decision, not a default.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "retrieval"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.core.config import get_settings  # noqa: E402


class RetrievalAgent:
    def __init__(self, use_mcp: bool | None = None):
        if use_mcp is None:
            use_mcp = get_settings().retrieval_via_mcp
        self.transport = "direct"
        self._mcp = None
        self.store = None

        if use_mcp:
            try:
                from mcp_retrieval_client import MCPRetrievalClient

                self._mcp = MCPRetrievalClient()
                self.transport = "mcp"
                print(f"[RetrievalAgent] connected to MCP server, tools: {self._mcp.tool_names}")
            except Exception as exc:  # degrade, don't fail the analysis
                print(f"[RetrievalAgent] WARNING: MCP unavailable ({exc}); falling back to direct retrieval")

        if self._mcp is None:
            from vectorstore import load_vectorstore

            self.store = load_vectorstore()

    def _search(self, query: str, k: int):
        if self._mcp is not None:
            return self._mcp.search(query, k=k)
        return self.store.similarity_search(query, k=k)

    def get_context(self, topic: str, k: int = 12) -> dict:
        """Fetches relevant chunks for a topic, split by status (current vs
        repealed circulars) -- the Diff Agent needs both."""
        docs = self._search(topic, k)
        current = [d for d in docs if d.metadata.get("status") == "current"]
        repealed = [d for d in docs if d.metadata.get("status") == "repealed"]
        return {"topic": topic, "current": current, "repealed": repealed}


if __name__ == "__main__":
    agent = RetrievalAgent()
    print(f"transport: {agent.transport}")
    result = agent.get_context("Default Loss Guarantee DLG cap")
    print(f"current: {[d.metadata['chunk_id'] for d in result['current']]}")
    print(f"repealed: {[d.metadata['chunk_id'] for d in result['repealed']]}")

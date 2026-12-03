"""
MCP server for the compliance retrieval tools.

Exposes the retrieval and circular-diff logic as a standalone MCP (Model
Context Protocol) process, so any MCP client (e.g. Claude Desktop) can call
it as a tool without importing this project's Python internals. This gives
process and credential isolation (if this server were compromised, the blast
radius is limited to this process; the main app's DB and secrets are not
exposed) and reuse (another client, such as a Slack bot, could call the same
tools without duplicating code).

Run/test: `mcp dev retrieval_server.py` (opens the MCP Inspector UI), or add
it to the Claude Desktop config.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend" / "app" / "retrieval"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend" / "app" / "agents"))

from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer

load_dotenv()

mcp = MCPServer("compliance-retrieval")

_store = None


def _get_store():
    global _store
    if _store is None:
        from vectorstore import load_vectorstore

        _store = load_vectorstore()
    return _store


@mcp.tool()
def search_circulars(query: str, k: int = 5) -> list[dict]:
    """Semantic search over the RBI circular corpus. Each result contains
    the chunk_id (for citation), circular_ref, status (current/repealed)
    and the clause text."""
    docs = _get_store().similarity_search(query, k=k)
    return [
        {
            "chunk_id": d.metadata["chunk_id"],
            "circular_ref": d.metadata["circular_ref"],
            "status": d.metadata["status"],
            "text": d.page_content,
        }
        for d in docs
    ]


@mcp.tool()
def diff_topic(topic: str) -> dict:
    """Returns a diff analysis of the old (repealed) vs new (current)
    circular clauses for a regulatory topic, with citations."""
    from diff_agent import DiffAgent
    from retrieval_agent import RetrievalAgent

    retrieval = RetrievalAgent()
    diff_agent = DiffAgent()
    ctx = retrieval.get_context(topic)
    result = diff_agent.diff(topic, ctx["current"], ctx["repealed"])
    return result


if __name__ == "__main__":
    mcp.run()

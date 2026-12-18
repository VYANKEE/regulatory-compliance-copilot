"""
MCP server for the compliance retrieval tools.

Exposes the retrieval and circular-diff logic as a standalone MCP (Model
Context Protocol) process, so any MCP client (e.g. Claude Desktop) can call
it as a tool without importing this project's Python internals. This gives
process and credential isolation (if this server were compromised, the blast
radius is limited to this process; the main app's DB and secrets are not
exposed) and reuse (another client, such as a Slack bot, could call the same
tools without duplicating code).

Who calls it: the app's own Retrieval Agent (backend/app/agents/
mcp_retrieval_client.py spawns this file over stdio when
RETRIEVAL_VIA_MCP=true, the default). It can also be opened in the MCP
Inspector (`mcp dev retrieval_server.py`) or added to Claude Desktop.
"""

import contextlib
import os
import sys
from pathlib import Path

# This process IS the retrieval backend: its own RetrievalAgent (used by
# diff_topic) must hit the vector store directly, never spawn another MCP
# server. Set before any app import reads the settings.
os.environ["RETRIEVAL_VIA_MCP"] = "false"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend" / "app" / "retrieval"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend" / "app" / "agents"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import traceback

from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

load_dotenv()

mcp = MCPServer("compliance-retrieval")


def _as_tool_error(tool: str, exc: Exception) -> ToolError:
    """An unexpected crash would reach the client only as 'Error executing
    tool X'. Log the full traceback to stderr (stdout is the protocol channel)
    and send the exception type + message back, so the caller can see why."""
    traceback.print_exc(file=sys.stderr)
    return ToolError(f"{tool} failed: {type(exc).__name__}: {exc}")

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
    # stdout is the MCP protocol channel on the stdio transport, so any
    # progress print() from library code is diverted to stderr.
    try:
        with contextlib.redirect_stdout(sys.stderr):
            docs = _get_store().similarity_search(query, k=k)
    except Exception as exc:
        raise _as_tool_error("search_circulars", exc) from exc
    return [
        {
            "chunk_id": d.metadata["chunk_id"],
            "circular_ref": d.metadata.get("circular_ref"),
            "status": d.metadata.get("status"),
            "text": d.page_content,
            "metadata": d.metadata,
        }
        for d in docs
    ]


@mcp.tool()
def diff_topic(topic: str) -> dict:
    """Returns a diff analysis of the old (repealed) vs new (current)
    circular clauses for a regulatory topic, with citations."""
    from diff_agent import DiffAgent
    from retrieval_agent import RetrievalAgent

    try:
        with contextlib.redirect_stdout(sys.stderr):
            retrieval = RetrievalAgent(use_mcp=False)
            diff_agent = DiffAgent()
            ctx = retrieval.get_context(topic)
            result = diff_agent.diff(topic, ctx["current"], ctx["repealed"])
    except Exception as exc:
        raise _as_tool_error("diff_topic", exc) from exc
    return result


if __name__ == "__main__":
    mcp.run()

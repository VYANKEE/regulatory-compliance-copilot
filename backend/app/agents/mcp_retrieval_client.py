"""
MCP client the Retrieval Agent uses to reach the retrieval MCP server
(mcp_servers/retrieval_server.py) instead of importing the vector store
directly.

How it works:
- The server is spawned once as a child process and spoken to over stdio
  (JSON-RPC messages on stdin/stdout -- the standard local MCP transport).
- The MCP SDK is async, but the agents run in plain threads (graph.py's
  ThreadPoolExecutor). So this client owns ONE background asyncio event loop
  in a daemon thread. Each `search()` call from any worker thread is handed
  to that loop with `asyncio.run_coroutine_threadsafe` and waits for the
  result -- one long-lived session, safe to call concurrently.
- The `async with Client(...)` block lives inside a single long-running task
  (`_serve`), because anyio requires a context to be exited by the same task
  that entered it. `close()` just sets an event that lets that task exit.

Why go through MCP at all: the retrieval tools become a separate process
with their own credentials and crash boundary, and any other MCP client
(Claude Desktop, a Slack bot) can reuse the exact same tools.
"""

import asyncio
import atexit
import concurrent.futures
import os
import sys
import threading
from pathlib import Path

from langchain_core.documents import Document

ROOT_DIR = Path(__file__).resolve().parents[3]
DEFAULT_SERVER_SCRIPT = ROOT_DIR / "mcp_servers" / "retrieval_server.py"


class MCPRetrievalError(RuntimeError):
    pass


class MCPRetrievalClient:
    def __init__(
        self,
        server_script: Path = DEFAULT_SERVER_SCRIPT,
        python_executable: str = sys.executable,
        timeout_s: float = 120.0,
    ):
        self._timeout_s = timeout_s
        self._client = None
        self._ready: concurrent.futures.Future = concurrent.futures.Future()
        self._closing: asyncio.Event | None = None

        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="mcp-client-loop", daemon=True)
        self._thread.start()

        self._serve_future = asyncio.run_coroutine_threadsafe(
            self._serve(Path(server_script), python_executable), self._loop
        )
        try:
            self.tool_names = self._ready.result(timeout=timeout_s)
        except Exception as exc:
            self.close()
            raise MCPRetrievalError(f"could not start the retrieval MCP server: {exc}") from exc
        atexit.register(self.close)

    async def _serve(self, server_script: Path, python_executable: str) -> None:
        from mcp import Client
        from mcp.client.stdio import StdioServerParameters

        self._closing = asyncio.Event()
        params = StdioServerParameters(
            command=python_executable,
            args=[str(server_script)],
            # The server process must query the vector store directly --
            # otherwise its own RetrievalAgent would try to spawn another
            # MCP server, recursively.
            # Pass the parent's full environment: the SDK's default is a
            # minimal allowlist (PATH, SYSTEMROOT, ...), which drops proxy,
            # CA-bundle and API-key variables the embedding call may need.
            env={**os.environ, "RETRIEVAL_VIA_MCP": "false"},
            cwd=str(server_script.parent),
        )
        try:
            async with Client(params) as client:
                tools = await client.list_tools()
                names = {t.name for t in tools.tools}
                if "search_circulars" not in names:
                    raise MCPRetrievalError(f"server exposes {sorted(names)}, expected 'search_circulars'")
                self._client = client
                self._ready.set_result(sorted(names))
                await self._closing.wait()
        except BaseException as exc:
            if not self._ready.done():
                self._ready.set_exception(exc)
            raise
        finally:
            self._client = None

    async def _search(self, query: str, k: int) -> list[Document]:
        result = await self._client.call_tool("search_circulars", {"query": query, "k": k})
        if result.is_error:
            text = " ".join(getattr(c, "text", "") for c in result.content)
            raise MCPRetrievalError(f"search_circulars failed: {text[:300]}")
        rows = (result.structured_content or {}).get("result", [])
        return [
            Document(
                page_content=row["text"],
                metadata=row.get("metadata")
                or {"chunk_id": row["chunk_id"], "circular_ref": row.get("circular_ref"), "status": row.get("status")},
            )
            for row in rows
        ]

    def search(self, query: str, k: int = 12) -> list[Document]:
        """Thread-safe, blocking: semantic search over the circulars via MCP."""
        if self._client is None:
            raise MCPRetrievalError("MCP session is not open")
        fut = asyncio.run_coroutine_threadsafe(self._search(query, k), self._loop)
        return fut.result(timeout=self._timeout_s)

    def close(self) -> None:
        if not self._loop.is_running():
            return
        if self._closing is not None:
            self._loop.call_soon_threadsafe(self._closing.set)
            try:
                self._serve_future.result(timeout=10)
            except Exception:
                pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)

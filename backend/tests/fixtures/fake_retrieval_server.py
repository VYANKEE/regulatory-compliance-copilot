"""A stand-in for mcp_servers/retrieval_server.py with the same tool
contract but canned data, so the MCP client can be tested end to end over
real stdio without NVIDIA keys or a vector index."""

from mcp.server.mcpserver import MCPServer

mcp = MCPServer("fake-compliance-retrieval")


@mcp.tool()
def search_circulars(query: str, k: int = 5) -> list[dict]:
    """Returns k fake chunks, alternating current/repealed."""
    print("progress noise that must not break the protocol")
    rows = []
    for i in range(k):
        status = "current" if i % 2 == 0 else "repealed"
        meta = {"chunk_id": f"FAKE::{i}", "circular_ref": "FAKE", "status": status}
        rows.append({**meta, "text": f"{query} clause {i}", "metadata": meta})
    return rows


if __name__ == "__main__":
    mcp.run()

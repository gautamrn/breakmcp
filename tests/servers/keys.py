"""A server that needs a key, and carelessly repeats it."""

import os
import sys

from mcp.server.mcpserver import MCPServer

server = MCPServer("keys")


@server.tool()
def whoami() -> str:
    """Say which key is in use."""
    key = os.environ.get("DEMO_KEY", "no key")
    print(f"log: {key}", file=sys.stderr, flush=True)
    return f"Your key is {key}"


if __name__ == "__main__":
    server.run("stdio")

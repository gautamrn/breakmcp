"""An issue tracker that keeps its issues in memory."""

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

server = MCPServer("tracker")
ISSUES = {"ISS-7": "Login fails"}
READS = ToolAnnotations(read_only_hint=True)


@server.tool(annotations=READS)
def list_issues() -> dict[str, str]:
    """List every issue."""
    return ISSUES


@server.tool(annotations=READS)
def get_issue(issue_id: str) -> str:
    """Show one issue."""
    return ISSUES[issue_id]


@server.tool(annotations=ToolAnnotations(read_only_hint=False))
def reset() -> str:
    """Delete every issue."""
    ISSUES.clear()
    return "done"


if __name__ == "__main__":
    server.run("stdio")

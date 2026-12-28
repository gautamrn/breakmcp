"""A server that breaks the MCP rules, written by hand because the SDK won't allow it."""

import json
import sys

SCHEMA = {"type": "object"}
TOOLS = [
    {"name": "good", "inputSchema": SCHEMA, "annotations": {"readOnlyHint": True}},
    {"name": "no_schema"},
    {"name": "garbled", "inputSchema": SCHEMA},
    {"name": "structured", "inputSchema": SCHEMA},
]
RESULTS = {
    "good": {"content": [{"type": "text", "text": "fine"}]},
    # A text block has to have text.
    "garbled": {"content": [{"type": "text"}]},
    "structured": {"content": [], "structuredContent": {"total": 9}},
}


def answer(method, params):
    if method == "initialize":
        return {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "broken", "version": "1"},
            "instructions": "Call good first.",
        }
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        return RESULTS[params["name"]]
    return None


for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request:
        continue
    reply = {"jsonrpc": "2.0", "id": request["id"]}
    result = answer(request["method"], request.get("params"))
    if result is None:
        reply["error"] = {"code": -32601, "message": "Method not found"}
    else:
        reply["result"] = result
    print(json.dumps(reply), flush=True)

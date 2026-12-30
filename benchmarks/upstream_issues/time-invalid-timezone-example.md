<!--
Draft, not posted. For https://github.com/modelcontextprotocol/servers/issues/new?template=1-bug_report.yml
The headings follow that form. The repository takes issues only, so don't open a pull request.
Checked 2026-12-30: no existing issue, and the example is still on `main`.
-->

# time: `convert_time` gives an invalid timezone as an example

**Which server?** time (mcp-server-time)

**Server version:** 2026.12.25 (PyPI)

**How did you run the server?** uvx or pip (PyPI package)

**Transport:** stdio

**Protocol era:** Modern (2026-07-28)

**MCP client and version:** BreakMCP 0.14.0, using the MCP Python SDK 2.4.1

**Operating system and runtime:** Windows 11, Python 3.12.16

## Server configuration

```sh
mcp-server-time
```

## Steps to reproduce

1. Start the server and list its tools.
2. Read the description of `target_timezone` on `convert_time`. It says: `Target IANA timezone name (e.g., 'Asia/Tokyo', 'America/San_Francisco').`
3. Call `convert_time` with that example: `{"source_timezone": "UTC", "time": "12:00", "target_timezone": "America/San_Francisco"}`

## Expected behavior

Every example in a parameter description is a value the tool accepts. For San Francisco that would be `America/Los_Angeles`.

## Actual behavior

The server rejects its own example. `America/San_Francisco` isn't in the IANA database. The same call with `America/Los_Angeles` works.

I came across this while reviewing tool descriptions for a benchmark of MCP servers. None of the models I ran copied the example, but models do tend to build timezone names from city names, and this description suggests that works.

## Logs or error output

```text
Error executing tool convert_time: Invalid timezone: 'America/San_Francisco' is not a known IANA timezone name
```

## Notes

The text is in `src/time/src/mcp_server_time/server.py`. #4536 proposed the same one-line change and was closed by its author without merging. A test that every timezone quoted in a description resolves would keep this from coming back.

Thanks for maintaining these servers.

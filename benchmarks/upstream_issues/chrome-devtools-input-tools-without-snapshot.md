<!--
Draft, not posted. For https://github.com/ChromeDevTools/chrome-devtools-mcp/issues/new
Checked 2026-12-30: no existing issue found, and `take_snapshot` is still in the debugging category on `main`.
-->

# `--no-category-debugging` removes `take_snapshot` but keeps the tools that depend on it

Thanks for chrome-devtools-mcp. I found this while testing how AI agents use a reduced set of its tools.

## What happens

`take_snapshot` belongs to the debugging category. `click`, `drag`, `fill`, `fill_form`, `hover`, and `upload_file` belong to the input category and need a `uid` from a snapshot. With debugging turned off, those six tools are still offered, there is no dedicated way to get a `uid`, and their error points to the tool that was removed.

## Steps to reproduce

1. Start the server: `npx chrome-devtools-mcp@1.17.0 --headless --isolated --no-category-debugging`
2. List the tools. `click` is there and `take_snapshot` isn't.
3. Call `click` with `{"pageId": 1, "uid": "1_1"}`.

## Expected behavior

One of these:

- `take_snapshot` stays available while input tools are enabled.
- The input tools that need a `uid` are hidden too, or the server warns at startup.
- At least, the error names a way to get a snapshot that exists in this configuration.

## Actual behavior

```text
Error: No snapshot found for page 1. Use take_snapshot to capture one.
```

The flag's help text only says "Set to false to exclude tools related to debugging", so it's easy to miss that input tools depend on it.

## Workarounds

`wait_for` includes a snapshot when it finds some text, and `press_key` does with `includeSnapshot: true`. The first needs text the agent already knows, and the second sends input to the page. Neither is mentioned in the error.

## Environment

chrome-devtools-mcp 1.17.0, stdio, Windows 11, Node v22.12.0.

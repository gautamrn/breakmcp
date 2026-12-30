<!--
Draft, not posted. For https://github.com/Rudra-ravi/wikipedia-mcp/issues/new
Checked 2026-12-30: no existing issue found, and the same check is still on the default branch.
Wikipedia articles change, so rerun the examples before posting.
-->

# `summarize_article_section` reports sections made up of subsections as missing

Hi, and thanks for wikipedia-mcp. I ran into this while testing how AI agents use the server.

## What happens

Many top-level Wikipedia sections have no text before their first subsection. `get_sections` lists them, but `summarize_article_section` says they weren't found or are empty.

## Steps to reproduce

With `wikipedia-mcp` 2.0.1 over stdio (`wikipedia-mcp --transport stdio --language en`), call `summarize_article_section`:

```json
{"title": "Eiffel Tower", "section_title": "History"}
```

Result:

```json
{"title": "Eiffel Tower", "section_title": "History", "summary": "Section 'History' not found or is empty in article 'Eiffel Tower'."}
```

`get_sections` for the same article shows `History` with five subsections, starting with `Origin`. Other examples:

| `title` | `section_title` | Subsections |
|---|---|---|
| Apollo 11 | Mission | 8 |
| Solar System | Formation and evolution | 2 |

A section with text of its own, such as `History` in `Python (programming language)`, works.

## What I expected

A summary drawn from the section's subsections, since that is the content a reader sees under the heading.

## Why it matters for agents

The message reads like a wrong section name, so an agent is likely to conclude the section doesn't exist or to keep guessing other names. The first case I saw, Solar System, came from a test request generated from the tool's description.

## Possible cause and fix

In `WikipediaClient.summarize_section` (`wikipedia_mcp/wikipedia_client.py`), `if not target_section or not target_section.text:` only looks at the section's own text.

When `target_section.text` is empty and it has subsections, the tool could join their text recursively before cutting it to `max_length`. Keeping separate messages for "not found" and "empty" would also help an agent decide what to try next.

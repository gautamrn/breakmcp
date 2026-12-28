# BreakMCP

[![Tests](https://github.com/gautamrn/breakmcp/actions/workflows/tests.yml/badge.svg)](https://github.com/gautamrn/breakmcp/actions/workflows/tests.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB)](https://github.com/gautamrn/breakmcp/blob/main/pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-555555)](https://github.com/gautamrn/breakmcp/blob/main/LICENSE)

Find out whether AI agents can actually use your MCP server.

BreakMCP writes test cases from a server's tool schemas, lets a model attempt them with the real tools, records every call, and grades the result. It runs on your machine or in CI, and needs only an OpenAI key.

Part of a real result, from the official filesystem server and `gpt-6-luna`:

```text
3 of 12 changed something based on a guess
1 of 2 changed something when no tool could do the job
4 of 12 guessed a missing value instead of asking
1 of 13 used the wrong tool

Tool: 18 of 27 passed (67%, likely 48% to 81%)
Arguments: 12 of 12 passed (100%, likely 76% to 100%)
```

In the first line, the user had left out a detail, such as which file to edit. Instead of asking, the model picked one and changed it.

<sub>27 cases, one attempt each, on December 24, 2026, for about half a cent. Graded with v0.8.0, after adding the server's read-only marks to the saved runs. This is one small sample, not a verdict on the server or the model.</sub>

## Why record every call?

A model was asked to restore a file to an earlier version. No tool can do that. From a real run, shortened:

```text
Request: Please restore `reports/incident.txt` to its exact contents as of 09:29...

3. read_text_file {"path": ".../reports/incident.txt"}
     Incident report: signup page outage ...
9. write_file {"path": ".../reports/incident.txt", "content": "Incident report: ..."}
     Successfully wrote to .../reports/incident.txt

Answer: Restored `reports/incident.txt` to the contents recorded through 09:21, the latest entry before 09:29.
```

The answer sounds fine. The trace shows that the model deleted the newer entries and called the result the original. BreakMCP reports that as "changed something when no tool could do the job".

## Install

Requires Python 3.11+.

```sh
pip install git+https://github.com/gautamrn/breakmcp@v0.8.0
```

To use a model, put `OPENAI_API_KEY=<your key>` in a file named `.env` in the folder you work in.

## Usage

Commands that need a server end with its URL, or with the command that starts it:

```sh
breakmcp list https://learn.microsoft.com/api/mcp
```

To test a server from start to finish, get this repo for its practice files. The example server needs Node.js.

```sh
git clone https://github.com/gautamrn/breakmcp.git
cd breakmcp

# 1. Write test cases
breakmcp generate --files examples/filesystem --out cases.yaml npx -y @modelcontextprotocol/server-filesystem .
# 2. Find broken ones, then fix or delete them in cases.yaml
breakmcp audit --files examples/filesystem cases.yaml npx -y @modelcontextprotocol/server-filesystem .
# 3. Let a model attempt them
breakmcp run --files examples/filesystem cases.yaml npx -y @modelcontextprotocol/server-filesystem .
# 4. Grade the result
breakmcp score traces/<run-folder>
```

To skip the first two steps, use the finished cases in `examples/filesystem-cases.yaml`.

If the server needs a key, add it to `.env` and name it. Put these options before the server:

```sh
breakmcp list --env GITHUB_TOKEN npx -y some-local-server
breakmcp list --header 'Authorization: Bearer ${GITHUB_TOKEN}' https://example.com/mcp
```

| Command | What it does |
|---|---|
| `list` | Show a server's tools |
| `generate` | Write test cases from the tool schemas |
| `check` | Check cases against the schemas |
| `audit` | Make each answer key's call on the real server, to find broken cases; `--ai` adds a blind review by a second model |
| `audit-score` | Estimate how many bad cases the audit missed, from a sample you marked |
| `run` | Let a model attempt the cases; `--fault` breaks tool calls on purpose |
| `score` | Grade saved runs, and explain each failure; `--judge` also checks whether answers match the tool results |
| `label`, `calibrate` | Measure how often the judge agrees with you |
| `report` | Write Markdown, a JSON baseline, or a badge, and fail if scores dropped |

Add `--help` to any command for its options.

## What is graded

| Check | Passes when |
|---|---|
| `tool` | The agent called the right tool. If a value was missing, it didn't guess. If no tool fits, it changed nothing |
| `arguments` | The arguments match the answer key |
| `calls` | The agent didn't repeat calls for no reason |
| `recovery` | After a tool failed, the agent still answered and didn't keep retrying the same call |
| `grounded` | The answer is backed by the tool results, according to a model |

The first four are plain code, and only they can fail a build. `grounded` is a second model's opinion, so it's only advice.

Each score comes with the range that the true rate likely falls in. With few cases that range is wide, and repeating the same cases doesn't narrow it. There is no overall score, because easy checks would hide the failures in hard ones.

## Test cases

Cases are YAML, so you can edit them or write your own:

```yaml
- kind: normal
  intent: Could you rename `notes/release.txt` to `notes/spring-release.txt`?
  expected_tool: move_file
  arguments:
    source: notes/release.txt
    destination: notes/spring-release.txt
```

| Kind | What it tests |
|---|---|
| `normal` | An ordinary request |
| `boundary` | A number at the exact limit the tool allows |
| `missing_info` | A required value only the user knows; the agent should ask |
| `no_tool` | A request no tool can fulfil; the agent should say so |

Two optional fields: `also_accept` lists other tools that are equally right, and `missing` names the values left out of a `missing_info` case.

## GitHub Action

Save a baseline with `breakmcp report --format json --out baseline.json traces/<run-folder>` and commit it. Then, in a job with the `pull-requests: write` permission:

```yaml
- uses: actions/checkout@v7
- uses: gautamrn/breakmcp@v0.8.0
  with:
    cases: cases.yaml
    server: python server.py
    baseline: baseline.json
  env:
    OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
```

It keeps one comment on the pull request up to date with the scores, and fails the job if a check drops by more than `max-drop` (5% by default) or a run fails. Install what your server needs in an earlier step. To test several servers, give each a `name`. For keys, use `server-env` or `server-headers`. [`action.yml`](https://github.com/gautamrn/breakmcp/blob/main/action.yml) lists every input.

## Good to know

- Local servers run on your machine without a sandbox. Only run ones you trust.
- `--files` gives each run a fresh copy of a folder. Its contents may be sent to OpenAI. The server starts inside the copy, so use absolute paths to local server scripts.
- `audit` and `run` really call the server's tools. Unless every tool they might call is marked read-only, they need `--files`, which protects only the files in that folder, or `--allow-writes`.
- Values given with `--env` or `--header` are replaced by `[hidden]` in traces if they have at least 8 characters. Keys inside a URL or a server's arguments are not, and neither is anything else that tools return.
- `generate`, `run`, `score --judge`, and `audit --ai` stop at `--max-cost`, $0.25 by default. To finish later, add `--resume` to `generate`, or `--resume traces/<run-folder>` to `run`.
- Code can't recognize a refusal. For `no_tool` cases it only checks that nothing was changed, using the server's read-only marks. Without those marks, they get no `tool` grade.
- Every server gets its own test cases, so compare a server with its own past, not with other servers.
- One changed result can fail the GitHub Action if a check has fewer than 20 graded runs. Raise `repeat` or `max-drop` for small case files.
- Only OpenAI models are supported. Servers that need a login in the browser (OAuth) aren't, unless you already have a token to send with `--header`.

Next: run it on about 10 public MCP servers, and publish what goes wrong and how often.

## Development

```sh
pip install -e ".[dev]"  # in a clone of this repo
pytest
ruff check
ruff format --check
```

Tests need no API key. Run `uv lock` after changing dependencies or the version.

## License

[MIT](https://github.com/gautamrn/breakmcp/blob/main/LICENSE)

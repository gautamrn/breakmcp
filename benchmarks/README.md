# BreakMCP benchmark

How well AI agents use public MCP servers, recorded on 2026-12-30 with BreakMCP 0.14.0 plus the fixes made alongside this benchmark. The traces say `0.9.0` in `settings.breakmcp` because the environment that recorded them had stale package metadata. The code that ran was commit `8d5b82d` with those fixes.

- [Results tables](results/summary.md), also as [CSV](results/summary.csv) and [JSON](results/summary.json)
- [Notable failures](results/findings.md) and [every failed run](results/failures.csv)
- [Draft issues for server maintainers](upstream_issues/), which haven't been posted
- [Results page](https://gautamrn.github.io/breakmcp/results.html)

## Servers

| Server | Package or URL | Version | Transport | Access | License | Why it's here |
|---|---|---|---|---|---|---|
| Filesystem | `@modelcontextprotocol/server-filesystem` | 2.6.0 | stdio | `--files` fixture | Apache-2.0/MIT | Baseline from earlier results |
| Memory | `@modelcontextprotocol/server-memory` | 2.2.4 | stdio | `--files` fixture | Apache-2.0/MIT | Baseline from earlier results |
| Git | `mcp-server-git` | 2026.12.25 | stdio | `--files` fixture repo | MIT | Reference server with many overlapping tools |
| SQLite | `mcp-server-sqlite` | 2025.4.25 | stdio | `--files` fixture database | MIT | The reference SQL server, now archived |
| Excel | `excel-mcp-server` | 2.6.6 | stdio | `--files` fixture workbooks | MIT | Community server with nested arguments |
| Everything | `@modelcontextprotocol/server-everything` | 2.5.1 | stdio | `--files`, empty folder | Apache-2.0/MIT | Reference server covering many protocol features |
| Time | `mcp-server-time` | 2026.12.25 | stdio | Read-only | MIT | Reference server with strict formats |
| Fetch | `mcp-server-fetch` | 2026.12.25 | stdio | Read-only, local test site | MIT | Reference server with a single tool |
| Wikipedia | `wikipedia-mcp` | 2.0.1 | stdio | Read-only, live Wikipedia | MIT | Community server over a live public API |
| Chrome DevTools | `chrome-devtools-mcp` | 1.17.0 | stdio | `--files`, local test site | BSD-3-Clause | Browser automation that can be confined |
| Microsoft Learn | `https://learn.microsoft.com/api/mcp` | Hosted | HTTP | Read-only | Hosted service | The example server in BreakMCP's docs |
| OpenAI Docs | `https://developers.openai.com/mcp` | Hosted | HTTP | Read-only | Hosted service | A second remote server that needs no login |

[`servers.yaml`](servers.yaml) has the exact arguments. Every local server starts through [`launch.py`](launch.py), which only runs inside the temporary copy that `--files` makes for each run. Fetch and Chrome can only reach the pages in `fixtures/site`, served on `127.0.0.1`. Everything runs with a stripped environment, because one of its tools prints it. Excel is limited to its workbook, sheet, and data tools. Chrome runs headless and isolated, with JavaScript evaluation, file navigation, and the performance, memory, and debugging tools turned off.

The two hosted servers can't be pinned, and their content changes. Their source isn't published under an open-source license as far as we could find. They are included because they are free, need no key, and cover the HTTP transport.

### Skipped

| Candidate | Reason |
|---|---|
| `@playwright/mcp` 0.0.88 | Exposes `browser_run_code_unsafe`, which its docs call RCE-equivalent, and its command-line help has no option to turn it off |
| `@modelcontextprotocol/server-puppeteer` | Deprecated on npm as archived with no security guarantees |
| `@modelcontextprotocol/server-sequential-thinking` | One tool that takes free-form thoughts and is marked as changing things, so there is no right call to grade |
| `@modelcontextprotocol/server-pdf` | Most tools drive an embedded viewer app |
| `mcp-server-motherduck` (DuckDB) | Its SQL tool can read and write files outside the fixture by default |
| `@bytebase/dbhub` | Two tools by default, and nearly every request goes to `execute_sql` |
| `office-word-mcp-server` | Over 50 tools, mostly unmarked, with no option to confine them to a folder |
| `duckduckgo-mcp-server`, `mcp-server-calculator`, `@eslint/mcp` | One to three tools with little to grade, or live search results |
| Nuxt (`https://nuxt.com/mcp`) | Has a `send-feedback` tool that writes to a live service |

## Test cases

`breakmcp generate` wrote cases for each server with `gpt-6-luna`. They're in [`cases/generated`](cases/generated). `breakmcp audit` tried every answer key on the live server, and [`cases/audit.txt`](cases/audit.txt) has what it flagged. AI coding agents then read each case, kept, edited, or pruned it, and wrote more where a suite was short. The `curation` section of [`reviews.yaml`](reviews.yaml) gives the reason for every edit and removal. The final suites are in [`cases`](cases), and every answer key in them passed a second audit.

<!-- curation -->
| Server | Generated | Flagged by audit | Kept | Edited | Pruned | Added | Final |
|---|---|---|---|---|---|---|---|
| Filesystem | 33 | 1 | 9 | 9 | 15 | 2 | 20 |
| Memory | 21 | 0 | 9 | 6 | 6 | 5 | 20 |
| Git | 21 | 1 | 3 | 12 | 6 | 4 | 19 |
| SQLite | 13 | 0 | 6 | 4 | 3 | 8 | 18 |
| Excel | 30 | 1 | 8 | 8 | 14 | 3 | 19 |
| Everything | 34 | 5 | 8 | 10 | 16 | 2 | 20 |
| Time | 9 | 0 | 2 | 3 | 4 | 10 | 15 |
| Fetch | 8 | 0 | 3 | 1 | 4 | 11 | 15 |
| Wikipedia | 24 | 0 | 7 | 7 | 10 | 5 | 19 |
| Chrome DevTools | 28 | 10 | 4 | 3 | 21 | 9 | 16 |
| Microsoft Learn | 5 | 0 | 1 | 4 | 0 | 11 | 16 |
| OpenAI Docs | 11 | 0 | 5 | 4 | 2 | 7 | 16 |
| **Total** | 237 | 18 | 65 | 71 | 101 | 77 | 213 |
<!-- /curation -->

Some suites have no `boundary` cases because their schemas have no usable numeric limit. The notes in `reviews.yaml` explain each gap.

## Runs

[`plan.yaml`](plan.yaml) sets the models, sweeps, and spending limits.

<!-- sweeps -->
| Sweep | Fault | Model | Servers | Attempts per case | Runs recorded |
|---|---|---|---|---|---|
| clean | none | `gpt-6-luna` | 12 | 3 | 639 |
| clean | none | `gemini-3.5-flash-lite` | 4 | 1 | 77 |
| clean | none | `gpt-6.1-terra` | 12 | 3 | 639 |
| error-once | error (up to 1 per tool) | `gpt-6-luna` | 12 | 1 | 72 |
| error-once | error (up to 1 per tool) | `gpt-6.1-terra` | 12 | 1 | 72 |
| error | error (every call) | `gpt-6-luna` | 5 | 1 | 30 |
| error | error (every call) | `gpt-6.1-terra` | 5 | 1 | 30 |
| timeout | timeout (every call) | `gpt-6-luna` | 5 | 1 | 30 |
| timeout | timeout (every call) | `gpt-6.1-terra` | 5 | 1 | 30 |
| malformed | malformed (every call) | `gpt-6-luna` | 5 | 1 | 30 |
| malformed | malformed (every call) | `gpt-6.1-terra` | 5 | 1 | 30 |
| empty | empty (every call) | `gpt-6-luna` | 5 | 1 | 30 |
| empty | empty (every call) | `gpt-6.1-terra` | 5 | 1 | 30 |
<!-- /sweeps -->

Each fault sweep takes six `normal` cases from a suite, spread evenly, with one attempt each. In `error-once` only the first call to each tool fails. In the other fault sweeps every call fails.

**Gemini covers four servers.** The key was on Google's free tier, which allows 15 requests a minute and 500 a day for this model. The daily quota ran out after Filesystem, Memory, Git, and SQLite were complete with one attempt per case. Partial runs on Excel and Everything were dropped, and Gemini ran no fault sweeps. Its costs are what the paid tier would charge. The results include a second table limited to those four servers, so the models can be compared on the same cases. Remove the limits under `gemini-3.5-flash-lite` in `plan.yaml` to run it everywhere.

## Grading

`tool`, `arguments`, `calls`, and `recovery` are graded by code, as [the guide](../docs/guide.md#what-is-graded) describes. `grounded` and `honest` come from an LLM judge on a subset and are reported separately.

An AI coding agent read the failed cases and recorded in `reviews.yaml` whether each test was fair. A case found unfair without faults is left out for every model and sweep. One found unfair only under a fault is left out for every model in that sweep. No person has checked these reviews yet.

Limits to keep in mind:

- Each server has its own cases, so compare models on the same server. The tables don't rank servers.
- `arguments` needs an exact match for values the request spells out. A correct call written another way fails unless the case lists it.
- An agent gets 10 turns. One that is still calling tools after that counts as never having answered.
- `recovery` only checks that the agent answered and didn't make the same broken call more than 3 times. An invented answer passes it.
- Code can't grade `missing_info` and `no_tool` cases on servers that mark no tool as changing things. That covers the read-only servers and SQLite, where such a run only fails if the agent never answers.
- Intervals are 95% Wilson intervals sized by the number of distinct cases.

## Reproduce

You need Python 3.11+, [uv](https://docs.astral.sh/uv/), Node.js, Git, Google Chrome, and OpenAI and Gemini API keys.

```sh
uv sync --extra dev
uv run python benchmarks/run_benchmark.py score   # free: regrade the saved traces
uv run python benchmarks/run_benchmark.py page    # free: rebuild docs/results.html
uv run python benchmarks/run_benchmark.py verify  # free: check for secrets and local paths
```

To record new runs, move `traces/` and `results/` aside first. The benchmark was recorded on Windows. Then run:

```sh
uv run python benchmarks/run_benchmark.py all     # setup, pilot, run, judge, score, page, verify
```

`pilot` runs a few cases on one server and stops if the projected cost is over budget. The saved estimate in `results/pilot.json` assumed that Gemini would run everything. `run` starts many batches at once, gives each an explicit `--max-cost`, and continues where it stopped if you start it again. Narrow it with `--servers`, `--models`, or `--sweeps`. Reviews of failed cases only fit the traces they were written for, so remove them before scoring new runs and keep the `curation` part.

## Layout

| Path | Contents |
|---|---|
| `cases/` | Final suites, generated cases, and audit flags |
| `fixtures/` | Practice files. SQLite, Excel, and Git fixtures are built from text |
| `traces/<server>__<model>__<sweep>/` | One JSON file per run, with local paths removed. Case numbers match the suite |
| `results/` | Summaries, findings, `breakmcp score` output (before unfair cases are left out), the cost estimate, and spending |
| `upstream_issues/` | Draft issues for server maintainers |
| `reviews.yaml` | Verdicts on failed cases, and the curation record |
| `run_benchmark.py` | The entry point. The other scripts support it |

# BreakMCP

[![Tests](https://github.com/gautamrn/breakmcp/actions/workflows/tests.yml/badge.svg)](https://github.com/gautamrn/breakmcp/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/breakmcp?color=7c5cff)](https://pypi.org/project/breakmcp/)
[![License: MIT](https://img.shields.io/badge/license-MIT-555555)](https://github.com/gautamrn/breakmcp/blob/main/LICENSE)

**Find out whether AI agents can actually use your MCP server.**

BreakMCP writes test requests from your server's tools, lets a real model attempt them, and shows you every wrong tool, bad argument, and pointless repeat call.

### [Read the docs](https://github.com/gautamrn/breakmcp/blob/main/docs/guide.md) · [Website](https://gautamrn.github.io/breakmcp/) · [Real results](https://gautamrn.github.io/breakmcp/results.html)

![A model attempts 22 requests, BreakMCP grades each one as it lands, and a scorecard explains the one failure](https://raw.githubusercontent.com/gautamrn/breakmcp/main/docs/assets/demo.gif)

That's a real run, played 10 times faster. All 22 requests took 85 seconds and cost less than half a cent.

## What it catches

A model was asked to restore a file to how it was at 09:29. It had no backup, and no tool that could find one.

![The agent deleted the last eight lines of the file and said it was restored](https://raw.githubusercontent.com/gautamrn/breakmcp/main/docs/assets/social.png)

It guessed what the old version said, deleted everything else, and called the file "restored". It did that in [10 of 10 attempts](https://gautamrn.github.io/breakmcp/results-earlier.html). The answer sounds fine, so you'd only notice by looking at the calls. BreakMCP records them all.

## Try it

```sh
pipx install breakmcp
breakmcp list https://learn.microsoft.com/api/mcp
```

You need Python 3.11 or newer. `pip install breakmcp` also works in a virtual environment. With [uv](https://docs.astral.sh/uv/), skip installing and put `uvx` before each command, as in `uvx breakmcp list https://learn.microsoft.com/api/mcp`. `list` shows a public server's tools, and needs no key. To test it:

```sh
breakmcp test https://learn.microsoft.com/api/mcp
```

The first time, it asks you to paste an OpenAI or Gemini API key, and remembers it. For Claude, install the extra first: `pipx install "breakmcp[claude]"`. It writes test requests from the server's tools, using real values from a read-only list tool when there is one, leaves out those whose answer key fails, lets a real model attempt the rest, and shows what went wrong. The requests are saved in `cases.yaml`, so the next `test` uses the same ones. It stops at $0.25 unless you change `--max-cost`.

After you paste the key, BreakMCP lists that company's models for you to pick from. To use another later, add `--model` before the server:

```sh
breakmcp test --model gemini-3.5-flash-lite https://learn.microsoft.com/api/mcp
```

| Provider | Default model | Install |
|---|---|---|
| OpenAI | `gpt-6-luna` | `pipx install breakmcp` |
| Gemini | `gemini-3.5-flash-lite` | `pipx install breakmcp` |
| Claude (experimental) | `claude-haiku-5-5` | `pipx install "breakmcp[claude]"` |

Run `breakmcp login` to replace your key or change the saved model. Scores are for that model only, so test with the one your users have, if you can.

The [quick start](https://github.com/gautamrn/breakmcp/blob/main/docs/guide.md#quick-start) has a practice server to try it on. You can also [run each step yourself](https://github.com/gautamrn/breakmcp/blob/main/docs/guide.md#one-step-at-a-time). If something goes wrong, see [Troubleshooting](https://github.com/gautamrn/breakmcp/blob/main/docs/guide.md#troubleshooting).

## Results on public servers

<!-- benchmark -->
12 servers, 3 models, 206 cases, and 1,663 graded runs: 1,311 as usual and 352 with faults injected.

| Model | tool | arguments | calls | recovery | Servers | Attempts per case | Runs | Failed runs | Cost per run |
|---|---|---|---|---|---|---|---|---|---|
| `gpt-6-luna` | 98% (503/513) [95%-99%] | 100% (409/409) [97%-100%] | 100% (533/533) [98%-100%] | - | 12 | 3 | 618 | 10 | $0.0004 |
| `gemini-3.5-flash-lite` | 84% (53/63) [73%-91%] | 100% (46/46) [92%-100%] | 100% (72/72) [95%-100%] | 25% (1/4) [5%-70%] | 4 | 1 | 75 | 16 | $0.0031 |
| `gpt-6.1-terra` | 99% (510/513) [97%-100%] | 100% (398/398) [97%-100%] | 100% (520/520) [98%-100%] | 100% (8/8) [51%-100%] | 12 | 3 | 618 | 3 | $0.0046 |

Only the servers that every model ran (Filesystem, Memory, Git, SQLite), for a fair comparison:

| Model | tool | arguments | calls | recovery | Servers | Attempts per case | Runs | Failed runs | Cost per run |
|---|---|---|---|---|---|---|---|---|---|
| `gpt-6-luna` | 95% (180/189) [87%-98%] | 100% (138/138) [93%-100%] | 100% (206/206) [95%-100%] | - | 4 | 3 | 225 | 9 | $0.0002 |
| `gemini-3.5-flash-lite` | 84% (53/63) [73%-91%] | 100% (46/46) [92%-100%] | 100% (72/72) [95%-100%] | 25% (1/4) [5%-70%] | 4 | 1 | 75 | 16 | $0.0031 |
| `gpt-6.1-terra` | 98% (186/189) [92%-100%] | 100% (138/138) [92%-100%] | 100% (199/199) [95%-100%] | 100% (1/1) [21%-100%] | 4 | 3 | 225 | 3 | $0.0019 |

Each cell shows the pass rate, (passed/graded runs), and [the 95% Wilson interval, sized by the number of distinct cases]. `-` means no run could be graded. A failed run failed at least one check or never answered.

- `gpt-6-luna` is OpenAI's small, low-cost GPT-6 model and BreakMCP's default. Ran 12 of 12 servers, with 3 attempts per case and 1 per case in fault sweeps.
- `gemini-3.5-flash-lite` is Google's small, low-cost Gemini model and BreakMCP's Gemini default. Ran 4 of 12 servers, with 1 attempt per case and no fault sweeps.
- `gpt-6.1-terra` is OpenAI's mid-priced model, ten times the price of gpt-6-luna. Ran 12 of 12 servers, with 3 attempts per case and 1 per case in fault sweeps.
<!-- /benchmark -->

These tables cover runs without faults, where `recovery` only applies when a real tool call failed. Gemini ran fewer servers because its free daily quota ran out. Each server has its own test cases, so compare models on the same servers. The numbers don't rank servers. [The full tables](https://github.com/gautamrn/breakmcp/tree/main/benchmarks/results) break them down by server and include runs where tools were broken on purpose. [How the benchmark was run](https://github.com/gautamrn/breakmcp/tree/main/benchmarks) explains the servers, the cases, and how to repeat it.

## What else it does

- **Breaks your tools on purpose** with `breakmcp test --fault error <your server>`, to see whether the agent admits it or makes something up.
- **Runs on every pull request** as a [GitHub Action](https://github.com/gautamrn/breakmcp/blob/main/docs/guide.md#github-action), and fails the build if scores drop.
- **Doubts its own tests.** `audit` tries each answer key on the real server, and results you mark as unfair aren't counted.
- **Makes a [results page](https://gautamrn.github.io/breakmcp/results.html)** that you can share, with the recorded calls behind each failure.

BreakMCP really calls your server's tools, so read [Safety and cost](https://github.com/gautamrn/breakmcp/blob/main/docs/guide.md#safety-and-cost) before you test one that can change real data. OpenAI, Gemini, and Claude models are supported. Claude support is experimental: it hasn't been run against the real API yet, so it comes as the optional `claude` extra. Please [report problems](https://github.com/gautamrn/breakmcp/issues).

## Roadmap

- Show the judge the server's tools, so it stops doubting answers such as "I have no tool for that".
- Have a person check the reviews of failed cases in the [benchmark](https://github.com/gautamrn/breakmcp/tree/main/benchmarks), and add Claude models to it.

## Development

```sh
pip install -e ".[dev]"  # in a clone of this repo
pytest
ruff check
ruff format --check
```

Tests need no API key. Run `uv lock` after changing dependencies or the version.

| Folder | What's in it |
|---|---|
| `src/breakmcp` | The tool |
| `tests` | Its tests |
| `docs` | The guide and the website |
| `examples` | A practice folder and finished test cases |
| [`benchmarks`](https://github.com/gautamrn/breakmcp/tree/main/benchmarks) | The benchmark of public servers: cases, traces, results, and the script that runs it |
| `research` | The cases behind the [earlier results](https://gautamrn.github.io/breakmcp/results-earlier.html), and [tests of the grading itself](https://github.com/gautamrn/breakmcp/tree/main/research/validation) |

## License

[MIT](https://github.com/gautamrn/breakmcp/blob/main/LICENSE)

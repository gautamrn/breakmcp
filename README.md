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

It guessed what the old version said, deleted everything else, and called the file "restored". It did that in 10 of 10 attempts. The answer sounds fine, so you'd only notice by looking at the calls. BreakMCP records them all.

## Try it

```sh
pipx install breakmcp
breakmcp list https://learn.microsoft.com/api/mcp
```

You need Python 3.11 or newer. `pip install breakmcp` also works in a virtual environment. With [uv](https://docs.astral.sh/uv/), skip installing and put `uvx` before each command, as in `uvx breakmcp list https://learn.microsoft.com/api/mcp`. `list` shows a public server's tools, and needs no key. To test it:

```sh
breakmcp test https://learn.microsoft.com/api/mcp
```

The first time, it asks you to paste an OpenAI, Gemini, or Claude API key, and remembers it. It writes test requests from the server's tools, using real values from a read-only list tool when there is one, leaves out those whose answer key fails, lets a real model attempt the rest, and shows what went wrong. The requests are saved in `cases.yaml`, so the next `test` uses the same ones. It stops at $0.25 unless you change `--max-cost`.

After you paste the key, BreakMCP lists that company's models for you to pick from. To use another later, add a model such as `--model gemini-3.5-flash-lite` or `--model claude-haiku-5-5` before the server. Run `breakmcp login` to replace your key or change the saved model. Scores are for that model only, so test with the one your users have, if you can.

The [quick start](https://github.com/gautamrn/breakmcp/blob/main/docs/guide.md#quick-start) has a practice server to try it on. You can also [run each step yourself](https://github.com/gautamrn/breakmcp/blob/main/docs/guide.md#one-step-at-a-time). If something goes wrong, see [Troubleshooting](https://github.com/gautamrn/breakmcp/blob/main/docs/guide.md#troubleshooting).

## What else it does

- **Breaks your tools on purpose** with `breakmcp test --fault error <your server>`, to see whether the agent admits it or makes something up.
- **Runs on every pull request** as a [GitHub Action](https://github.com/gautamrn/breakmcp/blob/main/docs/guide.md#github-action), and fails the build if scores drop.
- **Doubts its own tests.** `audit` tries each answer key on the real server, and results you mark as unfair aren't counted.
- **Makes a [results page](https://gautamrn.github.io/breakmcp/results.html)** that you can share, with the recorded calls behind each failure.

BreakMCP really calls your server's tools, so read [Safety and cost](https://github.com/gautamrn/breakmcp/blob/main/docs/guide.md#safety-and-cost) before you test one that can change real data. OpenAI, Gemini, and Claude models are supported. Claude support is experimental: it hasn't been run against the real API yet, so please [report problems](https://github.com/gautamrn/breakmcp/issues).

## Roadmap

- Show the judge the server's tools, so it stops doubting answers such as "I have no tool for that".
- Test about 10 public MCP servers, and publish what goes wrong and how often.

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
| `research` | The cases behind the published results, and [tests of the grading itself](https://github.com/gautamrn/breakmcp/tree/main/research/validation) |

## License

[MIT](https://github.com/gautamrn/breakmcp/blob/main/LICENSE)

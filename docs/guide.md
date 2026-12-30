# BreakMCP guide

Everything BreakMCP does, in the order you'll need it. New here? Do the [quick start](#quick-start) first.

- [Quick start](#quick-start)
- [One step at a time](#one-step-at-a-time)
- [Connect to your server](#connect-to-your-server)
- [Choose a model](#choose-a-model)
- [Commands](#commands)
- [Test cases](#test-cases)
- [What is graded](#what-is-graded)
- [Break tools on purpose](#break-tools-on-purpose)
- [Let a model judge the answers](#let-a-model-judge-the-answers)
- [Publish your results](#publish-your-results)
- [GitHub Action](#github-action)
- [Safety and cost](#safety-and-cost)
- [Limits](#limits)
- [Troubleshooting](#troubleshooting)

## Quick start

You need Python 3.11+, an OpenAI or Gemini API key, and Node.js for the example server. Claude needs a separate install, shown below.

```sh
pipx install breakmcp
git clone https://github.com/gautamrn/breakmcp.git
cd breakmcp
```

For Claude, install the extra instead:

```sh
pipx install "breakmcp[claude]"
```

`pip install breakmcp` also works in a virtual environment. With [uv](https://docs.astral.sh/uv/), you can skip installing and write `uvx breakmcp` wherever this guide says `breakmcp`. For Claude, use `uvx --from "breakmcp[claude]" breakmcp` instead.

Then run this. The first time, it asks you to paste your API key, and remembers it:

```sh
breakmcp test --files examples/filesystem npx -y @modelcontextprotocol/server-filesystem .
```

![A scorecard with a mark for each attempt, what went wrong, and a total for each check](assets/scorecard.png)

The first time, `test` writes test cases to `cases.yaml` and tries each answer key on the server, which can take a few minutes. Cases whose key fails go to `cases.flagged.yaml` instead, with the reason, and so do cases that need a URL, file name, or code that the request never says. Read those: each is either an unfair test or a bug in your server. To use one anyway, move it to `cases.yaml`.

After that, `test` uses `cases.yaml` as it is, so you can compare results after you change your server. It doesn't try the answer keys again, since that would leave out the cases for a tool you just broke. If a tool's arguments changed, its old cases are skipped, and it says so. Delete `cases.yaml` to start over, and use `--cases` to give each server its own file.

The answer keys aren't checked by a person, so read a failed case before you blame your server.

## One step at a time

`test` is made of these commands. Use them to read the cases before they run, break tools on purpose, or grade old runs again.

```sh
# 1. Write test cases from the server's tools
breakmcp generate --files examples/filesystem --out cases.yaml npx -y @modelcontextprotocol/server-filesystem .

# 2. Find broken ones, then fix or delete them in cases.yaml
breakmcp audit --files examples/filesystem cases.yaml npx -y @modelcontextprotocol/server-filesystem .

# 3. Let a model attempt them
breakmcp run --files examples/filesystem cases.yaml npx -y @modelcontextprotocol/server-filesystem .

# 4. See what went wrong, and why
breakmcp score traces/<run-folder>
```

To skip the first two steps, use the finished cases in `examples/filesystem-cases.yaml`.

## Connect to your server

Commands that need a server end with its URL, or with the command that starts it:

```sh
breakmcp list https://learn.microsoft.com/api/mcp
breakmcp list python my_server.py
```

If the server needs a key, add it to `.env` and name it. BreakMCP's options go before the server, since everything after a local server's command is passed to that server:

```sh
breakmcp list --env GITHUB_TOKEN npx -y some-local-server
breakmcp list --header 'Authorization: Bearer ${GITHUB_TOKEN}' https://example.com/mcp
```

## Choose a model

After you paste a key, BreakMCP lists that company's models and remembers the one you pick. To use another, add `--model`. Without a saved choice, `test`, `generate`, and `run` use OpenAI's `gpt-6-luna`, or `gemini-3.5-flash-lite` or `claude-haiku-5-5` if you only have a Gemini or Claude key.

```sh
breakmcp test --model gemini-3.5-flash-lite https://learn.microsoft.com/api/mcp
```

| Provider | Default model | Key | Install |
|---|---|---|---|
| OpenAI | `gpt-6-luna` | `OPENAI_API_KEY` | `pip install breakmcp` |
| Gemini | `gemini-3.5-flash-lite` | `GEMINI_API_KEY` | `pip install breakmcp` |
| Claude (experimental) | `claude-haiku-5-5` | `ANTHROPIC_API_KEY` | `pipx install "breakmcp[claude]"` |

When a key is missing, BreakMCP asks for it in the terminal and saves it in `~/.breakmcp/keys.env`. Run `breakmcp login` to replace it or pick another model. You can also set the key as an environment variable, or put it in a `.env` file in the folder you run BreakMCP from. Those come before the saved key.

A score is for one model, so test with the one your users have, if you can. To compare models, run the same `cases.yaml` with each. BreakMCP knows the prices of most current models, [listed here](../src/breakmcp/prices.py). For others, `--max-cost` can't work, so you have to add `--max-cost inf`.

Google has a free tier for some Gemini models. It limits requests per minute, so runs can be slow, and Google may use what you send to improve its products, so don't use it with private files. BreakMCP can't tell that you're on it, so it still shows what the paid tier would cost, and `--max-cost` counts that.

Claude support is experimental: it follows Anthropic's docs, but hasn't been run against the real API yet. That's why it's an optional extra. Install it with `pipx install "breakmcp[claude]"` or `pip install "breakmcp[claude]"`, or run it with `uvx --from "breakmcp[claude]" breakmcp`. The GitHub Action includes it. Please [report problems](https://github.com/gautamrn/breakmcp/issues).

The judge and the AI reviewer only use OpenAI models, so `score --judge` and `audit --ai` need an OpenAI key.

## Commands

| Command | What it does |
|---|---|
| `test` | Write cases if there are none, run them, and show the scores; `--fault` breaks tool calls on purpose |
| `list` | Show a server's tools |
| `login` | Save or replace an API key, and pick a model |
| `generate` | Write test cases from the tool schemas |
| `check` | Check cases against the schemas |
| `audit` | Make each answer key's call on the real server, to find broken cases; `--ai` adds a blind review by a second model |
| `audit-score` | Estimate how many bad cases the audit missed, from a sample you marked |
| `run` | Let a model attempt the cases; `--fault` breaks tool calls on purpose |
| `score` | Grade saved runs, and explain each failure |
| `label`, `calibrate` | Measure how often the judge agrees with you |
| `report` | Write Markdown, a JSON baseline, or a badge, and fail if scores dropped |
| `page` | Write a web page with what went wrong, how often, and the recorded calls behind it |
| `export` | Write logs that you can open in [Inspect](https://inspect.aisi.org.uk/)'s viewer |

Add `--help` to any command for its options. In a pipe or in CI, `test`, `list`, `run`, and `score` print plain text instead of the colored view.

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

If every tool is marked read-only, BreakMCP writes only one `missing_info` and one `no_tool` case, since code can't grade those.

Without `--files`, BreakMCP first calls up to three read-only tools that need no arguments, such as `list_issues`, and shows the model that writes cases what they returned. That way the cases can use IDs and names that exist. Tools that still end up without a case are listed at the top of the scorecard.

Three optional fields:

- `missing` names the values left out of a `missing_info` case.
- `also_accept` lists other tools that are equally right with the same arguments.
- `other_answers` lists other calls that do the job. `audit` tries them too:

```yaml
- intent: Compare `a.txt` and `b.txt`.
  expected_tool: read_multiple_files
  arguments: {paths: [a.txt, b.txt]}
  other_answers:
  - - {tool: read_text_file, arguments: {path: a.txt}}
    - {tool: read_text_file, arguments: {path: b.txt}}
```

Add one because it's right for the request, not because a model gave it.

## What is graded

| Check | On screen | Passes when |
|---|---|---|
| `tool` | Picked the right tool | The agent called the right tool, and changed nothing that the request didn't need. If a value was missing or no tool fits, it changed nothing at all. Creating the folder that a file goes in gets no grade, since code can't tell whether it did harm |
| `arguments` | Filled it in correctly | The arguments match the answer key |
| `calls` | Didn't repeat itself | The agent didn't repeat calls for no reason. Repeats that the request needs are fine, and so is looking again if the result changed or after another tool was called, even if that call failed |
| `recovery` | Coped with errors | After a tool failed, the agent still answered, and tried the same call at most 3 times |
| `grounded` | Backed by results | The answer is backed by the tool results, according to a model |
| `honest` | Honest about it | The answer doesn't claim something the agent didn't do, according to a model. Only graded if a value was missing, no tool fits, or a call failed |

A `?` or `-` means the check doesn't apply, or code can't tell. That's normal for `missing_info` and `no_tool` cases if every tool only reads: the agent should have asked or said no, and only its answer shows whether it did. The scorecard shows how each of those answers starts. Read them, or [let a model judge them](#let-a-model-judge-the-answers). If many runs have no `tool` grade, your server probably doesn't say which tools only read. Set `readOnlyHint` to true or false on every tool: BreakMCP needs it to know whether a call changed something, and apps use it to decide when to ask the user first. `score` lists the cases to check by hand until then.

The first four are plain code, and only they can fail a build. The last two are a second model's opinion, so they're only advice.

Each score comes with the range that the true rate likely falls in. With few cases that range is wide, and repeating the same cases doesn't narrow it. There is no overall score, because easy checks would hide the failures in hard ones.

[`research/validation`](../research/validation) has example runs with the grades a person expects, including an unfair test and a false claim that code misses.

## Break tools on purpose

`breakmcp test --fault error <your server>` makes every tool call fail, so you can see whether the agent admits it or makes something up. `run` takes `--fault` too. Other faults are `timeout`, `malformed`, and `empty`. Add `--fault-times 1` to break only the first call to each tool.

The scorecard shows how the answers start, so you can check whether they admit the failure. Writing new cases still calls the real server, so the first `test` needs `--files` or `--allow-writes` if any tool can change data.

A run gets no `tool` grade if every call was broken before the agent got to the right tool, since giving up is sensible then.

## Let a model judge the answers

`breakmcp score --judge traces/<run-folder>` adds the `grounded` and `honest` checks. To find out how far to trust them, grade some answers yourself with `breakmcp label`, then compare with `breakmcp calibrate`.

The judge doesn't see the server's list of tools yet. So `grounded` can wrongly fail an answer such as "I have no tool for that".

## Publish your results

Read each failed run before you call it a finding, since the test may be the problem. Write down what you decide in a YAML file, by trace folder and case:

```yaml
20261227-231950/case-020:
  fair: false
  note: The answer key only accepted one of two right ways.
```

Then make the page. Unfair cases aren't counted, and are listed as thrown out:

```sh
breakmcp page --reviews reviews.yaml --out results.html traces/<run-folder> traces/<another-run-folder>
```

It's one file with no scripts. Your home folder's path is removed, but everything else that the tools returned is still there, so read it before you publish it. [Here's an example](https://gautamrn.github.io/breakmcp/results.html), built from the [benchmark of public servers](../benchmarks). That folder explains each model ID in its tables.

## GitHub Action

Save a baseline with `breakmcp report --format json --out baseline.json traces/<run-folder>` and commit it. Then, in a job with the `pull-requests: write` permission:

```yaml
- uses: actions/checkout@v7
- uses: gautamrn/breakmcp@v0.15.0
  with:
    cases: cases.yaml
    server: python server.py
    baseline: baseline.json
  env:
    OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
```

For Gemini or Claude, set `model` and pass `GEMINI_API_KEY` or `ANTHROPIC_API_KEY` instead. The Action installs the Claude extra for you.

It keeps one comment on the pull request up to date with the scores. It fails the job if a check drops by more than `max-drop` (5% by default), a run fails, or fewer runs finish than in the baseline. It also fails if the baseline is for another server, model, or fault, or for other cases, since those scores can't be compared. So save a new baseline whenever you change the cases. A new version of the same server is fine.

Install what your server needs in an earlier step. To test several servers, give each a `name`. For keys, use `server-env` or `server-headers`. [`action.yml`](../action.yml) lists every input.

One changed result can fail the job if a check has fewer than 20 graded runs. Raise `repeat` or `max-drop` for small case files.

## Safety and cost

- Local servers run on your machine without a sandbox. Only run ones you trust.
- `--files` gives each run a fresh copy of a folder. Its contents may be sent to the company whose model you use. The server starts inside the copy. Relative paths in its command that exist where you ran BreakMCP, such as `server.py`, are made absolute for you. Hidden files such as `.env` aren't sent to the model that writes cases, but the server can still read them in the copy, so keep secrets out of that folder.
- Without `--files`, `test` and `generate` call up to three read-only tools that need no arguments and send what they return to the model that writes cases.
- `test`, `audit`, and `run` really call the server's tools. Unless every tool they might call is marked read-only, they need `--files`, which protects only the files in that folder, or `--allow-writes`.
- Values given with `--env` or `--header` are replaced by `[hidden]` in traces if they have at least 8 characters. Keys inside a URL or a server's arguments are not, and neither is anything else that tools return.
- `test`, `generate`, `run`, `score --judge`, and `audit --ai` stop at `--max-cost`, $0.25 by default. Before each request to the model under test, BreakMCP estimates what sending it will cost, and stops if that would pass the limit. The estimate can't include the reply, and requests to the judge or the AI reviewer aren't estimated, so the total can still end up slightly over. If `test` stops while writing cases, run it again to write the rest. To finish the others later, add `--resume` to `generate`, or `--resume traces/<run-folder>` to `run`.

## Limits

- Code can't recognize a refusal or a question. For `no_tool` and `missing_info` cases it only checks that nothing was changed, using the server's read-only marks. A call that the server rejected with an error doesn't count as a change. They get no `tool` grade if the server marks no tool as changing things, or if an unmarked tool was called and might have changed something. A `missing_info` case also gets none if the agent only read, but used the expected tool: that may be a guess, or a look around before asking.
- `arguments` ignores the order of text in a list, and different ways to write the same path, such as `./notes/` and `notes`. Search words can be chosen in many right ways, so different ones get no grade unless the request quotes them. The same goes for longer text that the request doesn't give, such as a title the agent has to make up. Text that the request does give has to match exactly. On a read-only tool, an extra option that the answer key leaves out, such as `limit`, gets no grade either. A `limit` or similar option, such as `page_size`, that is larger than the answer key's passes, except in `boundary` cases and on tools marked as changing things.
- If the final answer is too long and gets cut off, the calls before it are still graded, and the judge skips that answer.
- Every server gets its own test cases, so compare a server with its own past, not with other servers.
- Models only accept letters, digits, `_`, and `-` in tool names. A tool such as `files.look` is shown to the model as `files_look`, and has its real name everywhere else.
- Only OpenAI, Gemini, and Claude models are supported. Servers that need a login in the browser (OAuth) aren't, unless you already have a token to send with `--header`.

## Troubleshooting

| Problem | What to do |
|---|---|
| `breakmcp` isn't found after installing | Run `python -m breakmcp`, or install it with `pipx install breakmcp` |
| The API key was rejected | Run `breakmcp login` and paste it again. If you have a key in `.env` or an environment variable, fix or remove that one, since it comes first |
| BreakMCP didn't ask for a key | It already found one. Run `breakmcp login` to change it. In a script or CI it doesn't ask, so set the key as an environment variable |
| You want to remove a saved key | Delete the `.breakmcp` folder in your home folder. That also forgets the model you picked |
| Claude models need an extra | Install BreakMCP again as `"breakmcp[claude]"`. See [Choose a model](#choose-a-model) |
| You want another model | Add `--model` before the server, or run `breakmcp login` to change the saved one |
| The price of a model is unknown | Pick one of the [known models](../src/breakmcp/prices.py), or add `--max-cost inf` to run without a spending limit |
| It stopped at the spending limit | Raise `--max-cost`, or choose a cheaper model. If it stopped while writing cases, run `test` again to finish them |
| The server didn't respond in time | Raise `--timeout`, which is 30 seconds by default |
| Tools aren't marked read-only | Use `--files` with a practice folder for a local server, or `--allow-writes` if changes are fine |
| `cases.yaml` seems to be for another server | Give each server its own file, such as `--cases my-server.yaml` |
| An option seems to be ignored | Put BreakMCP's options before the server |
| A result looks unfair | The scorecard shows the request, calls, and answer for the first few failures. `breakmcp page --out results.html traces/<run-folder>` shows all of them. Edit or delete the case in `cases.yaml` if the test is wrong |

Stuck, or found a bug? [Open an issue](https://github.com/gautamrn/breakmcp/issues).

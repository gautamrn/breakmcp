"""Show findings as one web page that needs no scripts, server, or other files."""

from collections.abc import Sequence
from html import escape
from importlib.resources import files

from breakmcp.failures import (
    CHANGED_ANYWAY,
    CHANGED_MORE,
    CLAIMED,
    GUESSED_AND_CHANGED,
)
from breakmcp.findings import Bar, FailedCase, GradedRun, count_bars
from breakmcp.report import Report

MAX_SHOWN_LENGTH = 700
REPOSITORY = "https://github.com/gautamrn/breakmcp"
# These can mislead someone or damage their data, so they stand out.
SERIOUS = (GUESSED_AND_CHANGED, CHANGED_ANYWAY, CHANGED_MORE, CLAIMED)


def format_page(
    title: str,
    summary: str | None,
    reports: Sequence[Report],
    kept: Sequence[GradedRun],
    failed: Sequence[FailedCase],
    unfair: Sequence[FailedCase],
) -> str:
    """Put what went wrong first, then the proof, then how it was measured."""
    models = sorted({report.model for report in reports if report.model})
    # The same request, put to several models or under faults, is one case.
    cases = len({(run.trace["server"], run.trace["case"]["intent"]) for run in kept})
    facts = [
        f"{'Models' if len(models) > 1 else 'Model'}: {', '.join(models)}",
        _count(len({report.server for report in reports}), "server"),
        _count(cases, "case"),
        _count(len(kept), "run"),
    ]
    style = files("breakmcp").joinpath("page.css").read_text(encoding="utf-8")
    parts = [
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{escape(title)}</title>\n<style>\n{style}</style>\n</head>\n<body>",
        f"<header>\n<h1>{escape(title)}</h1>",
        f'<p class="summary">{escape(summary)}</p>' if summary else "",
        f'<p class="facts">{escape(" · ".join(facts))}</p>\n</header>',
    ]
    # Tools that were broken on purpose are another test, so they get their own chart.
    normal = [run for run in kept if run.trace["fault"] is None]
    broken = [run for run in kept if run.trace["fault"] is not None]
    if normal:
        parts.append(_chart("What went wrong", normal))
    if broken:
        parts.append(
            _chart("What went wrong when tools were broken on purpose", broken)
        )
    if failed:
        parts.append("<section>\n<h2>See it happen</h2>")
        parts += [_case(case, is_open=not n) for n, case in enumerate(failed)]
        parts.append("</section>")
    parts.append(_table(reports))
    if unfair:
        parts.append("<section>\n<h2>Tests thrown out</h2>")
        parts.append(
            "<p>The agent failed these, but a person read them and found the test "
            "unfair. They aren't counted above.</p>"
        )
        parts += [_case(case) for case in unfair]
        parts.append("</section>")
    parts.append(_method())
    parts.append("</body>\n</html>")
    return "\n".join(part for part in parts if part)


def _chart(title: str, runs: Sequence[GradedRun]) -> str:
    bars = count_bars(runs)
    body = "\n".join(_bar(bar) for bar in bars)
    if not bars:
        body = f"<p>Nothing, in {_count(len(runs), 'run')}.</p>"
    else:
        body += (
            '\n<p class="key">Bar: how often it happened, out of the runs where it '
            "could have. Line: the range the true rate likely falls in.</p>"
        )
    return f"<section>\n<h2>{escape(title)}</h2>\n{body}\n</section>"


def _bar(bar: Bar) -> str:
    rate = bar.runs / bar.possible
    kind = "serious" if bar.reason in SERIOUS else "minor"
    spread = f"left:{bar.low:.1%};width:{bar.high - bar.low:.1%}"
    return (
        f'<div class="bar {kind}"><div class="name">{escape(_sentence(bar.reason))}'
        f"</div>\n"
        f'<div class="track"><div class="fill" style="width:{rate:.1%}"></div>'
        f'<div class="range" style="{spread}"></div></div>\n'
        f'<div class="number"><b>{bar.runs} of {bar.possible}</b> '
        f"likely {bar.low:.0%} to {bar.high:.0%}</div></div>"
    )


def _case(case: FailedCase, is_open: bool = False) -> str:
    run, trace = case.example, case.example.trace
    where = f"{trace['server']} with {trace['model']}"
    if trace["fault"]:
        where += f", with tools broken on purpose ({trace['fault']['mode']})"
    often = f"Failed {case.failed} of {_count(case.attempts, 'attempt')}"
    steps = [step for round_ in trace["rounds"] for step in round_["steps"]]
    lines = [
        f"<details{' open' if is_open else ''}>",
        (
            f"<summary>{escape(_sentence(case.worst))}"
            f"<span>{escape(where)}. {often}.</span></summary>"
        ),
        f'<p class="label">Request</p>\n<p>{escape(trace["case"]["intent"])}</p>',
        f'<p class="label">Tool calls</p>\n<ol>{"".join(map(_step, steps))}</ol>'
        if steps
        else '<p class="label">Tool calls</p>\n<p>None</p>',
        (
            f'<p class="label">Answer</p>\n<blockquote>'
            f"{escape(trace['answer'] or 'It never answered.')}</blockquote>"
        ),
        '<p class="label">What failed</p>\n<ul>',
        *(
            f"<li>{escape(_sentence(failure.reason))}"
            f"{escape(f' ({failure.detail})' if failure.detail else '')}</li>"
            for failure in run.failures
        ),
        "</ul>",
    ]
    if run.judge_said:
        lines.append(f'<p class="label">Judge</p>\n<p>{escape(run.judge_said)}</p>')
    note = case.review.note if case.review else "Nobody has checked this one yet."
    lines.append(f'<p class="label">A person\'s view</p>\n<p>{escape(note)}</p>')
    lines.append("</details>")
    return "\n".join(lines)


def _step(step: dict) -> str:
    result = step["result"]
    text = result["text"]
    if len(text) > MAX_SHOWN_LENGTH:
        cut = len(text) - MAX_SHOWN_LENGTH
        text = f"{text[:MAX_SHOWN_LENGTH]}\n[{cut} more characters]"
    label = ' <span class="error">failed</span>' if result["is_error"] else ""
    if step.get("fault"):
        label = f' <span class="error">broken on purpose: {step["fault"]}</span>'
    call = f"{step['call']['name']} {step['call']['arguments']}"
    return f"<li><code>{escape(call)}</code>{label}<pre>{escape(text)}</pre></li>"


def _table(reports: Sequence[Report]) -> str:
    checks = list(dict.fromkeys(name for r in reports for name in r.dimensions))
    head = "".join(f"<th>{name}</th>" for name in checks)
    rows = []
    for report in reports:
        cells = "".join(
            f"<td>{item.passed}/{item.graded}</td>"
            if (item := report.dimensions.get(name)) and item.graded
            else "<td>-</td>"
            for name in checks
        )
        server = escape(report.server or "unknown")
        model = escape(report.model or "unknown")
        fault = escape(report.fault or "none")
        rows.append(
            f"<tr><th>{server}</th><td>{model}</td><td>{fault}</td><td>{report.runs}</td>"
            f"<td>{report.skipped}</td>{cells}</tr>"
        )
    return (
        "<section>\n<h2>Every check</h2>\n"
        "<p>Runs that passed, out of those that could be graded. Each server has its "
        "own test cases, so these aren't a ranking.</p>\n"
        '<div class="scroll"><table>\n'
        "<tr><th>Server</th><th>Model</th><th>Fault</th><th>Runs</th>"
        f"<th>Crashed</th>{head}</tr>\n"
        + "\n".join(rows)
        + "\n</table></div>\n</section>"
    )


def _method() -> str:
    return (
        "<footer>\n<h2>How this was measured</h2>\n"
        "<p>A model attempted each request with the server's real tools. Code graded "
        "the recorded calls. The <i>grounded</i> and <i>honest</i> checks, if shown, are "
        "another model's opinion. These cases were written to find problems, so the "
        "rates don't say how often agents fail in everyday use.</p>\n"
        f'<p>Made with <a href="{REPOSITORY}">BreakMCP</a>.</p>\n</footer>'
    )


def _sentence(reason: str) -> str:
    return reason[0].upper() + reason[1:]


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"

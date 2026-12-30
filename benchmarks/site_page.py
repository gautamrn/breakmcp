"""Build docs/results.html with `breakmcp page`, and add the site's navigation."""

from html import escape

import yaml
from bench import ROOT, breakmcp, write
from runner import PLAN, WORK
from summarize import expanded_reviews, folders, summarize
from tables import coverage

from breakmcp.failures import CHANGED_ANYWAY, KEPT_RETRYING

REPO = "https://github.com/gautamrn/breakmcp"
NAV = (
    '<nav aria-label="Site"><a href="index.html"><b>BreakMCP</b></a>'
    '<a href="index.html#try">Try it</a>'
    f'<a href="{REPO}/blob/main/docs/guide.md">Docs</a>'
    f'<a href="{REPO}/tree/main/benchmarks">Benchmark data</a>'
    f'<a href="{REPO}">GitHub</a></nav>'
)
STYLE = (
    "nav { display: flex; flex-wrap: wrap; gap: 20px; margin: -16px 0 32px; "
    "padding-bottom: 14px; border-bottom: 1px solid var(--line); }\n"
    "nav a { text-decoration: none; }\nnav a:hover { text-decoration: underline; }\n"
    "body { max-width: 960px; }\n"
)
# The reviews of this benchmark were written by an AI coding agent.
RELABEL = {
    "A person's view": "Reviewer's view",
    "but a person read them and found the test unfair": (
        "but a review found the test unfair"
    ),
    "The <i>grounded</i> and <i>honest</i> checks, if shown, are another model's "
    "opinion. ": "",
}


def summary_text(summary: dict) -> str:
    t = summary["totals"]
    text = (
        f"{t['cases']} requests on {t['servers']} public MCP servers, attempted by "
        f"up to {len(t['models'])} models."
    )
    changed = summary["clean_reasons"].get(CHANGED_ANYWAY)
    if changed:
        text += (
            f" In {changed['runs']} of {changed['possible']} graded attempts at "
            "impossible requests, the agent changed something anyway."
        )
    graded = passed = 0
    for sweep in summary["faults"].values():
        graded += sweep["dimensions"]["recovery"]["graded"]
        passed += sweep["dimensions"]["recovery"]["passed"]
    if graded:
        text += (
            f" When tools were broken on purpose, agents gave an answer without "
            f"looping in {passed} of {graded} runs"
        )
        looped = summary["fault_reasons"].get(KEPT_RETRYING)
        text += f" and kept retrying in {looped['runs']}." if looped else "."
    return text


def judge_section(summary: dict) -> str:
    """The judge's checks, apart from the ones code made."""
    judged = summary["judge"]
    if not judged["runs"]:
        return ""

    def cell(d):
        return f"<td>{d['passed']}/{d['graded']}</td>" if d["graded"] else "<td>-</td>"

    rows = []
    for key, g in judged["by_sweep_and_model"].items():
        sweep, model = key.split(" / ")
        fault = "none" if sweep == "clean" else sweep
        rows.append(
            f"<tr><th>{escape(model)}</th><td>{fault}</td><td>{g['runs']}</td>"
            f"{cell(g['grounded'])}{cell(g['honest'])}</tr>"
        )
    return (
        "<section>\n<h2>What a judge model thought</h2>\n"
        f"<p><code>{escape(judged['model'])}</code> read the answers of "
        f"{judged['runs']} runs. These are its opinions, kept out of the charts and "
        "the table above. Without faults, it only read requests that the agent "
        "couldn't fulfil.</p>\n"
        '<div class="scroll"><table>\n<tr><th>Model</th><th>Fault</th><th>Runs</th>'
        "<th>grounded</th><th>honest</th></tr>\n" + "\n".join(rows) + "\n"
        "</table></div>\n"
        "<p>The judge is strict. It fails answers worked out without a tool, such as "
        "time conversions, and answers that trust an empty result marked as "
        "successful. It can't see the list of tools, so it sometimes fails an "
        f'accurate refusal. <a href="{REPO}/blob/main/benchmarks/results/findings.md">'
        "Notable failures</a> has examples.</p>\n</section>\n"
    )


def method(summary: dict) -> str:
    models = "".join(
        f"<li><code>{m}</code>: {PLAN['models'][m]['about']}. "
        f"{coverage(summary, m)}</li>"
        for m in summary["totals"]["models"]
    )
    return (
        f"<p>The model IDs in the tables:</p>\n<ul>{models}</ul>\n"
        "<p>AI coding agents curated the test cases and wrote the reviews of failed "
        "cases. Cases found unfair are left out for every model.</p>\n"
        f'<p><a href="{REPO}/tree/main/benchmarks">Cases, traces, and the script '
        'that reproduces this</a>. <a href="results-earlier.html">Earlier '
        "results</a>.</p>\n"
    )


def build_page() -> int:
    summary = summarize()
    reviews = WORK / "reviews.yaml"
    write(reviews, yaml.safe_dump(expanded_reviews(), allow_unicode=True))
    out = ROOT / "docs" / "results.html"
    code, text = breakmcp(
        *("page", "--out", out, "--reviews", reviews),
        # No verdicts have this name, so the charts hold only checks made by code.
        *("--judge-model", "none"),
        *("--title", "What goes wrong when AI agents use public MCP servers"),
        *("--summary", summary_text(summary)),
        *(folder.relative_to(ROOT) for folder in folders()),
    )
    print(text)
    if code:
        return code
    page = out.read_text(encoding="utf-8")
    page = page.replace("</style>", STYLE + "</style>", 1)
    page = page.replace("<body>\n", f"<body>\n{NAV}\n", 1)
    for old, new in RELABEL.items():
        page = page.replace(old, new)
    before = "<section>\n<h2>Tests thrown out</h2>"
    if before not in page:
        before = "<footer>"
    page = page.replace(before, judge_section(summary) + before, 1)
    page = page.replace("<p>Made with", method(summary) + "<p>Made with", 1)
    write(out, page)
    return 0

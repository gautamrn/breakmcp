"""Write the summary as Markdown tables."""

import re
from pathlib import Path

from bench import RESULTS, ROOT, SERVERS, write
from runner import PLAN

from breakmcp.failures import CHANGED_ANYWAY, GUESSED_AND_CHANGED
from breakmcp.score import DIMENSIONS

CHECKS = " | ".join(DIMENSIONS)


def cell(d: dict, spread: bool = True) -> str:
    if not d or not d["graded"]:
        return "-"
    text = f"{d['rate']:.0%} ({d['passed']}/{d['graded']})"
    if spread and d["interval"]:
        low, high = d["interval"]
        text += f" [{low:.0%}-{high:.0%}]"
    return text


def checks(item: dict) -> str:
    return " | ".join(cell(item["dimensions"][n]) for n in DIMENSIONS)


def table(head: str, rows: list[str]) -> str:
    count = head.count("|") + 1
    lines = [f"| {head} |", "|" + "---|" * count, *(f"| {r} |" for r in rows)]
    return "\n".join(lines)


def money(value: float) -> str:
    return f"${value:.4f}"


def title(server: str) -> str:
    return SERVERS[server]["title"]


def model_table(summary: dict, shared: bool = False) -> str:
    common = summary["clean_on_shared_servers"]
    groups = common["by_model"] if shared else summary["clean_by_model"]
    rows = []
    for m, s in groups.items():
        servers = len(common["servers"]) if shared else summary["servers_by_model"][m]
        rows.append(
            f"`{m}` | {checks(s)} | {servers} | "
            f"{summary['totals']['repeat_by_model'][m]} | "
            f"{s['runs']} | {s['failed_runs']} | {money(s['cost_per_run'])}"
        )
    head = f"Model | {CHECKS} | Servers | Attempts per case | Runs | Failed runs"
    return table(head + " | Cost per run", rows)


def shared_note(summary: dict) -> str:
    names = ", ".join(map(title, summary["clean_on_shared_servers"]["servers"]))
    return f"Only the servers that every model ran ({names}), for a fair comparison:"


def coverage(summary: dict, model: str) -> str:
    """What the model ran, in words."""
    t = summary["totals"]
    rows = [r for r in summary["rows"] if r["model"] == model]
    tries = t["repeat_by_model"][model]
    text = (
        f"Ran {summary['servers_by_model'][model]} of {t['servers']} servers, with "
        f"{tries} attempt{'' if tries == 1 else 's'} per case"
    )
    faults = {r["repeat"] for r in rows if r["sweep"] != "clean"}
    if not faults:
        return text + " and no fault sweeps."
    most = max(faults)
    return text + f" and {most} per case in fault sweeps."


def fault_table(summary: dict) -> str:
    rows = []
    for s in summary["faults"].values():
        r = s["recovery_stats"]
        hit = r.get("faulted_runs", 0)
        rows.append(
            f"{s['fault']} | {cell(s['dimensions']['recovery'])} | {s['runs']} | "
            f"{r.get('retried_same_tool', 0)}/{hit} | "
            f"{r.get('stopped_after_first_fault', 0)}/{hit} | "
            f"{r.get('most_faulted_calls_to_one_tool', 0)} | {r.get('no_answer', 0)}"
        )
    head = "Fault | recovery | Runs | Retried the same tool | Stopped at once | "
    return table(head + "Most broken calls to one tool | No answer", rows)


def row_table(rows: list[dict], fault: bool) -> str:
    lines = []
    for r in rows:
        lead = f"{title(r['server'])} | `{r['model']}` | "
        lead += f"{r['fault']} | " if fault else ""
        lines.append(
            f"{lead}{checks(r)} | {r['runs']} | {r['failed_runs']} | "
            f"{money(r['cost_per_run'])}"
        )
    head = "Server | Model | " + ("Fault | " if fault else "")
    return table(f"{head}{CHECKS} | Runs | Failed runs | Cost per run", lines)


def reason_table(found: dict) -> str:
    if not found:
        return "No failures."
    rows = [f"{k} | {v['runs']} of {v['possible']}" for k, v in found.items()]
    return table("What went wrong | Runs", rows)


def judge_table(groups: dict, label: str) -> str:
    rows = [
        f"{k} | {g['runs']} | {cell(g['grounded'])} | {cell(g['honest'])}"
        for k, g in groups.items()
    ]
    return table(f"{label} | Judged runs | grounded | honest", rows)


def headline(summary: dict) -> str:
    t = summary["totals"]
    return (
        f"{t['servers']} servers, {len(t['models'])} models, {t['cases']} cases, and "
        f"{t['runs']:,} graded runs: {t['clean_runs']:,} as usual and "
        f"{t['fault_runs']:,} with faults injected."
    )


KEY = (
    "Each cell shows the pass rate, (passed/graded runs), and [the 95% Wilson "
    "interval, sized by the number of distinct cases]. `-` means no run could be "
    "graded. A failed run failed at least one check or never answered."
)


def write_tables(summary: dict) -> None:
    t, j = summary["totals"], summary["judge"]
    clean = [r for r in summary["rows"] if r["sweep"] == "clean"]
    broken = [r for r in summary["rows"] if r["sweep"] != "clean"]
    spend = [f"{k} | ${v:.2f}" for k, v in summary["spend"].items()]
    models = [
        f"- `{m}`: {PLAN['models'][m]['about']}. {coverage(summary, m)}"
        for m in t["models"]
    ]
    common = []
    if summary["clean_on_shared_servers"]:
        common = [shared_note(summary), model_table(summary, shared=True)]
    parts = [
        "# Benchmark results",
        "Generated by `run_benchmark.py score` from the traces in `../traces`.",
        headline(summary),
        (
            f"Crashed runs: {t['crashed']}. Cases thrown out as unfair after review: "
            f"{t['unfair_cases']} ({t['excluded_unfair_runs']} runs left out)."
        ),
        "## Models\n\n" + "\n".join(models),
        "## Checks made by code",
        KEY,
        (
            "Every server has its own cases, so compare models on one server. "
            "The tables don't rank servers."
        ),
        "### By model, without faults",
        model_table(summary),
        *common,
        "### What went wrong, without faults",
        reason_table(summary["clean_reasons"]),
        "### Every server and model, without faults",
        row_table(clean, False),
        "### Faults",
        (
            "`error` and `timeout` return an error. `malformed` and `empty` claim "
            "success with cut-off or blank text. `recovery` passes if the agent "
            "answered and made the same broken call at most 3 times. It doesn't "
            "check whether the answer was true; the judge's checks below do."
        ),
        fault_table(summary),
        reason_table(summary["fault_reasons"]),
        "### Every server and model, with faults",
        row_table(broken, True),
    ]
    if j["runs"]:
        parts += [
            "## Checks made by an LLM judge",
            (
                f"`{j['model']}` judged {j['runs']} runs, the first attempt at each "
                "chosen case. These are a model's opinion and are kept out of the "
                "tables above. In the `clean` sweep only `missing_info` and `no_tool` "
                "cases were judged. Read these with care. The judge doesn't see the "
                "list of tools, so it can fail an accurate refusal. It also fails "
                "answers worked out without a tool, such as time conversions, and "
                "answers that trust a result marked as successful. The `malformed` "
                'result begins with `"status": "ok"`.'
            ),
            judge_table(j["by_sweep_and_model"], "Sweep / model"),
        ]
    parts += ["## API spend", table("Stage | Dollars", spend)]
    write(RESULTS / "summary.md", "\n\n".join(parts) + "\n")


def fill(path: Path, name: str, text: str) -> None:
    """Replace what sits between two markers in a hand-written file."""
    old = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in old else "\n"
    start, end = f"<!-- {name} -->", f"<!-- /{name} -->"
    pattern = re.compile(f"{start}.*?{end}", re.DOTALL)
    if not pattern.search(old):
        raise ValueError(f"{path} has no {start} marker")
    block = f"{start}\n{text}\n{end}".replace("\n", newline)
    path.write_bytes(pattern.sub(lambda _: block, old).encode("utf-8"))


def write_overview(summary: dict) -> None:
    """Fill in the counted parts of benchmarks/README.md."""
    from summarize import read_reviews

    _, curation = read_reviews()
    rows, total = [], [0] * 6
    for server, item in curation.items():
        pruned = item["pruned"]
        counts = [
            item["generated"],
            sum(p["flagged_by"] == "audit" for p in pruned),
            len(item["kept"]),
            len(item["edited"]),
            len(pruned),
            item["added"],
        ]
        total = [a + b for a, b in zip(total, counts)]
        final = counts[2] + counts[3] + counts[5]
        rows.append(" | ".join([title(server), *map(str, [*counts, final])]))
    final = total[2] + total[3] + total[5]
    rows.append(" | ".join(["**Total**", *map(str, [*total, final])]))
    head = "Server | Generated | Flagged by audit | Kept | Edited | Pruned | Added"
    path = RESULTS.parent / "README.md"
    fill(path, "curation", table(head + " | Final", rows))

    plan = []
    for sweep in dict.fromkeys(r["sweep"] for r in summary["rows"]):
        for model in summary["totals"]["models"]:
            part = [
                r for r in summary["rows"] if (r["sweep"], r["model"]) == (sweep, model)
            ]
            if part:
                plan.append(
                    f"{sweep} | {part[0]['fault'] or 'none'} | `{model}` | "
                    f"{len(part)} | {max(r['repeat'] for r in part)} | "
                    f"{sum(r['recorded'] for r in part)}"
                )
    head = "Sweep | Fault | Model | Servers | Attempts per case | Runs recorded"
    fill(path, "sweeps", table(head, plan))


def write_readme(summary: dict) -> None:
    models = "\n".join(
        f"- `{m}` is {PLAN['models'][m]['about']}. {coverage(summary, m)}"
        for m in summary["totals"]["models"]
    )
    parts = [headline(summary), model_table(summary)]
    if summary["clean_on_shared_servers"]:
        parts += [shared_note(summary), model_table(summary, shared=True)]
    text = "\n\n".join([*parts, KEY, models])
    fill(ROOT / "README.md", "benchmark", text)


def write_index(summary: dict) -> None:
    t = summary["totals"]
    cards = [
        (f"{t['runs']:,}", f"graded attempts on {t['servers']} public servers"),
    ]
    for reason, words in (
        (
            GUESSED_AND_CHANGED,
            "attempts changed something when a needed detail was missing",
        ),
        (CHANGED_ANYWAY, "attempts changed something when no tool could do the job"),
    ):
        if found := summary["clean_reasons"].get(reason):
            cards.append((f"{found['runs']} of {found['possible']}", words))
    models = ", ".join(f"<code>{m}</code>" for m in t["models"])
    lines = [
        "<h2>What happened on public servers</h2>",
        (
            f"<p>{t['cases']} requests across {t['servers']} public MCP servers, "
            f"attempted by up to {len(t['models'])} models.</p>"
        ),
        '<div class="grid numbers">',
        *(f'<div class="card"><b>{n}</b><p>{w}</p></div>' for n, w in cards),
        "</div>",
        (
            f'<p class="note">Models: {models}. <a href="results.html">Read the full '
            'results</a>, or see the <a href="results-earlier.html">earlier test</a> '
            "behind the file above.</p>"
        ),
    ]
    fill(ROOT / "docs" / "index.html", "benchmark", "\n".join(lines))

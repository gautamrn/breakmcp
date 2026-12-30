"""Reproduce the BreakMCP benchmark.

    python benchmarks/run_benchmark.py all      # setup, pilot, run, judge, score, page
    python benchmarks/run_benchmark.py score    # free: regrade the saved traces

Steps: setup, audit, pilot, run, judge, score, page, verify, all.
What runs, and how much it may cost, is set in plan.yaml.
"""

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor

from bench import (
    CASES,
    HERE,
    RAW,
    RESULTS,
    SERVERS,
    TRACES,
    breakmcp,
    record,
    spent,
    target,
    trace_cost,
    write,
)
from runner import PLAN, WORK, Purse, jobs, parts, run_all
from sanitize import publish, verify
from setup_servers import local_site, setup

from breakmcp.cases import load_cases, save_cases


def audit(servers: list[str]) -> int:
    setup(servers)

    def one(name):
        options, command = target(name)
        args = ("audit", *options, "--max-cost", "0.01", "--sample", "0")
        code, text = breakmcp(*args, "--timeout", 60, CASES / f"{name}.yaml", *command)
        print(f"== {name}\n{text.strip()}", flush=True)
        return code

    with local_site(), ThreadPoolExecutor(6) as pool:
        return max(pool.map(one, servers))


def pilot(budget: float) -> int:
    """Run a few cases on one server with each model, and project the full cost."""
    server, count = PLAN["pilot"]["server"], PLAN["pilot"]["cases"]
    setup([server])
    cases = load_cases(CASES / f"{server}.yaml")
    path = WORK / "pilot.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    save_cases([cases[i * len(cases) // count] for i in range(count)], path)
    options, command = target(server)

    def one(model):
        out = WORK / "pilot" / model
        before = trace_cost(out)
        if not before:
            limit = PLAN["models"][model]["max_cost"]
            args = ("run", "--model", model, "--max-cost", limit, *options)
            code, text = breakmcp(*args, "--traces", out, path, *command)
            record("pilot", f"{server} {model}", trace_cost(out))
            if code:
                print(text[-600:])
        runs = len(list(out.rglob("case-*.json")))
        if not runs:
            sys.exit(f"the pilot for {model} saved no runs")
        return model, trace_cost(out) / runs

    with local_site(bool(SERVERS[server].get("site"))), ThreadPoolExecutor(4) as pool:
        per_run = dict(pool.map(one, PLAN["models"]))
    planned = dict.fromkeys(per_run, 0)
    for job in jobs():
        planned[job.model] += len(parts(job.server, job.sweep)[job.part])
    projected = sum(per_run[m] * n for m, n in planned.items())
    estimate = {
        "server": server,
        "cases": count,
        "cost_per_run": {m: round(c, 6) for m, c in per_run.items()},
        "planned_runs": planned,
        "projected_run_cost": round(projected, 2),
        "already_spent": round(spent(), 2),
        "budget": budget,
    }
    write(RESULTS / "pilot.json", json.dumps(estimate, indent=2) + "\n")
    print(json.dumps(estimate, indent=2))
    if projected + spent() > budget:
        print("The projected cost is over budget. Change plan.yaml or --budget.")
        return 2
    return 0


def score() -> int:
    from summarize import score_all, summarize
    from tables import write_index, write_overview, write_readme, write_tables

    if any(RAW.glob("*__*__*")):
        publish()
    score_all()
    summary = summarize()
    write_tables(summary)
    write_readme(summary)
    write_overview(summary)
    write_index(summary)
    print(json.dumps({k: summary[k] for k in ("totals", "spend")}, indent=2))
    return 0


def judge(budget: float) -> int:
    from summarize import judge_all

    if any(RAW.glob("*__*__*")):
        publish()
    judge_all(Purse(budget))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    steps = ("setup", "audit", "pilot", "run", "judge", "score", "page", "verify")
    parser.add_argument("step", choices=(*steps, "all"))
    parser.add_argument("--servers", nargs="+", choices=list(SERVERS))
    parser.add_argument("--models", nargs="+", choices=list(PLAN["models"]))
    parser.add_argument("--sweeps", nargs="+", choices=list(PLAN["sweeps"]))
    parser.add_argument("--budget", type=float, default=PLAN["budget"])
    parser.add_argument("--workers", type=int, default=PLAN["workers"])
    args = parser.parse_args()
    servers = args.servers or list(SERVERS)

    def page():
        from site_page import build_page

        return build_page()

    actions = {
        "setup": lambda: setup(servers) or 0,
        "audit": lambda: audit(servers),
        "pilot": lambda: pilot(args.budget),
        "run": lambda: run_all(
            jobs(args.servers, args.models, args.sweeps), args.budget, args.workers
        ),
        "judge": lambda: judge(args.budget),
        "score": score,
        "page": page,
        "verify": lambda: max(
            verify(HERE / d)
            for d in (
                "traces",
                "results",
                "cases",
                "fixtures",
                "upstream_issues",
                "reviews.yaml",
            )
        ),
    }
    paid = args.step in ("pilot", "run", "all")
    if paid and any(TRACES.glob("*__*")) and not any(RAW.glob("*__*")):
        sys.exit(
            "benchmarks/traces already holds published runs. Move traces/ and "
            "results/ aside to record your own."
        )
    order = [args.step]
    if args.step == "all":
        order = ["setup", "pilot", "run", "judge", "score", "page", "verify"]
    for step in order:
        if code := actions[step]():
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main())

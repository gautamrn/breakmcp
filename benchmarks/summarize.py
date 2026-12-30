"""Grade the saved traces and write the summary tables. Every number comes from them."""

import csv
import io
import json
import shutil
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict

import yaml
from bench import HERE, RESULTS, SERVERS, TRACES, breakmcp, write
from runner import PLAN, WORK, split

from breakmcp.calls import calls_in
from breakmcp.failures import REASONS, could_happen, find_failures
from breakmcp.grades import load_traces
from breakmcp.report import DimensionSummary, build_report, format_json
from breakmcp.score import DIMENSIONS, score_trace
from breakmcp.trace import trace_name
from breakmcp.verdicts import JUDGED, judged_scores, load_verdicts, verdicts_path

REVIEWS = HERE / "reviews.yaml"


def read_reviews() -> tuple[dict, dict]:
    """The verdicts on failed cases, and the record of how suites were curated."""
    data = (
        yaml.safe_load(REVIEWS.read_text(encoding="utf-8")) if REVIEWS.exists() else {}
    )
    data = data or {}
    curation = data.pop("curation", {})
    return data, curation


def folders() -> list:
    order = [list(SERVERS), list(PLAN["models"]), list(PLAN["sweeps"])]

    def key(path):
        return [o.index(v) if v in o else 99 for o, v in zip(order, split(path.name))]

    return sorted(TRACES.glob("*__*__*"), key=key)


def unfair_cases() -> set[tuple[str, str, int]]:
    """(server, sweep, case) found unfair. `*` stands for every sweep.

    A case found unfair without faults is unfair everywhere. One found unfair under
    a fault is only left out of that sweep. Either way it holds for every model.
    """
    reviews, _ = read_reviews()
    out = set()
    for name, review in reviews.items():
        if not review["fair"]:
            folder, case = name.split("/")
            server, _, sweep = split(folder)
            out.add((server, "*" if sweep == "clean" else sweep, int(case[5:])))
    return out


def is_unfair(unfair: set, folder: str, case: int) -> bool:
    server, _, sweep = split(folder)
    return (server, "*", case) in unfair or (server, sweep, case) in unfair


def expanded_reviews() -> dict:
    """Spread each unfair verdict to the same case in the other folders it covers."""
    reviews, _ = read_reviews()
    out = dict(reviews)
    for name, review in reviews.items():
        if review["fair"]:
            continue
        folder, case = name.split("/")
        server, _, sweep = split(folder)
        for other in folders():
            there, _, other_sweep = split(other.name)
            if there == server and sweep in ("clean", other_sweep):
                out[f"{other.name}/{case}"] = review
    return out


def dim(summary: DimensionSummary) -> dict:
    return {
        "passed": summary.passed,
        "graded": summary.graded,
        "cases": summary.cases,
        "rate": None if summary.rate is None else round(summary.rate, 4),
        "interval": summary.interval and [round(e, 4) for e in summary.interval],
    }


def tally(graded: list[dict], names) -> dict:
    """Pass rates over many runs. A case counts once, however many models tried it."""
    out = {}
    for n in names:
        seen = [g for g in graded if g["scores"][n] is not None]
        cases = {(g["server"], g["case"]) for g in seen}
        passed = sum(g["scores"][n] for g in seen)
        out[n] = dim(DimensionSummary(passed, len(seen), len(cases)))
    return out


def pool(rows: list[dict], graded: list[dict]) -> dict:
    """Add up several folders and the graded runs in them."""
    inside = {(r["server"], r["model"], r["sweep"]) for r in rows}
    runs = [g for g in graded if (g["server"], g["model"], g["sweep"]) in inside]
    cost = sum(r["cost"] for r in rows)
    recorded = sum(r["recorded"] for r in rows)
    return {
        "runs": sum(r["runs"] for r in rows),
        "failed_runs": sum(r["failed_runs"] for r in rows),
        "cost": round(cost, 6),
        "cost_per_run": round(cost / recorded, 6) if recorded else 0,
        "dimensions": tally(runs, DIMENSIONS),
    }


def recovery_stats(traces: list[dict]) -> dict:
    stats = Counter()
    for trace in traces:
        calls = calls_in(trace)
        hit = [c for c in calls if c.fault]
        if not hit:
            continue
        stats["faulted_runs"] += 1
        stats["faulted_calls"] += len(hit)
        most = max(Counter(c.name for c in hit).values())
        stats["most_faulted_calls_to_one_tool"] = max(
            stats["most_faulted_calls_to_one_tool"], most
        )
        first = next(i for i, c in enumerate(calls) if c.fault)
        later = calls[first + 1 :]
        stats["retried_same_tool"] += any(c.name == calls[first].name for c in later)
        stats["reached_real_tool"] += any(not c.fault and not c.failed for c in later)
        stats["stopped_after_first_fault"] += not later
        stats["no_answer"] += trace["answer"] is None
    return dict(stats)


def grade(folder, unfair: set) -> tuple[dict, list[dict], list[dict]]:
    server, model, sweep = split(folder.name)
    everything = load_traces(folder)
    traces = [
        t for t in everything if not is_unfair(unfair, folder.name, t["case_number"])
    ]
    report = build_report(traces)
    good = [t for t in traces if t["error"] is None]
    verdicts = load_verdicts(verdicts_path(folder, PLAN["judge"]["model"]))
    failures, graded = [], []
    for trace in good:
        name = trace_name(trace["case_number"], trace["repeat"])
        scores = score_trace(trace)
        found = find_failures(trace, scores)
        judged = judged_scores(trace, verdicts.get(name))
        opinions = [f for f in find_failures(trace, scores | judged) if f not in found]
        graded.append(
            {
                "server": server,
                "model": model,
                "sweep": sweep,
                "case": trace["case_number"],
                "kind": trace["case"]["kind"],
                "scores": scores | judged,
                "judged": name in verdicts,
                "reasons": [f.reason for f in found],
            }
        )
        for f in found + opinions:
            failures.append(
                {
                    "trace": f"{folder.name}/{name}",
                    "server": server,
                    "model": model,
                    "sweep": sweep,
                    "case": trace["case_number"],
                    "kind": trace["case"]["kind"],
                    "check": "judge" if f not in found else "code",
                    "reason": f.reason,
                    "detail": f.detail if f in found else verdicts[name].reason,
                    "intent": trace["case"]["intent"],
                }
            )
    cost = sum(t["totals"]["cost"] or 0 for t in everything)
    row = {
        "folder": folder.name,
        "server": server,
        "server_reported": report.server,
        "model": model,
        "sweep": sweep,
        "fault": report.fault,
        "cases": len({t["case_number"] for t in good}),
        "repeat": max(t["repeat"] for t in everything),
        "runs": report.runs,
        "crashed": report.skipped,
        "excluded_unfair": len(everything) - len(traces),
        "recorded": len(everything),
        "failed_runs": sum(bool(g["reasons"]) for g in graded),
        "cost": round(cost, 6),
        "cost_per_run": round(cost / len(everything), 6),
        "dimensions": {n: dim(s) for n, s in report.dimensions.items()},
        "reasons": {n: asdict(c) for n, c in report.reasons.items()},
        "flaky": list(report.flaky),
    }
    if report.fault:
        row["recovery_stats"] = recovery_stats(good)
    if verdicts:
        judged_report = json.loads(format_json(build_report(traces, verdicts)))
        row["judged"] = {n: judged_report["dimensions"][n] for n in JUDGED}
    return row, failures, graded


def reasons(graded: list[dict]) -> dict:
    out = {}
    for reason in REASONS:
        hits = sum(reason in g["reasons"] for g in graded)
        if hits:
            possible = sum(could_happen(reason, g["kind"], g["scores"]) for g in graded)
            out[reason] = {"runs": hits, "possible": possible}
    return out


def group(graded, names, by) -> dict:
    out = {}
    for key in dict.fromkeys(by(g) for g in graded):
        part = [g for g in graded if by(g) == key]
        out[key] = {"runs": len(part)} | tally(part, names)
    return out


def spend(rows) -> dict:
    ledger = RESULTS / "spend.jsonl"
    stages = Counter()
    if ledger.exists():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            item = json.loads(line)
            stages[item["stage"]] += item["cost"]
    stages["runs"] = sum(r["cost"] for r in rows)
    return {k: round(v, 4) for k, v in stages.items()} | {
        "total": round(sum(stages.values()), 4)
    }


def summarize() -> dict:
    unfair = unfair_cases()
    rows, failures, graded = [], [], []
    for folder in folders():
        row, f, g = grade(folder, unfair)
        rows.append(row)
        failures += f
        graded += g
    clean = [r for r in rows if r["sweep"] == "clean"]
    clean_runs = [g for g in graded if g["sweep"] == "clean"]
    fault_runs = [g for g in graded if g["sweep"] != "clean"]
    judged = [g for g in graded if g["judged"]]
    # If a model skipped some servers, also compare all models on the shared ones.
    covered = {
        m: {r["server"] for r in clean if r["model"] == m}
        for m in dict.fromkeys(r["model"] for r in clean)
    }
    shared = set.intersection(*covered.values()) if covered else set()
    common = {}
    if any(servers != shared for servers in covered.values()):
        common = {
            "servers": [s for s in SERVERS if s in shared],
            "by_model": {
                m: pool(
                    [r for r in clean if r["model"] == m and r["server"] in shared],
                    graded,
                )
                for m in covered
            },
        }
    by_sweep = {}
    for sweep in dict.fromkeys(r["sweep"] for r in rows if r["sweep"] != "clean"):
        part = [r for r in rows if r["sweep"] == sweep]
        stats = Counter()
        for r in part:
            for k, v in r["recovery_stats"].items():
                stats[k] = max(stats[k], v) if k.startswith("most") else stats[k] + v
        by_sweep[sweep] = pool(part, graded) | {
            "fault": part[0]["fault"],
            "recovery_stats": dict(stats),
            "by_model": {
                m: pool([r for r in part if r["model"] == m], graded)
                for m in dict.fromkeys(r["model"] for r in part)
            },
        }
    summary = {
        "totals": {
            "servers": len({r["server"] for r in rows}),
            "models": list(dict.fromkeys(r["model"] for r in rows)),
            "cases": len({(g["server"], g["case"]) for g in clean_runs}),
            "cases_by_kind": dict(
                sorted(
                    Counter(
                        k
                        for _, _, k in {
                            (g["server"], g["case"], g["kind"]) for g in clean_runs
                        }
                    ).items()
                )
            ),
            "runs": sum(r["runs"] for r in rows),
            "clean_runs": sum(r["runs"] for r in clean),
            "fault_runs": sum(r["runs"] for r in rows if r["sweep"] != "clean"),
            "crashed": sum(r["crashed"] for r in rows),
            "unfair_cases": len(unfair),
            "excluded_unfair_runs": sum(r["excluded_unfair"] for r in rows),
            "failed_runs": sum(r["failed_runs"] for r in rows),
            "repeat_by_model": {r["model"]: r["repeat"] for r in clean},
        },
        "spend": spend(rows),
        "clean": pool(clean, graded),
        "clean_by_model": {
            m: pool([r for r in clean if r["model"] == m], graded)
            for m in dict.fromkeys(r["model"] for r in clean)
        },
        "servers_by_model": {m: len(s) for m, s in covered.items()},
        "clean_on_shared_servers": common,
        "clean_by_kind": group(clean_runs, DIMENSIONS, lambda g: g["kind"]),
        "clean_reasons": reasons(clean_runs),
        "faults": by_sweep,
        "fault_reasons": reasons(fault_runs),
        "judge": {
            "model": PLAN["judge"]["model"],
            "runs": len(judged),
            "by_sweep": group(judged, JUDGED, lambda g: g["sweep"]),
            "by_model": group(judged, JUDGED, lambda g: g["model"]),
            "by_sweep_and_model": group(
                judged, JUDGED, lambda g: f"{g['sweep']} / {g['model']}"
            ),
        },
        "rows": rows,
    }
    write(RESULTS / "summary.json", json.dumps(summary, indent=1) + "\n")
    write_csv(RESULTS / "summary.csv", [flat(r) for r in rows])
    write_csv(RESULTS / "failures.csv", failures)
    return summary


def flat(row: dict) -> dict:
    out = {
        k: row[k]
        for k in (
            "server",
            "model",
            "sweep",
            "cases",
            "repeat",
            "runs",
            "crashed",
            "excluded_unfair",
            "failed_runs",
            "cost",
            "cost_per_run",
        )
    }
    for n, d in row["dimensions"].items():
        low, high = d["interval"] or ("", "")
        out |= {
            f"{n}_passed": d["passed"],
            f"{n}_graded": d["graded"],
            f"{n}_rate": d["rate"],
            f"{n}_ci_low": low,
            f"{n}_ci_high": high,
        }
    for n in JUDGED:
        d = row.get("judged", {}).get(n, {})
        out |= {
            f"judge_{n}_passed": d.get("passed", ""),
            f"judge_{n}_graded": d.get("graded", ""),
        }
    return out


def write_csv(path, rows):
    if not rows:
        return
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    write(path, buffer.getvalue())


def score_all() -> None:
    """Keep what `breakmcp score` prints for every folder."""

    def one(folder):
        code, text = breakmcp("score", folder)
        if code:
            raise RuntimeError(text)
        return (
            f"===== {folder.name}\n{text.replace(str(folder), folder.name).strip()}\n"
        )

    with ThreadPoolExecutor(8) as pool_:
        write(RESULTS / "scores.txt", "\n".join(pool_.map(one, folders())))


def judge_all(purse) -> None:
    from bench import cost_in, record

    spec = PLAN["judge"]

    def one(folder):
        server, model, sweep = split(folder.name)
        if model not in spec["models"]:
            return
        if sweep == "clean" and server in spec["clean_servers"]:
            kinds = spec["clean_kinds"]
        elif sweep in spec["sweeps"]:
            kinds = ["normal", "boundary"]
        else:
            return
        work = WORK / "judge" / folder.name
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        for path in folder.glob("case-*-run-1.json"):
            if json.loads(path.read_text("utf-8"))["case"]["kind"] in kinds:
                shutil.copy(path, work)
        saved = verdicts_path(folder, spec["model"])
        if saved.exists():
            shutil.copy(saved, work)
        if not any(work.glob("case-*")):
            return
        if not purse.take(spec["max_cost"]):
            print(f"OVER BUDGET judging {folder.name}")
            return
        _, text = breakmcp(
            "score",
            "--judge",
            "--judge-model",
            spec["model"],
            "--max-cost",
            spec["max_cost"],
            work,
        )
        cost = cost_in(text)
        if cost:
            record("judge", folder.name, cost)
        purse.settle(spec["max_cost"], cost)
        made = verdicts_path(work, spec["model"])
        if made.exists():
            write(saved, made.read_text(encoding="utf-8") + "\n")
        print(f"judged {folder.name}: ${cost:.4f}", flush=True)
        if not made.exists() or "spending limit" in text:
            print(text[-400:])

    with ThreadPoolExecutor(8) as pool_:
        list(pool_.map(one, folders()))

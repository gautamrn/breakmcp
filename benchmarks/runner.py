"""Run the planned sweeps in parallel, within one shared budget."""

import json
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import yaml
from bench import (
    CASES,
    HERE,
    LOGS,
    RAW,
    SERVERS,
    breakmcp,
    record,
    spent,
    target,
    trace_cost,
)
from setup_servers import local_site, setup

from breakmcp.cases import load_cases, save_cases

PLAN = yaml.safe_load((HERE / "plan.yaml").read_text(encoding="utf-8"))
WORK = RAW.parent / "work"


@dataclass(frozen=True)
class Job:
    """One `breakmcp run`: one attempt at every case of a sweep."""

    server: str
    model: str
    sweep: str
    repeat: int
    part: int = 0

    @property
    def folder(self) -> str:
        return f"{self.server}__{self.model}__{self.sweep}"

    @property
    def raw(self) -> Path:
        return RAW / self.folder / f"repeat-{self.repeat}-part-{self.part}"


def split(folder: str) -> tuple[str, str, str]:
    server, model, sweep = folder.split("__")
    return server, model, sweep


def chosen_cases(server: str, sweep: str) -> list[int]:
    """Numbers of the suite's cases that a sweep runs, counting from 1."""
    cases = load_cases(CASES / f"{server}.yaml")
    wanted = PLAN["sweeps"][sweep].get("cases")
    if not wanted:
        return list(range(1, len(cases) + 1))
    normal = [n for n, case in enumerate(cases, 1) if case.kind == "normal"]
    step = len(normal) / min(wanted, len(normal))
    return [normal[int(i * step)] for i in range(min(wanted, len(normal)))]


def parts(server: str, sweep: str) -> list[list[int]]:
    """Split a sweep's cases, so that several processes can share the work."""
    numbers = chosen_cases(server, sweep)
    count = PLAN["sweeps"][sweep].get("parts", 1)
    return [numbers[i::count] for i in range(count) if numbers[i::count]]


def case_file(server: str, sweep: str, part: int) -> Path:
    cases = load_cases(CASES / f"{server}.yaml")
    path = WORK / f"{server}-{sweep}-{part}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    save_cases([cases[n - 1] for n in parts(server, sweep)[part]], path)
    return path


def jobs(servers=None, models=None, sweeps=None) -> list[Job]:
    found = []
    for sweep, spec in PLAN["sweeps"].items():
        for model in PLAN["models"]:
            limits = PLAN["models"][model]
            repeats = min(spec.get("repeat", 1), limits.get("max_repeat", 99))
            for repeat in range(1, repeats + 1):
                for server in spec.get("servers", SERVERS):
                    if server not in limits.get("servers", SERVERS):
                        continue
                    if "fault" in spec and server not in limits.get(
                        "fault_servers", SERVERS
                    ):
                        continue
                    picked = ((servers, server), (models, model), (sweeps, sweep))
                    if all(not only or value in only for only, value in picked):
                        for part in range(len(parts(server, sweep))):
                            found.append(Job(server, model, sweep, repeat, part))
    return found


class Purse:
    """Holds back each running job's limit, so that together they stay in budget."""

    def __init__(self, limit: float):
        self.left = limit - spent()
        self.held = 0.0
        self.changed = threading.Condition()

    def take(self, amount: float) -> bool:
        with self.changed:
            while self.left - self.held < amount and self.held > 0:
                self.changed.wait()
            if self.left - self.held < amount:
                return False
            self.held += amount
            return True

    def settle(self, amount: float, used: float) -> None:
        with self.changed:
            self.held = max(0.0, self.held - amount)
            self.left -= used
            self.changed.notify_all()


def trace_dir(parent: Path) -> Path | None:
    found = sorted(p.parent for p in parent.glob("*/case-*-run-*.json"))
    return found[0] if found else None


def finished(parent: Path) -> int:
    folder = trace_dir(parent)
    if not folder:
        return 0
    traces = (json.loads(p.read_text("utf-8")) for p in folder.glob("case-*.json"))
    return sum(trace["error"] is None for trace in traces)


def discard_crashed(folder: Path, label: str) -> None:
    """Drop crashed runs before retrying them, keeping what they cost."""
    for path in folder.glob("case-*-run-*.json"):
        trace = json.loads(path.read_text(encoding="utf-8"))
        if trace["error"] is not None:
            record("retried", label, trace["totals"]["cost"] or 0)
            path.unlink()


def attempt(job: Job, cases: Path, purse: Purse) -> str:
    spec = PLAN["sweeps"][job.sweep]
    total = len(load_cases(cases))
    label = f"{job.folder} #{job.repeat}.{job.part}"
    if finished(job.raw) >= total:
        return f"done already  {label}"
    limit = PLAN["models"][job.model]["max_cost"]
    limit = round(limit * SERVERS[job.server].get("cost_factor", 1), 2)
    options, command = target(job.server)
    if "fault" in spec:
        options = [*options, "--fault", spec["fault"]]
        if "times" in spec:
            options += ["--fault-times", spec["times"]]
    start, before, output = time.time(), trace_cost(job.raw), ""
    for tries in range(4):
        if not purse.take(limit):
            return f"OVER BUDGET   {label}"
        earlier = trace_dir(job.raw)
        if earlier:
            discard_crashed(earlier, job.folder)
            earlier = trace_dir(job.raw)
        if not earlier:
            shutil.rmtree(job.raw, ignore_errors=True)
        where = ["--resume", earlier] if earlier else ["--traces", job.raw]
        paid = trace_cost(job.raw)
        try:
            _, output = breakmcp(
                *("run", "--model", job.model, "--max-cost", limit, "--timeout", 60),
                *(*options, *where, cases, *command),
                log=LOGS / f"{job.folder}.log",
            )
        finally:
            purse.settle(limit, trace_cost(job.raw) - paid)
        hopeless = ("spending limit", "PerDay")
        if finished(job.raw) >= total or any(word in output for word in hopeless):
            break
        time.sleep(20 * (tries + 1))
    done = finished(job.raw)
    status = "ok           " if done >= total else "INCOMPLETE   "
    cost = trace_cost(job.raw) - before
    line = f"{status} {label}: {done}/{total} runs, ${cost:.4f}, "
    line += f"{time.time() - start:.0f}s"
    return line if done >= total else f"{line}\n{output[-500:]}"


def run_all(planned: list[Job], budget: float, workers: int) -> int:
    servers = list(dict.fromkeys(job.server for job in planned))
    setup(servers)
    keys = {(j.server, j.sweep, j.part) for j in planned}
    files = {key: case_file(*key) for key in keys}
    purse = Purse(budget)
    print(f"{len(planned)} batches, {workers} at a time, ${purse.left:.2f} left")
    # Public servers and heavy local ones get fewer connections at once.
    gates = {
        name: threading.Semaphore(
            SERVERS[name].get("at_once", 4 if "url" in SERVERS[name] else workers)
        )
        for name in servers
    }

    def one(job: Job) -> str:
        with gates[job.server]:
            line = attempt(job, files[job.server, job.sweep, job.part], purse)
        print(line, flush=True)
        return line

    # Each model gets its own share of the workers, so a slow one can't take them all.
    models = list(dict.fromkeys(job.model for job in planned))
    fixed = {m: PLAN["models"][m].get("workers") for m in models}
    free = workers - sum(n for n in fixed.values() if n)
    share = max(1, free // max(1, sum(not n for n in fixed.values())))

    def lane(model):
        with ThreadPoolExecutor(fixed[model] or share) as pool:
            return list(pool.map(one, [j for j in planned if j.model == model]))

    needs_site = any(SERVERS[name].get("site") for name in servers)
    with local_site(needs_site), ThreadPoolExecutor(max(1, len(models))) as lanes:
        lines = [line for done in lanes.map(lane, models) for line in done]
    bad = [line for line in lines if line.startswith(("OVER", "INCOMPLETE"))]
    print(f"Spent so far: ${spent():.4f}. Unfinished batches: {len(bad)}")
    return 1 if bad else 0

"""Copy raw traces to traces/ without local paths, and check that nothing leaked."""

import copy
import json
import os
import re
import sys
from pathlib import Path

from bench import RAW, TRACES, write
from runner import parts, split

from breakmcp.calls import keep_cut_off_answer
from breakmcp.env_file import read_env_file
from breakmcp.failures import find_failures
from breakmcp.public import without_local_paths
from breakmcp.score import score_trace
from breakmcp.trace import trace_name

SECRET_SHAPES = re.compile(
    r"sk-(?:proj-|ant-)?[A-Za-z0-9_-]{32,}|AIza[0-9A-Za-z_-]{35}|gh[pous]_[A-Za-z0-9]{36}"
    r"|github_pat_\w{40,}|AKIA[0-9A-Z]{16}|xox[baprs]-[0-9A-Za-z-]{20,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
TEXT = (".json", ".jsonl", ".yaml", ".md", ".csv", ".txt", ".html", ".sql")
LOCAL_SHAPES = re.compile(r"breakmcp-[a-z0-9_]{8}|AppData|toolGrade", re.IGNORECASE)


def known_secrets() -> list[str]:
    values = dict(read_env_file()) | dict(os.environ)
    saved = Path.home() / ".breakmcp" / "keys.env"
    if saved.exists():
        for line in saved.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            values[f"saved_{name}"] = value.strip().strip("'\"")
    names = re.compile(r"KEY|TOKEN|SECRET|PASSWORD", re.IGNORECASE)
    return [v for k, v in values.items() if names.search(k) and len(v) >= 12]


def leaks(text: str, secrets: list[str]) -> list[str]:
    """Name what shouldn't be in shared text, without repeating any secret."""
    found = ["a configured secret"] if any(s in text for s in secrets) else []
    if SECRET_SHAPES.search(text):
        found.append("something shaped like a key")
    if match := LOCAL_SHAPES.search(text):
        found.append(f"a local path ({match[0]})")
    user = re.escape(Path.home().name)
    if re.search(rf"(Users|home)[\\/]+{user}\b", text, re.IGNORECASE):
        found.append("the home folder")
    return found


def grades(trace: dict) -> tuple:
    trace = copy.deepcopy(trace)
    keep_cut_off_answer(trace)
    scores = score_trace(trace)
    return scores, [f.reason for f in find_failures(trace, scores)]


def publish(overwrite: bool = False) -> int:
    """Merge each sweep's repeats into one folder, keeping the suite's case numbers."""
    secrets = known_secrets()
    folders = sorted(p for p in RAW.glob("*__*__*") if p.is_dir())
    if not folders:
        sys.exit("no raw traces in .cache/raw; run the benchmark first")
    count = 0
    for folder in folders:
        out = TRACES / folder.name
        server, _, sweep = split(folder.name)
        split_cases = parts(server, sweep)
        for path in sorted(folder.glob("repeat-*/*/case-*-run-*.json")):
            trace = json.loads(path.read_text(encoding="utf-8"))
            _, repeat, _, part = path.parts[-3].split("-")
            trace["case_number"] = split_cases[int(part)][trace["case_number"] - 1]
            trace["repeat"] = int(repeat)
            target = out / f"{trace_name(trace['case_number'], trace['repeat'])}.json"
            if target.exists():
                old = json.loads(target.read_text(encoding="utf-8"))
                if (old["saved_at"], old["totals"]) == (
                    trace["saved_at"],
                    trace["totals"],
                ):
                    count += 1
                    continue
                if old["error"] is None and not overwrite:
                    sys.exit(f"{target} holds another run; move the old traces aside")
            clean = without_local_paths(trace)
            if grades(clean) != grades(trace):
                sys.exit(f"removing local paths changed the grade of {path}")
            text = json.dumps(clean, ensure_ascii=False, separators=(",", ":"))
            if found := leaks(text, secrets):
                sys.exit(f"{path} still has {', '.join(found)}")
            write(target, text + "\n")
            count += 1
    print(f"{count} sanitized traces in {len(folders)} folders")
    return 0


def verify(root: Path = TRACES) -> int:
    secrets, bad, count = known_secrets(), 0, 0
    paths = [root] if root.is_file() else root.rglob("*")
    for path in paths:
        if path.is_file() and path.suffix in TEXT:
            count += 1
            if found := leaks(path.read_text(encoding="utf-8"), secrets):
                bad += 1
                print(f"{path}: {', '.join(found)}")
    print(f"Checked {count} files for secrets and local paths: {bad} with problems")
    return 1 if bad else 0

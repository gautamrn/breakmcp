"""Install the pinned local servers and build their fixtures, all under .cache/."""

import json
import os
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import yaml
from launch import CACHE, HERE, manifest, venv_bin

FIXTURES = HERE / "fixtures"
BUILT = CACHE / "fixtures"

MAKE_WORKBOOKS = """
import json, sys
from openpyxl import Workbook
for name, sheets in json.loads(sys.argv[1]).items():
    book = Workbook()
    book.remove(book.active)
    for title, rows in sheets.items():
        sheet = book.create_sheet(title)
        for row in rows:
            sheet.append(row)
    book.save(f"{sys.argv[2]}/{name}")
"""


def run(command, **options):
    done = subprocess.run(
        [str(part) for part in command],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
        **options,
    )
    if done.returncode:
        raise RuntimeError(f"{command[0]} failed:\n{done.stdout}{done.stderr}")
    return done.stdout


def find(program: str) -> str:
    beside = venv_bin(Path(sys.prefix), program)
    found = shutil.which(program) or (str(beside) if beside.exists() else None)
    if not found:
        sys.exit(f"{program} is needed to run the benchmark")
    return found


def install(name: str, spec: dict) -> None:
    home = CACHE / "pkgs" / name
    stamp = home / ".installed"
    version = str(spec["version"])
    if stamp.exists() and stamp.read_text() == version:
        return
    if "npm" in spec:
        home.mkdir(parents=True, exist_ok=True)
        package = f"{spec['npm']}@{version}"
        run(
            [
                find("npm"),
                "install",
                "--prefix",
                home,
                "--no-audit",
                "--no-fund",
                package,
            ]
        )
    else:
        uv = find("uv")
        run([uv, "venv", "--clear", "--python", "3.12", home])
        python = venv_bin(home, "python")
        wanted = [f"{spec['pypi']}=={version}", *spec.get("with", [])]
        run([uv, "pip", "install", "--python", python, *wanted])
    stamp.write_text(version)


def build_sqlite(out: Path) -> None:
    db = sqlite3.connect(out / "shop.db")
    db.executescript((FIXTURES / "sqlite" / "seed.sql").read_text(encoding="utf-8"))
    db.commit()
    db.close()


def build_excel(out: Path) -> None:
    books = yaml.safe_load((FIXTURES / "excel" / "workbooks.yaml").read_text())
    python = venv_bin(CACHE / "pkgs" / "excel", "python")
    run([python, "-c", MAKE_WORKBOOKS, json.dumps(books), out])


def build_git(out: Path) -> None:
    plan = yaml.safe_load((FIXTURES / "git" / "history.yaml").read_text())
    who = plan["author"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    for role in ("AUTHOR", "COMMITTER"):
        env[f"GIT_{role}_NAME"] = who["name"]
        env[f"GIT_{role}_EMAIL"] = who["email"]

    def git(*args, date="2026-01-01T00:00:00+00:00"):
        dated = env | {"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        run(["git", *args], cwd=out, env=dated)

    def write(files):
        for path, text in files.items():
            (out / path).write_bytes(text.encode())

    def commit(step):
        write(step["files"])
        git("add", "-A")
        git("commit", "-q", "-m", step["message"], date=step["date"])
        if "tag" in step:
            git("tag", step["tag"])

    git("init", "-q", "-b", "main", "--template=")
    git("config", "user.name", who["name"])
    git("config", "user.email", who["email"])
    git("config", "core.autocrlf", "false")
    git("remote", "add", plan["remote"]["name"], plan["remote"]["url"])
    for step in plan["commits"]:
        commit(step)
    for branch, steps in plan["branches"].items():
        git("checkout", "-q", "-b", branch, "main")
        for step in steps:
            commit(step)
    git("checkout", "-q", "main")
    write(plan["staged"])
    git("add", "-A")
    write(plan["unstaged"])


BUILDERS = {"sqlite": build_sqlite, "excel": build_excel, "git": build_git}


def _force(function, path, _):
    os.chmod(path, stat.S_IWRITE)
    function(path)


def fixture_for(name: str) -> Path:
    """The folder that BreakMCP copies for each run of this server."""
    spec = manifest()["servers"][name]
    kind = spec.get("fixture")
    if kind and kind not in BUILDERS:
        return FIXTURES / kind
    return BUILT / name


def build(name: str) -> None:
    out = fixture_for(name)
    if out.parent != BUILT:
        return
    if out.exists():
        shutil.rmtree(out, onerror=_force)
    out.mkdir(parents=True)
    if name in BUILDERS:
        BUILDERS[name](out)
    else:
        (out / ".keep").write_text("")


def setup(names) -> None:
    servers = manifest()["servers"]
    local = [name for name in names if "url" not in servers[name]]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda name: install(name, servers[name]), local))
    for name in local:
        if not fixture_for(name).exists():
            build(name)


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@contextmanager
def local_site(needed: bool = True):
    """Serve fixtures/site on this machine only, while the block runs."""
    if not needed:
        yield
        return
    address = ("127.0.0.1", manifest()["site_port"])
    with socket.socket() as probe:
        probe.settimeout(0.5)
        taken = probe.connect_ex(address) == 0
    if taken:
        # Another benchmark process is already serving it.
        yield
        return
    handler = partial(_Quiet, directory=str(FIXTURES / "site"))
    server = ThreadingHTTPServer(address, handler)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield
    finally:
        server.shutdown()
        server.server_close()

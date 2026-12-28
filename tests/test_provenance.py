import json

import pytest
from mcp import StdioServerParameters

from breakmcp.batch import plan_jobs
from breakmcp.cases import Case
from breakmcp.models import Reply
from breakmcp.provenance import describe_settings, unfinished_jobs
from breakmcp.servers import RemoteServer
from breakmcp.trace import Round, Run, TraceError, save_trace

CASES = [Case("Greet Priya.", "greet", {"name": "Priya"}), Case("Hi.", "greet", {})]
SERVER = StdioServerParameters(
    command="/home/me/python", args=["s.py", "--key=hunter2"]
)


def settings(model="m", cases=CASES, server=SERVER, folder=None):
    return describe_settings(model, cases, server, folder, 30.0, None)


def save(folder, number, saved, error=None):
    run = Run(rounds=[Round(Reply("Hi"), 0.1)], answer="Hi", error=error)
    save_trace(run, CASES[number - 1], number, 1, "m", folder, saved)


def test_settings_never_hold_secrets_or_local_paths():
    url = "https://me:hunter2@example.com/mcp?key=hunter2"
    remote = RemoteServer(url, {"X-Key": "hunter2"})
    local = SERVER.model_copy(update={"env": {"KEY": "hunter2"}})

    for server, name in [(local, "python"), (remote, "example.com")]:
        described = settings(server=server)
        assert described["server"] == name
        assert "hunter2" not in json.dumps(described)
        assert "/home/me" not in json.dumps(described)


def test_only_missing_and_failed_runs_are_left(tmp_path):
    save(tmp_path, 1, settings())
    save(tmp_path, 2, settings(), error="the server stopped")

    left = unfinished_jobs(plan_jobs(CASES, None, 2), tmp_path, settings())

    assert [(job.number, job.repeat) for job in left] == [(2, 1), (1, 2), (2, 2)]


def test_runs_with_other_settings_are_never_mixed(tmp_path):
    folder = tmp_path / "files"
    folder.mkdir()
    (folder / "a.txt").write_text("old", encoding="utf-8")
    before = settings(folder=folder)
    save(tmp_path, 1, before)
    (folder / "a.txt").write_text("new", encoding="utf-8")

    changed = settings("other", CASES[:1], folder=folder)

    with pytest.raises(TraceError, match="this changed: model, cases, files"):
        unfinished_jobs(plan_jobs(CASES, None, 1), tmp_path, changed)


def test_a_folder_from_an_older_version_cannot_be_resumed(tmp_path):
    save(tmp_path, 1, None)

    with pytest.raises(TraceError, match="can't be resumed"):
        unfinished_jobs(plan_jobs(CASES, None, 1), tmp_path, settings())


def test_a_new_token_can_resume_a_run_but_a_new_variable_cannot():
    def remote(token):
        return settings(server=RemoteServer("https://a.com", {"Authorization": token}))

    def local(mode):
        return settings(server=SERVER.model_copy(update={"env": {"MODE": mode}}))

    assert remote("old") == remote("new")
    assert local("read") != local("write")

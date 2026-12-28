"""Test a whole run through the real OpenAI client, against a stand-in for OpenAI."""

import sys
import threading
from http.server import ThreadingHTTPServer

from fake_openai import FakeOpenAI
from scripted_run import SERVER, TESTS

from breakmcp.cli import main


def test_a_run_and_its_report_match_the_baseline(tmp_path, monkeypatch, capsys):
    openai = ThreadingHTTPServer(("127.0.0.1", 0), FakeOpenAI)
    threading.Thread(target=openai.serve_forever, daemon=True).start()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{openai.server_port}/v1")
    cases = str(TESTS / "cases" / "demo.yaml")
    baseline = str(TESTS / "cases" / "demo-baseline.json")

    options = ["--allow-writes", "--model", "scripted-ci", "--max-cost", "inf"]
    ran = main(["run", *options, cases, sys.executable, *SERVER.args])
    openai.shutdown()
    openai.server_close()

    assert ran == 0
    [folder] = (tmp_path / "traces").glob("*/")
    assert main(["report", "--baseline", baseline, str(folder)]) == 0
    assert "| tool | 2/2 | 100% |" in capsys.readouterr().out

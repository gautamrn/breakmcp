import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from breakmcp.cli import main
from breakmcp.models import Reply, ToolCall
from breakmcp.servers import (
    RemoteServer,
    ServerError,
    build_server,
    hide,
    secrets_of,
)

KEYS = [sys.executable, str(Path(__file__).parent / "servers" / "keys.py")]
KEY = 'sk-"quoted"-12345'
URL = "https://example.com/mcp"


@pytest.fixture(autouse=True)
def clean_folder(tmp_path, monkeypatch):
    """Keep the developer's own .env file out of these tests."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DEMO_KEY", raising=False)


def test_keys_come_from_the_environment_or_the_env_file(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("DEMO_KEY=from-file\n", encoding="utf-8")

    assert build_server("npx", [], ["DEMO_KEY", "A=b=c"], []).env == {
        "DEMO_KEY": "from-file",
        "A": "b=c",
    }

    monkeypatch.setenv("DEMO_KEY", "from-shell")
    remote = build_server(URL, [], [], ["Authorization: Bearer ${DEMO_KEY}"])
    assert remote == RemoteServer(URL, {"Authorization": "Bearer from-shell"})
    assert "from-shell" not in repr(remote)


@pytest.mark.parametrize(
    ("target", "env", "headers", "message"),
    [
        ("npx", ["DEMO_KEY"], [], "DEMO_KEY is not set"),
        ("npx", ["=x"], [], "--env needs NAME"),
        ("npx", [], ["A: b"], "--header only works with a URL"),
        (URL, ["A=b"], [], "--env only works with a local server"),
        (URL, [], ["hunter2"], "--header needs the form"),
        (URL, [], ["A: b\nC: d"], "invalid characters"),
    ],
)
def test_options_that_make_no_sense_are_rejected(target, env, headers, message):
    with pytest.raises(ServerError, match=message) as error:
        build_server(target, [], env, headers)

    assert "hunter2" not in str(error.value)


def test_secrets_are_hidden_at_any_depth_and_inside_json():
    secrets = secrets_of(build_server("npx", [], [f"K={KEY}", "DEBUG=1"], []))
    data = {"a": [f"key {KEY}", 1, None], "arguments": json.dumps({"key": KEY})}

    assert hide(data, secrets) == {
        "a": ["key [hidden]", 1, None],
        "arguments": '{"key": "[hidden]"}',
    }


def test_a_key_reaches_the_server_but_no_saved_file(tmp_path, monkeypatch):
    seen = []

    def start_model(*_):
        async def model(message):
            seen.append(message)
            if isinstance(message, str):
                return Reply("", (ToolCall("1", "whoami", "{}"),))
            return Reply(f"It's {KEY}")

        return model

    monkeypatch.setattr("breakmcp.run_command.connect_model", start_model)
    monkeypatch.setenv("DEMO_KEY", KEY)
    case = "- {intent: Say who I am., expected_tool: whoami, arguments: {}}\n"
    (tmp_path / "cases.yaml").write_text(case * 2, encoding="utf-8")

    options = ["--allow-writes", "--env", "DEMO_KEY", "cases.yaml"]
    assert main(["run", *options, *KEYS]) == 0

    assert seen[1][0].text == f"Your key is {KEY}"
    saved = [path for path in tmp_path.glob("traces/*/*") if path.is_file()]
    assert len(saved) == 3, "two traces and the server's log"
    for path in saved:
        text = path.read_text("utf-8")
        assert "[hidden]" in text
        assert "12345" not in text


@pytest.fixture
def web_server():
    """An MCP server that needs a key, and can be told to fail tool calls."""

    class Handler(BaseHTTPRequestHandler):
        call_status = 200
        calls = 0

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = data["method"]
            if self.headers.get("Authorization") != "Bearer open-sesame":
                return self.reply(401)
            if method == "tools/call":
                type(self).calls += 1
                return self.reply(self.call_status)
            if "id" not in data:
                return self.reply(202)
            body = {"jsonrpc": "2.0", "id": data["id"]}
            if method == "initialize":
                body["result"] = {
                    "protocolVersion": data["params"]["protocolVersion"],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "web", "version": "1"},
                }
            elif method == "tools/list":
                tool = {"name": "look", "inputSchema": {"type": "object"}}
                body["result"] = {"tools": [tool]}
            else:
                body["error"] = {"code": -32601, "message": "Unknown method"}
            return self.reply(200, json.dumps(body).encode())

        def do_GET(self):
            self.reply(405)

        def reply(self, status, body=b""):
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/mcp", Handler
    server.shutdown()
    server.server_close()


def test_a_header_opens_a_server_that_needs_a_key(web_server, monkeypatch, capsys):
    url, _ = web_server
    assert main(["list", url]) == 1
    error = capsys.readouterr().err
    assert "HTTP 401" in error
    assert "--header" in error

    monkeypatch.setenv("DEMO_KEY", "open-sesame")
    assert main(["list", "--header", "Authorization: Bearer ${DEMO_KEY}", url]) == 0
    assert "look" in capsys.readouterr().out


def test_an_outage_is_not_blamed_on_the_agent(
    web_server, tmp_path, monkeypatch, capsys
):
    url, handler = web_server
    handler.call_status = 503

    async def model(message):
        assert isinstance(message, str), "the model must not see the outage"
        return Reply("", (ToolCall("1", "look", "{}"),))

    monkeypatch.setattr("breakmcp.run_command.connect_model", lambda *_: model)
    case = "- {intent: Look., expected_tool: look, arguments: {}}\n"
    (tmp_path / "cases.yaml").write_text(case * 5, encoding="utf-8")

    header = ["--header", "Authorization: Bearer open-sesame"]
    assert main(["run", "--allow-writes", *header, "cases.yaml", url]) == 1

    assert "HTTP 503" in capsys.readouterr().err
    assert handler.calls == 3, "three failures in a row must stop the batch"


def test_a_url_without_https_gets_a_hint(capsys):
    assert main(["list", "no-such-host.example/mcp"]) == 1

    assert "start it with https://" in capsys.readouterr().err

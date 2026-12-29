"""Test Claude through Anthropic's real client, against a stand-in for its server."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from mcp import Tool

from breakmcp.budget import Budget
from breakmcp.generate import case_writer
from breakmcp.judge import openai_judge
from breakmcp.models import ModelError, ToolCall, ToolResult
from breakmcp.plans import CasePlan
from breakmcp.providers import connect_model, provider_of

LOOK = Tool(name="files.look", description="See it.", input_schema={"type": "object"})
MODEL = "claude-haiku-5-5"
THINKING = {"type": "thinking", "thinking": "Hmm.", "signature": "signed"}


@pytest.fixture
def claude(monkeypatch):
    """Answer with prepared replies, and record what was asked."""
    fake = SimpleNamespace(replies=[], requests=[])

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            size = int(self.headers["Content-Length"])
            fake.requests.append(json.loads(self.rfile.read(size)))
            status, data = fake.replies.pop(0)
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    yield fake
    server.shutdown()
    server.server_close()


def reply(*content, stop="end_turn", new=0, cached=0, saved=0, output=0):
    usage = {"input_tokens": new, "output_tokens": output}
    usage |= {"cache_read_input_tokens": cached, "cache_creation_input_tokens": saved}
    message = {"id": "m", "type": "message", "role": "assistant", "model": MODEL}
    message |= {"content": list(content), "stop_reason": stop, "usage": usage}
    return 200, message


def text(words):
    return {"type": "text", "text": words}


def look(number, **arguments):
    return {
        "type": "tool_use",
        "id": f"call-{number}",
        "name": "files_look",
        "input": arguments,
    }


def test_a_conversation_with_two_calls_and_an_image(claude):
    asked = [THINKING, text("Looking."), look(1, path="é.png"), look(2)]
    claude.replies = [reply(*asked, stop="tool_use"), reply(text("A cat."))]

    async def talk():
        send = connect_model(MODEL, [LOOK], "Look twice.")
        first = await send("What is it?")
        photo = ToolResult("call-1", "", images=("data:image/png;base64,AAAA",))
        return first, await send([photo, ToolResult("call-2", "No path", True)])

    first, second = asyncio.run(talk())

    assert first.calls == (
        ToolCall("call-1", "files.look", '{"path": "é.png"}'),
        ToolCall("call-2", "files.look", "{}"),
    )
    assert (second.text, second.calls, second.model) == ("A cat.", (), MODEL)
    request = claude.requests[1]
    assert request["tools"][0]["name"] == "files_look"
    assert request["system"][0]["text"].endswith("from their server:\nLook twice.")
    question, answer, results = request["messages"]
    assert question == {"role": "user", "content": "What is it?"}
    assert answer["content"][0] == THINKING, "Claude rejects changed thinking"
    assert [block["type"] for block in answer["content"][1:]] == [
        "text",
        "tool_use",
        "tool_use",
    ]
    source = {"type": "base64", "media_type": "image/png", "data": "AAAA"}
    assert results["role"] == "user"
    assert results["content"] == [
        {
            "type": "tool_result",
            "tool_use_id": "call-1",
            "content": [{"type": "image", "source": source}],
            "is_error": False,
        },
        {
            "type": "tool_result",
            "tool_use_id": "call-2",
            "content": [text("No path")],
            "is_error": True,
        },
    ]


@pytest.mark.parametrize(
    ("tokens", "total", "cost"),
    [
        # 700 new at $0.10, 200 cached at $0.01, 100 saved at $0.125, 50 out at $0.50.
        ({"new": 700, "cached": 200, "saved": 100, "output": 50}, 1000, 0.0001095),
        # Over 100,000 in all, so everything costs 5 times as much.
        ({"new": 1000, "cached": 100_000, "output": 100}, 101_000, 0.00575),
    ],
)
def test_cached_tokens_are_counted_and_priced(claude, tokens, total, cost):
    claude.replies = [reply(text("Hi"), **tokens)]

    usage = asyncio.run(connect_model(MODEL, [LOOK])("Hi")).usage

    assert usage.input_tokens == total
    assert usage.cost == pytest.approx(cost)


def test_replies_that_were_stopped(claude):
    claude.replies = [
        reply(text("So"), stop="max_tokens", output=16_000),
        reply(stop="refusal"),
        (400, {"type": "error", "error": {"type": "invalid", "message": "bad tool"}}),
    ]

    cut = asyncio.run(connect_model(MODEL, [LOOK])("Hi"))
    assert cut.cut_off
    assert cut.usage.cost == pytest.approx(0.008)
    with pytest.raises(ModelError, match="safety filter"):
        asyncio.run(connect_model(MODEL, [LOOK])("Hi"))
    with pytest.raises(ModelError, match="Anthropic request failed: .*bad tool"):
        asyncio.run(connect_model(MODEL, [LOOK])("Hi"))


def test_claude_writes_cases_without_an_openai_key(claude):
    form = {"intent": "Show a.txt.", "arguments_json": "{}", "also_accept": []}
    claude.replies = [reply(THINKING, text(json.dumps(form)), output=1000)]
    budget = Budget(1, MODEL)

    case = case_writer(MODEL, None, budget)(CasePlan(LOOK), [LOOK])

    assert (case.intent, case.expected_tool) == ("Show a.txt.", "files.look")
    assert budget.spent == pytest.approx(0.0005)
    [shared, task] = claude.requests[0]["messages"][0]["content"]
    assert shared["text"].startswith("Tools: ")
    assert shared["cache_control"] == {"type": "ephemeral"}
    assert task["text"].startswith("Target tool: files.look")


def test_the_right_key_is_asked_for(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "fake")

    connect_model("gpt-6-luna", [])
    with pytest.raises(ModelError, match="ANTHROPIC_API_KEY is not set"):
        connect_model(MODEL, [])
    with pytest.raises(ModelError, match="only OpenAI models can judge"):
        openai_judge(MODEL)
    assert [provider_of(name) for name in (MODEL, "gpt-6-luna")] == [
        "anthropic",
        "openai",
    ]

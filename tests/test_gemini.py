"""Test Gemini through Google's real client, against a stand-in for its server."""

import asyncio
import json

import pytest
from fake_api import fake_api
from mcp import Tool
from pydantic import ValidationError

from breakmcp.budget import Budget
from breakmcp.generate import _ToolCase, case_writer
from breakmcp.models import ModelError, ToolCall, ToolResult, safe_names
from breakmcp.plans import CasePlan
from breakmcp.providers import connect_asker, connect_model, provider_of

LOOK = Tool(name="3d.look", description="See it.", input_schema={"type": "object"})
MODEL = "gemini-3.5-flash-lite"


@pytest.fixture
def gemini(monkeypatch):
    with fake_api() as fake:
        monkeypatch.setenv("GEMINI_API_KEY", "fake")
        monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", fake.url)
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        yield fake


def reply(*parts, stop="STOP", **tokens):
    candidate = {"content": {"role": "model", "parts": list(parts)}}
    candidate |= {"finishReason": stop}
    data = {"candidates": [candidate], "modelVersion": MODEL, "usageMetadata": tokens}
    return 200, data


def look(number=None, **arguments):
    call = {"name": "_3d_look", "args": arguments}
    return {"functionCall": call | ({"id": number} if number else {})}


def test_a_conversation_with_two_calls_and_an_image(gemini):
    signed = look("a", path="é.png") | {"thoughtSignature": "c2lnbmVk"}
    thought = {"text": "Hmm.", "thought": True}
    gemini.replies = [reply(thought, signed, look()), reply({"text": "A cat."})]

    async def talk():
        send = connect_model(MODEL, [LOOK], "Look twice.")
        first = await send("What is it?")
        photo = ToolResult("a", "", images=("data:image/png;base64,AAAA",))
        return first, await send([photo, ToolResult("call-2", "No path", True)])

    first, second = asyncio.run(talk())

    # The second call had no number, as with older models.
    assert first.calls == (
        ToolCall("a", "3d.look", '{"path": "é.png"}'),
        ToolCall("call-2", "3d.look", "{}"),
    )
    assert first.text == "", "thinking isn't part of the answer"
    assert (second.text, second.calls, second.model) == ("A cat.", (), MODEL)
    request = gemini.requests[1]
    [declared] = request["tools"][0]["functionDeclarations"]
    assert declared["name"] == "_3d_look"
    assert declared["parameters_json_schema"] == {"type": "object"}
    system = request["systemInstruction"]["parts"][0]["text"]
    assert system.endswith("from their server:\nLook twice.")
    question, answer, results = request["contents"]
    assert question["parts"] == [{"text": "What is it?"}]
    assert answer["parts"][1]["thoughtSignature"] == "c2lnbmVk"
    good, bad = (part["functionResponse"] for part in results["parts"])
    assert (good["id"], good["name"]) == ("a", "_3d_look")
    assert good["response"] == {"output": ""}
    assert good["parts"][0]["inline_data"] == {"mime_type": "image/png", "data": "AAAA"}
    assert "id" not in bad
    assert bad["response"] == {"error": "No path"}


def test_thinking_and_cached_tokens_are_priced(gemini):
    tokens = {"promptTokenCount": 1000, "cachedContentTokenCount": 400}
    tokens |= {"candidatesTokenCount": 20, "thoughtsTokenCount": 80}
    gemini.replies = [reply({"text": "Hi"}, **tokens)]

    usage = asyncio.run(connect_model(MODEL, [LOOK])("Hi")).usage

    assert (usage.input_tokens, usage.output_tokens) == (1000, 100)
    # 600 new at $0.30, 400 cached at $0.03, and 100 out at $2.50.
    assert usage.cost == pytest.approx(0.000442)


def test_replies_that_were_stopped(gemini):
    gemini.replies = [
        reply({"text": "So"}, stop="MAX_TOKENS"),
        reply(stop="MALFORMED_FUNCTION_CALL"),
        (200, {"promptFeedback": {"blockReason": "SAFETY"}}),
        (400, {"error": {"code": 400, "message": "bad tool", "status": "INVALID"}}),
    ]

    assert asyncio.run(connect_model(MODEL, [LOOK])("Hi")).cut_off
    for reason in ("MALFORMED_FUNCTION_CALL", "safety filter", "failed: .*bad tool"):
        with pytest.raises(ModelError, match=reason):
            asyncio.run(connect_model(MODEL, [LOOK])("Hi"))


def test_a_busy_server_is_asked_again(gemini):
    busy = {"error": {"code": 429, "message": "slow down", "status": "BUSY"}}
    gemini.replies = [(429, busy), reply({"text": "Hi"})]

    assert asyncio.run(connect_model(MODEL, [LOOK])("Hi")).text == "Hi"


def test_a_hanging_server_is_given_up_on(gemini, monkeypatch):
    busy = {"error": {"code": 503, "message": "overloaded", "status": "BUSY"}}
    gemini.replies = [(503, busy)] * 5
    monkeypatch.setattr("breakmcp.gemini_api.TIME_LIMIT", 0.5)

    with pytest.raises(ModelError, match="didn't answer within 0.5 seconds"):
        asyncio.run(connect_model(MODEL, [LOOK])("Hi"))


def test_gemini_writes_cases_without_an_openai_key(gemini):
    form = {"intent": "Show a.txt.", "arguments_json": "{}", "also_accept": []}
    gemini.replies = [
        reply({"text": json.dumps(form)}, candidatesTokenCount=1000),
        reply({"text": '{"intent": "Sh'}, stop="MAX_TOKENS"),
    ]
    budget = Budget(1, MODEL)

    case = case_writer(MODEL, None, budget)(CasePlan(LOOK), [LOOK])

    assert (case.intent, case.expected_tool) == ("Show a.txt.", "3d.look")
    assert budget.spent == pytest.approx(0.0025)
    with pytest.raises(ValidationError):
        connect_asker(MODEL)("", "", "", _ToolCase)


def test_names_and_keys(monkeypatch):
    names = ["1a", "_1a", "-b", "ok", "9" * 64]
    sent = safe_names(names, letter_first=True)
    assert (sent["ok"], sent["_1a"], sent["1a"]) == ("ok", "_1a", "_1a_2")
    assert len(set(sent.values())) == len(names)
    assert all(name[0] in "_o" and len(name) <= 64 for name in sent.values())

    assert provider_of(MODEL) == "google"
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ModelError, match="GEMINI_API_KEY is not set"):
        connect_model(MODEL, [])

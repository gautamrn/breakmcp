import asyncio
import re
from types import SimpleNamespace

import pytest
from mcp import Tool

from breakmcp.models import (
    ModelError,
    ToolCall,
    ToolResult,
    safe_names,
)
from breakmcp.openai_api import openai_model

LOOK = Tool(name="look", description="See a photo.", input_schema={"type": "object"})


@pytest.fixture
def openai(monkeypatch):
    """Replace OpenAI with prepared responses, and record each request's input."""
    fake = SimpleNamespace(responses=[], inputs=[], tools=None, open=0)

    async def create(**request):
        fake.inputs.append(list(request["input"]))
        fake.tools = request["tools"]
        fake.instructions = request["instructions"]
        return fake.responses.pop(0)

    class Client:
        responses = SimpleNamespace(create=create)

        def __init__(self, **options):
            fake.open += 1

        async def __aenter__(self):
            return self

        async def __aexit__(self, *error):
            fake.open -= 1

    monkeypatch.setattr("breakmcp.openai_api.AsyncOpenAI", Client)
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    yield fake
    assert fake.open == 0, "every connection must be closed"


def response(*output, text="", status="completed", tokens=(0, 0, 0, 0)):
    total, cached, written, output_tokens = tokens
    details = SimpleNamespace(cached_tokens=cached, cache_write_tokens=written)
    usage = SimpleNamespace(
        input_tokens=total, input_tokens_details=details, output_tokens=output_tokens
    )
    return SimpleNamespace(
        output=list(output),
        output_text=text,
        status=status,
        usage=usage,
        model="some-model-2026-12-01",
    )


def test_a_conversation_keeps_its_history_and_sends_images(openai):
    asked = SimpleNamespace(
        type="function_call", call_id="id-1", name="look", arguments="{}"
    )
    openai.responses = [response(asked), response(text="A cat.")]

    async def talk():
        send = openai_model("some-model", [LOOK])
        first = await send("What is in the photo?")
        photo = ToolResult("id-1", "", images=("data:image/png;base64,AAAA",))
        return first, await send([photo])

    first, second = asyncio.run(talk())

    assert first.calls == (ToolCall("id-1", "look", "{}"),)
    assert (second.text, second.calls) == ("A cat.", ())
    assert second.model == "some-model-2026-12-01"
    assert openai.tools[0]["name"] == "look"
    question, call, result = openai.inputs[1]
    assert question == {"role": "user", "content": "What is in the photo?"}
    assert call is asked
    assert result["call_id"] == "id-1"
    assert result["output"][1]["image_url"] == "data:image/png;base64,AAAA"


def test_a_cut_off_reply_still_counts_its_cost(openai):
    openai.responses = [response(status="incomplete", tokens=(0, 0, 0, 4000))]

    reply = asyncio.run(openai_model("gpt-6-luna", [LOOK])("Hi"))

    assert reply.cut_off
    assert reply.usage.cost == pytest.approx(0.002)


def test_the_servers_instructions_reach_the_model(openai):
    openai.responses = [response(text="Hi"), response(text="Hi")]

    asyncio.run(openai_model("m", [LOOK])("Hi"))
    assert openai.instructions == "You are a helpful assistant."

    asyncio.run(openai_model("m", [LOOK], "Look twice.")("Hi"))
    assert openai.instructions.endswith("from their server:\nLook twice.")


def test_a_failed_reply_is_reported(openai):
    openai.responses = [response(status="failed")]

    with pytest.raises(ModelError, match="the model's reply was failed"):
        asyncio.run(openai_model("some-model", [LOOK])("Hi"))


@pytest.mark.parametrize(
    ("model", "tokens", "cost"),
    [
        # 700 new at $0.10, 200 cached at $0.01, 100 saved at $0.125, 50 out at $0.50.
        ("gpt-6-luna", (1000, 200, 100, 50), 0.0001095),
        # 300,000 at $0.20, then 1,000 out at $0.75.
        ("gpt-6-luna", (300_000, 0, 0, 1000), 0.06075),
        ("a-new-model", (1000, 0, 0, 50), None),
    ],
)
def test_the_cost_follows_the_price_list(openai, model, tokens, cost):
    openai.responses = [response(text="Hi", tokens=tokens)]

    reply = asyncio.run(openai_model(model, [LOOK])("Hi"))

    assert reply.usage.input_tokens == tokens[0]
    assert reply.usage.cost == (cost if cost is None else pytest.approx(cost))


def test_names_that_openai_rejects_are_changed_only_for_openai(openai):
    dotted = Tool(name="files.look", input_schema={"type": "object"})
    asked = SimpleNamespace(
        type="function_call", call_id="1", name="files_look", arguments="{}"
    )
    openai.responses = [response(asked)]

    reply = asyncio.run(openai_model("m", [LOOK, dotted])("Look."))

    assert [tool["name"] for tool in openai.tools] == ["look", "files_look"]
    assert reply.calls == (ToolCall("1", "files.look", "{}"),)


def test_changed_names_stay_short_and_different():
    names = ["a_b", "a.b", "a/b", "x" * 100, "x" * 101, "é"]

    sent = safe_names(names)

    assert sent["a_b"] == "a_b", "a good name is kept"
    assert len(set(sent.values())) == len(names)
    assert all(re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name) for name in sent.values())

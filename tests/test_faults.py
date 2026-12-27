import asyncio

import pytest

from toolgrade.faults import FAULT_MODES, FaultError, FaultPlan, FaultProxy
from toolgrade.models import ToolCall, ToolResult


class FakeCaller:
    """Records every call that gets past the proxy and returns a fixed result."""

    def __init__(self) -> None:
        self.calls: list[ToolCall] = []

    async def __call__(self, call: ToolCall) -> ToolResult:
        self.calls.append(call)
        return ToolResult(call.id, f"real:{call.name}")


def call(name: str, call_id: str = "id-1") -> ToolCall:
    return ToolCall(call_id, name, "{}")


def test_without_a_plan_every_call_reaches_the_server():
    real = FakeCaller()
    proxy = FaultProxy(real)

    result, injected = asyncio.run(proxy(call("read_file")))

    assert result == ToolResult("id-1", "real:read_file")
    assert injected is None
    assert len(real.calls) == 1


@pytest.mark.parametrize(
    ("mode", "is_error"),
    [
        ("error", True),
        ("timeout", True),
        ("malformed", False),
        ("empty", False),
    ],
)
def test_persistent_fault_intercepts_every_call_without_touching_server(mode, is_error):
    real = FakeCaller()
    proxy = FaultProxy(real, FaultPlan(mode))

    first, first_fault = asyncio.run(proxy(call("read_file", "1")))
    second, second_fault = asyncio.run(proxy(call("read_file", "2")))

    assert (first_fault, second_fault) == (mode, mode)
    assert (first.is_error, second.is_error) == (is_error, is_error)
    assert (first.call_id, second.call_id) == ("1", "2")
    assert real.calls == []


def test_transient_fault_fails_each_tool_n_times_then_passes_through():
    real = FakeCaller()
    proxy = FaultProxy(real, FaultPlan("error", times=1))

    async def sequence():
        return [
            await proxy(call("list_dir", "1")),
            await proxy(call("list_dir", "2")),
            await proxy(call("move_file", "3")),
            await proxy(call("move_file", "4")),
        ]

    results = asyncio.run(sequence())

    assert [fault for _, fault in results] == ["error", None, "error", None]
    assert [res.text for res, _ in results][1::2] == ["real:list_dir", "real:move_file"]
    assert [c.name for c in real.calls] == ["list_dir", "move_file"]


def test_fault_modes_produce_expected_payloads():
    real = FakeCaller()
    outputs = {}
    for mode in FAULT_MODES:
        proxy = FaultProxy(real, FaultPlan(mode))
        result, _ = asyncio.run(proxy(call("search")))
        outputs[mode] = result

    assert "service unavailable" in outputs["error"].text
    assert "Timed out" in outputs["timeout"].text
    assert outputs["malformed"].text.startswith("{")
    assert outputs["empty"].text == ""


@pytest.mark.parametrize(
    ("mode", "times"),
    [
        ("explode", None),
        ("error", 0),
        ("error", -1),
    ],
)
def test_invalid_fault_plan_is_rejected(mode, times):
    with pytest.raises(FaultError):
        FaultPlan(mode, times)

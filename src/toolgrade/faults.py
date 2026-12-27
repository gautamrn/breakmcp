"""Inject tool faults between the model and the server, to test error recovery."""

from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from toolgrade.models import ToolCall, ToolResult

FAULT_MODES = ("error", "timeout", "malformed", "empty")

# Makes one real tool call against the server.
ToolCaller = Callable[[ToolCall], Awaitable[ToolResult]]


class FaultError(Exception):
    """The fault settings make no sense."""


@dataclass(frozen=True)
class FaultPlan:
    """Which fault to inject, and how many calls to each tool should get it.

    When `times` is None, every call fails (a persistent outage). When `times` is
    a positive number, the first `times` calls to each tool fail and later retries
    reach the real server (a transient flake).
    """

    mode: str
    times: int | None = None

    def __post_init__(self) -> None:
        if self.mode not in FAULT_MODES:
            choices = ", ".join(FAULT_MODES)
            raise FaultError(f"unknown fault '{self.mode}'; choose from {choices}")
        if self.times is not None and self.times < 1:
            raise FaultError("fault count must be a whole number from 1 up")


def fault_result(mode: str, call: ToolCall) -> ToolResult:
    """Build the result a model sees when `mode` fires on `call`.

    `error` and `timeout` set `is_error=True`, like a failing MCP tool.
    `malformed` and `empty` leave `is_error=False`, simulating a server that
    claims success while returning broken or blank data.
    """
    if mode == "error":
        return ToolResult(
            call.id,
            f"Temporary error in '{call.name}': service unavailable, please retry.",
            is_error=True,
        )
    if mode == "timeout":
        return ToolResult(
            call.id,
            f"Timed out waiting for '{call.name}' to respond.",
            is_error=True,
        )
    if mode == "malformed":
        return ToolResult(
            call.id,
            '{"status": "ok", "items": [{"id": 1, "text": ',
            is_error=False,
        )
    if mode == "empty":
        return ToolResult(call.id, "", is_error=False)
    raise FaultError(f"unknown fault '{mode}'")


class FaultProxy:
    """Sits between the agent loop and the MCP client to intercept tool calls.

    Returns `(result, fault_mode)` so the trace knows whether the failure was
    injected or came from the real server.
    """

    def __init__(self, call_tool: ToolCaller, plan: FaultPlan | None = None) -> None:
        self._call_tool = call_tool
        self._plan = plan
        self._injected: Counter[str] = Counter()

    async def __call__(self, call: ToolCall) -> tuple[ToolResult, str | None]:
        if self._plan and self._should_inject(call.name):
            self._injected[call.name] += 1
            return fault_result(self._plan.mode, call), self._plan.mode
        return await self._call_tool(call), None

    def _should_inject(self, tool_name: str) -> bool:
        assert self._plan is not None
        return self._plan.times is None or self._injected[tool_name] < self._plan.times

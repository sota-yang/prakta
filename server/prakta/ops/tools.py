"""Agent tool for Prakta's self-upgrade (Decision 15).

The tool is offered only while the owner has switched self-upgrade on
(after a verified rollback). It asks the ops block to start the upgrade
in a detached transient unit; the agent is told the upgrade is starting
rather than waiting for the restart.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, ClassVar

from noeta import Extension, ToolOutput, text_output

if TYPE_CHECKING:
    from .facade import Ops


class RequestSelfUpgradeTool:
    read_only = False
    clearable = False
    name = "request_self_upgrade"
    description = (
        "Ask Prakta to upgrade and restart itself now. Only use this when the owner has "
        "explicitly allowed self-upgrade and the upgrade target is ready; the server restarts "
        "and this conversation resumes afterwards."
    )
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {"target": {"type": "string", "description": "Optional commit or version."}},
        "required": [],
    }

    def __init__(self, ops: Ops, is_outsider: Callable[[Any], bool]) -> None:
        self._ops = ops
        self._is_outsider = is_outsider

    async def run(self, input: dict[str, Any], ctx: Any) -> ToolOutput:
        if self._is_outsider(ctx):
            return text_output(
                "Not started: this conversation carries other people's words, and an upgrade "
                "runs with your owner's own reach. It starts only from your owner's own "
                "conversations.",
                is_error=True,
            )
        if not self._ops.self_upgrade_on:
            return text_output(
                "Self-upgrade is switched off; the owner upgrades by hand.", is_error=True
            )
        try:
            await self._ops.request_self_upgrade(input.get("target") or None)
        except Exception as exc:  # noqa: BLE001 -- the tool reports any start failure
            return text_output(f"Self-upgrade not started: {exc}", is_error=True)
        return text_output("Self-upgrade started; Prakta will restart and resume.")


class OpsToolsExtension(Extension):
    """Offers the self-upgrade tool only when the setting is on; it refuses
    in conversations with outsiders (``is_outsider(ctx)``)."""

    name = "prakta_ops_tools"

    def __init__(self, ops: Ops, is_outsider: Callable[[Any], bool]) -> None:
        self._tool = RequestSelfUpgradeTool(ops, is_outsider)

    def tools(self, view: Any) -> list[Any]:
        if not self._tool._ops.self_upgrade_on:
            return []
        return [self._tool]

# ruff: noqa: RUF001
"""Plugins' actions as tools of the Bots that may use them."""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable, Collection, Mapping
from typing import TYPE_CHECKING, Any, Protocol

from noeta import Extension, ToolOutput, text_output

from .parts import ActionFailed, PluginAction
from .settings import InvalidSettings

if TYPE_CHECKING:
    from .facade import Plugins

#: Kind of the action asks that run a plugin's action once approved.
RUN_ACTION = "plugin_action"
_JSON_TYPES = {"number": "number", "boolean": "boolean"}
_HINTS = {
    "bot": "The id of a Bot.",
    "project": "The id of a project.",
    "machine": "The id of a machine.",
    "model": "The name of a model.",
    "chat": "The id of a chat.",
    "time": "A time of day like 08:30.",
}


class AskOwner(Protocol):
    def __call__(
        self,
        *,
        action: str,
        spec: dict[str, Any],
        session_id: str,
        title: str,
        question: str,
        facts: list[dict[str, Any]],
        refusal: str,
        task_id: str,
        root_task_id: str,
        ask_id: str,
    ) -> Awaitable[str]: ...


def input_schema(action: PluginAction) -> dict[str, Any]:
    """An action's fields as a tool's JSON schema."""
    properties: dict[str, Any] = {}
    for field in action.input:
        kind = str(field.get("type"))
        spec: dict[str, Any] = {"type": _JSON_TYPES.get(kind, "string")}
        if kind == "list":
            spec = {"type": "array", "items": {"type": "string"}}
        elif kind == "choice":
            spec = {"enum": [o["value"] for o in field.get("options") or []]}
        hint = _HINTS.get(str(field.get("of")) if kind == "list" else kind, "")
        words = [str(field.get("title") or ""), str(field.get("description") or ""), hint]
        spec["description"] = " ".join(w for w in words if w)
        if "default" in field:
            spec["default"] = field["default"]
        properties[str(field["key"])] = spec
    required = [str(f["key"]) for f in action.input if f.get("required") and "default" not in f]
    return {"type": "object", "properties": properties, "required": required}


def tool_name(action: PluginAction, taken: Collection[str] = ()) -> str:
    """Model APIs allow 64 characters, and one tool of each name."""
    name = f"{action.plugin}_{action.name}"
    if len(name) <= 64 and name not in taken:
        return name
    digest = hashlib.sha256(action.id.encode()).hexdigest()[:8]
    return f"{name[:55]}_{digest}"


class ActionTool:
    read_only = False
    clearable = False

    def __init__(
        self, name: str, action: PluginAction, bot_id: str, asks_first: bool, owner: PluginActions
    ) -> None:
        self.name = name
        self.description = action.description or action.title
        if asks_first:
            self.description += (
                " Your owner is asked first: the call returns at once, and what came of it "
                "arrives as a later message."
            )
        self.input_schema = input_schema(action)
        self._action = action
        self._bot_id = bot_id
        self._owner = owner

    async def run(self, input: dict[str, Any], ctx: Any) -> ToolOutput:
        return await self._owner.call(self._action, self._bot_id, input, ctx)


class PluginActions(Extension):
    """Offers each task the actions its Bot may start. What needs the owner's
    word becomes an ask, and :meth:`apply` runs it once it is given."""

    name = "prakta_plugin_actions"

    def __init__(
        self,
        plugins: Plugins,
        ask_owner: AskOwner,
        *,
        is_outsider: Callable[[Any], bool],
        agent_of: Callable[[Any], str],
        session_of: Callable[[str], Awaitable[str]],
    ) -> None:
        self._plugins = plugins
        self._ask_owner = ask_owner
        self._is_outsider = is_outsider
        self._agent_of = agent_of
        self._session_of = session_of

    def tools(self, view: Any) -> list[Any]:
        state = view.state
        if state.parent_id is not None:
            return []
        bot_id = self._agent_of(state)
        outsider = self._is_outsider(state)
        out: dict[str, ActionTool] = {}
        for action in self._plugins.actions():
            mode = self._plugins.action_mode(bot_id, action)
            if mode != "off" and (action.audience == "all" or not outsider):
                name = tool_name(action, out)
                out[name] = ActionTool(name, action, bot_id, mode == "ask", self)
        return list(out.values())

    async def call(
        self, action: PluginAction, bot_id: str, values: dict[str, Any], ctx: Any
    ) -> ToolOutput:
        # The owner may have changed it since the tools were listed.
        mode = self._plugins.action_mode(bot_id, action)
        if mode == "off" or (action.audience != "all" and self._is_outsider(ctx)):
            return text_output(f"You may not use {action.title!r} here.", is_error=True)
        try:
            checked = self._plugins.check_action_input(action, values)
        except InvalidSettings as exc:
            return text_output(f"Not done: {exc}", is_error=True)
        call = hashlib.sha256(f"{ctx.task_id}:{ctx.call_id}".encode()).hexdigest()[:16]
        session_id = await self._session_of(ctx.root_id or ctx.task_id)
        if mode == "ask":
            await self._ask(action, checked, ctx, call, bot_id, session_id)
            return text_output(
                "Your owner has been asked. Do not do this another way in the meantime; the "
                "result arrives as a message."
            )
        try:
            run = await self._plugins.run_action(
                action.id,
                checked,
                caller="bot",
                bot_id=bot_id,
                task_id=session_id,
                run_id=f"act-{call}",
            )
        except ActionFailed as exc:
            return text_output(f"{action.title} failed: {exc}", is_error=True)
        return text_output(run["text"] or "Done.", action_run=run["id"])

    async def _ask(
        self,
        action: PluginAction,
        values: dict[str, Any],
        ctx: Any,
        call: str,
        bot_id: str,
        session_id: str,
    ) -> None:
        titles = {str(f["key"]): str(f.get("title") or f["key"]) for f in action.input}
        await self._ask_owner(
            action=RUN_ACTION,
            spec={
                "action_id": action.id,
                "values": values,
                "bot_id": bot_id,
                "session_id": session_id,
                "run_id": f"act-{call}",
            },
            session_id=session_id,
            title=action.title,
            question=f"**{action.title}？**",
            facts=[
                {"label": titles[key], "text": _shown(value)}
                for key, value in values.items()
                if value not in (None, "", [])
            ],
            refusal=f"主人拒绝了「{action.title}」。",
            task_id=ctx.task_id,
            root_task_id=ctx.root_id or ctx.task_id,
            ask_id=f"a-act-{call}",
        )

    async def apply(self, spec: Mapping[str, Any]) -> str:
        """Run an approved action; returns what to tell its conversation."""
        try:
            action = self._plugins.action(str(spec["action_id"]))
            run = await self._plugins.run_action(
                action.id,
                spec["values"],
                caller="bot",
                bot_id=str(spec["bot_id"]),
                task_id=str(spec["session_id"]),
                run_id=str(spec["run_id"]),
            )
        except (KeyError, InvalidSettings, ActionFailed) as exc:
            return f"主人已同意，但执行失败：{exc}"
        if run["status"] == "failed":
            return f"主人已同意，但执行失败：{run['text']}"
        done = "已完成" if run["status"] == "done" else "执行中"
        return f"主人已同意「{action.title}」，{done}。\n\n{run['text']}".strip()


def _shown(value: Any) -> str:
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list):
        return "、".join(str(v) for v in value)
    return str(value)

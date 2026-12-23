"""The noeta Extension routing loads into every agent.

It does two jobs inside each routing conversation's task:

* outbound (Decision 28): it learns what woke each turn from the delivery
  that opened it, sends what the agent says in a chat-woken turn back to the
  chat, and returns a "tell agent" turn's answer to the asking conversation;
* agent tools: tell another agent, post to this chat, change a binding.

What woke the current turn is recorded in the task's own log (``turn``
records), so tools and redelivery after a crash read the same answer.
"""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any, ClassVar

from noeta import TaskView, ToolContext, ToolOutput, text_output
from noeta.core.events import InputTaken, ModelReplied, Recorded, Say, TaskEnded, Waiting

from prakta_sdk.noeta_ext import OutboundChannelExtension

from .values import MAX_AGENT_HOPS

if TYPE_CHECKING:
    from .facade import Routing

log = logging.getLogger("prakta.routing")

EXTENSION_NAME = "prakta_routing"
#: Task config key naming the routing conversation a task belongs to.
CONVERSATION_KEY = "prakta_conversation"
#: And the kind of place it is (``owner_dm``, ``task``, …).
PLACE_KEY = "prakta_place"


def current_turn(state: Any) -> dict[str, Any]:
    """The last recorded turn in this extension's folded state."""
    turn = state.get("turn") if isinstance(state, dict) else None
    return turn if isinstance(turn, dict) else {}


class RoutingExtension(OutboundChannelExtension):
    """Outbound replies, answer return and the agent tools."""

    name = EXTENSION_NAME

    def __init__(self, routing: Routing) -> None:
        self._routing = routing
        self._tools = (_TellAgent(routing), _PostToChat(routing), _ChangeBinding(routing))

    # -- state ------------------------------------------------------------

    def reduce(self, state: Any, kind: str, data: Any) -> Any:
        state = super().reduce(state, kind, data)
        if kind in ("turn", "answered") and isinstance(data, dict):
            folded = {**(state if isinstance(state, dict) else {}), kind: data}
            if isinstance(data.get("through"), int):
                folded["through"] = data["through"]
            return folded
        return state

    def delivered_through(self, view: TaskView) -> int | None:
        cursor = self.delivered_through_cursor(view)
        if cursor is None and view.state.config.get(CONVERSATION_KEY):
            # Before the first record: redeliver from the start, so a crash
            # before the first turn record still records it.
            return 0
        return cursor

    # -- tools ------------------------------------------------------------

    def tools(self, view: TaskView) -> list[Any]:
        return list(self._tools) if view.state.config.get(CONVERSATION_KEY) else []

    # -- events -----------------------------------------------------------

    async def on_event(self, view: TaskView, recorded: Recorded) -> None:
        conversation = view.state.config.get(CONVERSATION_KEY)
        if not conversation or self.is_own_record(recorded):
            return
        event = recorded.event
        opened_here = view.state.turn_open and view.state.turn_seq == recorded.seq
        try:
            if isinstance(event, ModelReplied):
                await self._reply(view, recorded, event, conversation)
            elif isinstance(event, Waiting | TaskEnded):
                await self._answer(view, recorded, event, conversation)
        except Exception:
            log.exception("routing: outbound failed in %s at seq %s", view.task_id, recorded.seq)
            return
        if opened_here:
            try:
                await self._answer_closed_turn(view, recorded, conversation)
            except Exception:
                log.exception("routing: answer failed in %s at seq %s", view.task_id, recorded.seq)
            await self._open_turn(view, recorded, conversation)

    async def _open_turn(self, view: TaskView, recorded: Recorded, conversation: str) -> None:
        """Record what opened the turn: the first message the take carried
        (Prakta always sends with ``when="now"``, so its messages never wait
        in noeta's queue and open the turn they are taken in)."""
        data: dict[str, Any] = {"seq": recorded.seq, "through": recorded.seq, "kind": ""}
        event = recorded.event
        if isinstance(event, InputTaken):
            first = next((item for item in event.items if isinstance(item.body, Say)), None)
            if first is not None:
                delivery = await self._routing._delivery_at(conversation, view.task_id, first.seq)
                if delivery is not None:
                    data.update(
                        kind=delivery["cause_kind"],
                        delivery=delivery["id"],
                        reply=delivery["reply_target"],
                        hop=delivery["hop"],
                        answer_to=delivery["answer_to"],
                    )
        view.record(self.name, "turn", data)

    def _turn_of(self, view: TaskView, seq: int) -> dict[str, Any]:
        """The recorded turn an event at ``seq`` belongs to, or ``{}``."""
        turn = current_turn(view.state.ext.get(self.name))
        if view.state.turn_seq == seq:
            # The event closed the turn and a queued message reopened one at
            # the same seq: the event still belongs to the turn before.
            return turn
        return turn if turn.get("seq") == view.state.turn_seq else {}

    async def _reply(
        self, view: TaskView, recorded: Recorded, event: ModelReplied, conversation: str
    ) -> None:
        text = event.response.message.text.strip()
        target = self._turn_of(view, recorded.seq).get("reply")
        if not text or not isinstance(target, dict):
            return
        await self._routing._send_reply(
            conversation, target, text, source_key=f"{view.task_id}:{recorded.seq}"
        )
        view.record(self.name, "delivered", {"through": recorded.seq})

    async def _answer(
        self, view: TaskView, recorded: Recorded, event: Waiting | TaskEnded, conversation: str
    ) -> None:
        if isinstance(event, Waiting) and event.on != "input":
            return
        turn = self._turn_of(view, recorded.seq)
        answer_to = turn.get("answer_to")
        state = view.state.ext.get(self.name)
        answered = state.get("answered", {}) if isinstance(state, dict) else {}
        if not answer_to or answered.get("seq") == turn.get("seq"):
            return
        if isinstance(event, Waiting):
            answer = str(event.detail.get("answer") or "")
            failure = str(event.detail.get("turn_failed") or "")
        else:
            answer, failure = event.answer, event.error
        await self._return(view, recorded, conversation, turn, answer, failure)

    async def _answer_closed_turn(
        self, view: TaskView, recorded: Recorded, conversation: str
    ) -> None:
        """A turn opened right after the last one closed, with no ``Waiting``
        between them (a message was already in the inbox): the closed turn
        still owes its answer. Its text is still the state's last answer,
        since only the next model reply replaces it."""
        turn = current_turn(view.state.ext.get(self.name))
        if not turn.get("answer_to") or turn.get("seq") == recorded.seq:
            return
        state = view.state.ext.get(self.name)
        answered = state.get("answered", {}) if isinstance(state, dict) else {}
        if answered.get("seq") == turn.get("seq"):
            return
        await self._return(view, recorded, conversation, turn, view.state.last_answer, "")

    async def _return(
        self,
        view: TaskView,
        recorded: Recorded,
        conversation: str,
        turn: dict[str, Any],
        answer: str,
        failure: str,
    ) -> None:
        text = answer or (f"(no answer: {failure})" if failure else "(no answer)")
        await self._routing._return_answer(
            from_conversation=conversation,
            to_conversation=str(turn["answer_to"]),
            text=text,
            hop=int(turn.get("hop") or 0) + 1,
        )
        view.record(self.name, "answered", {"seq": turn.get("seq"), "through": recorded.seq})


# -- tools ------------------------------------------------------------------


class _RoutingTool:
    read_only = False
    clearable = False
    name = ""
    description = ""
    input_schema: ClassVar[dict[str, Any]] = {}

    def __init__(self, routing: Routing) -> None:
        self._routing = routing

    @staticmethod
    def turn(ctx: ToolContext) -> dict[str, Any]:
        return current_turn(ctx.state.get(EXTENSION_NAME))


class _TellAgent(_RoutingTool):
    name = "tell_agent"
    description = (
        "Send a message to another agent. It goes into your conversation with that agent; its "
        "answer comes back to this conversation later as a new message (it is not posted to any "
        "chat: use post_to_chat to pass it on)."
    )
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "agent": {"type": "string", "description": "The other agent's id."},
            "message": {"type": "string", "description": "What to tell it."},
        },
        "required": ["agent", "message"],
    }

    async def run(self, input: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        turn = self.turn(ctx)
        hop = (int(turn.get("hop") or 0) if turn.get("kind") == "agent_message" else 0) + 1
        if hop > MAX_AGENT_HOPS:
            return text_output(
                f"Not sent: this exchange between agents already took {hop - 1} hops "
                f"(limit {MAX_AGENT_HOPS}). Answer with what you have.",
                is_error=True,
            )
        try:
            conversation = await self._routing._conversation_of_task(ctx.task_id)
            await self._routing.agent_message(
                from_conversation=conversation["id"],
                to_agent=str(input["agent"]),
                text=str(input["message"]),
                hop=hop,
                outsider=self._routing.is_outsider(ctx),
            )
        except (KeyError, LookupError, ValueError) as exc:
            return text_output(f"Not sent: {exc}", is_error=True)
        return text_output(f"Sent to {input['agent']}; its answer will arrive here as a message.")


class _PostToChat(_RoutingTool):
    name = "post_to_chat"
    description = (
        "Post a message into the outside chat this conversation belongs to. Replies in a turn "
        "started by a chat message are sent there by themselves; use this in other turns (a "
        "worker's report, another agent's answer) or for an extra message. reply_to is a "
        "message_id from the chat; mention lists sender ids to @mention."
    )
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "reply_to": {"type": "string", "description": "A message_id to reply to."},
            "mention": {
                "type": "array",
                "items": {"type": "string"},
                "description": "sender_id values to @mention.",
            },
        },
        "required": ["text"],
    }

    async def run(self, input: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        try:
            conversation = await self._routing._conversation_of_task(ctx.task_id)
            message_id = await self._routing.post_to_chat(
                conversation_id=conversation["id"],
                text=str(input["text"]),
                reply_to=input.get("reply_to") or None,
                mentions=tuple(str(m) for m in input.get("mention") or ()),
                source_key=ctx.idempotency_key,
            )
        except (KeyError, LookupError, ValueError) as exc:
            return text_output(f"Not posted: {exc}", is_error=True)
        return text_output(f"Posted (message_id {message_id or 'unknown'}).")


class _ChangeBinding(_RoutingTool):
    name = "change_binding"
    description = (
        "Change which agent answers a chat and how: wake mode 'at' (only @-mentions or replies "
        "wake the agent) or 'all' (every message), the owner's note for the chat, or turn the "
        "binding off or remove it. Name the binding by binding_id or by channel + chat_id "
        "(created if it does not exist); with neither, this conversation's binding. Only on "
        "your owner's request."
    )
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "binding_id": {"type": "string"},
            "channel": {"type": "string"},
            "chat_id": {"type": "string"},
            "chat_title": {"type": "string"},
            "agent": {"type": "string", "description": "The agent id that should answer."},
            "wake_mode": {"enum": ["at", "all"]},
            "note": {"type": "string", "description": "The owner's note for the chat."},
            "enabled": {"type": "boolean"},
            "remove": {"type": "boolean"},
        },
    }

    async def run(self, input: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        try:
            conversation = await self._routing._conversation_of_task(ctx.task_id)
            if self._routing.is_outsider(ctx):
                return text_output(
                    "Not changed: bindings change only in your owner's own conversations, and "
                    "this one carries other people's words. Ask your owner to change it from the "
                    "web or their DM with you.",
                    is_error=True,
                )
            result = await self._routing._change_binding(conversation, input)
        except (KeyError, LookupError, ValueError) as exc:
            return text_output(f"Not changed: {exc}", is_error=True)
        return text_output(json.dumps(result, ensure_ascii=False))

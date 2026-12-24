"""``ask_owner``: an agent asks the owner and carries on.

A call records a Prakta ask carrying the ask card's details (facts, an
editable draft, the quoted message, a 查看变更 action opening a worker diff)
and returns at once; the owner's answer arrives later in the conversation
as a message (``Asks.answer``). noeta's own ``AskUserQuestion`` parks the
whole task until answered, so a group chat would stop replying: its calls
are rewritten to ``ask_owner`` before gating (noeta keeps the call id).

Questions noeta parked anyway (a sub-agent without this extension, or one
parked before the rewrite existed) still come from its pending tree. The
pinned noeta renders only selected labels/typed text of such a resumed
question and discards answer ``notes``, so :meth:`after_tool` appends the
owner's draft (sent as the question's notes) to the result.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar

from noeta import Allow, Extension, Rewrite, ToolOutput, text_output
from noeta.core.types import Text

if TYPE_CHECKING:
    from .facade import Asks

ASK_OWNER_TOOL = "ask_owner"
ASK_USER_TOOL = "AskUserQuestion"
EXTENSION_NAME = "asks"

_HEADER_MAX = 12
_DEFAULT_HEADER = "问题"


def input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": (
                    "The question for the owner, in one or two short sentences: it is the card's "
                    "headline. Steps and background go into `facts`."
                ),
            },
            "header": {
                "type": "string",
                "maxLength": _HEADER_MAX,
                "default": _DEFAULT_HEADER,
                "description": "A short chip label, at most 12 characters.",
            },
            "options": {
                "type": "array",
                "minItems": 2,
                "maxItems": 4,
                "description": "Not with `fields`: that card can be filled in or skipped.",
                "items": {
                    "type": "object",
                    "properties": {
                        "label": {"type": "string"},
                        "description": {"type": "string"},
                    },
                    "required": ["label", "description"],
                },
            },
            "facts": {
                "type": "array",
                "description": "Context rows shown on the ask card.",
                "items": {
                    "type": "object",
                    "properties": {
                        "label": {"type": "string"},
                        "text": {"type": "string"},
                    },
                    "required": ["label", "text"],
                },
            },
            "draft": {"type": "string", "description": "An editable draft answer."},
            "urgent": {
                "type": "boolean",
                "description": (
                    "The answer cannot wait until morning (an outage, a deadline tonight). At "
                    "night only these reach the owner's phone; everything else waits."
                ),
            },
            "quote": {
                "type": "object",
                "description": "The owner message this question answers.",
                "properties": {
                    "from": {"type": "string"},
                    "text": {"type": "string"},
                },
                "required": ["from", "text"],
            },
            "fields": {
                "type": "object",
                "description": (
                    "Settings and secrets of one plugin the owner should fill in. The card shows "
                    "those fields instead of options; what they type is saved with the plugin, "
                    "and you only hear which are filled in. The way to ask for a key."
                ),
                "properties": {
                    "plugin_id": {"type": "string"},
                    "keys": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"type": "string"},
                        "description": "Their keys, as `plugin show` prints them.",
                    },
                },
                "required": ["plugin_id", "keys"],
            },
            "diff_session": {
                "type": "string",
                "description": "A worker session id; adds a 查看变更 action opening its diff.",
            },
        },
        "required": ["question"],
    }


def from_questions(inp: Any) -> dict[str, Any]:
    """``ask_owner`` input for an ``AskUserQuestion`` call: its questions in
    one text, the first one's header and options."""
    questions = [q for q in (inp or {}).get("questions") or [] if isinstance(q, dict)]
    first = questions[0] if questions else {}
    return {
        "question": "\n\n".join(str(q.get("question") or "") for q in questions),
        "header": str(first.get("header") or _DEFAULT_HEADER),
        "options": [
            {"label": str(o.get("label") or ""), "description": str(o.get("description") or "")}
            for o in first.get("options") or []
            if isinstance(o, dict)
        ],
    }


class AskOwnerTool:
    """The model-facing ``ask_owner`` tool: records the ask and returns."""

    name = ASK_OWNER_TOOL
    description = (
        "Ask the owner a question. It does not wait: the question goes to the owner's list "
        "and this returns at once; the answer arrives later in this conversation as a "
        "message starting with 主人回答了. Carry on meanwhile (in a chat, say you are waiting "
        "for confirmation) and don't ask again. The card can carry facts, an editable draft "
        "answer, the quoted message the question answers, and a 查看变更 action opening a "
        "worker session's diff."
    )
    input_schema: ClassVar[dict[str, Any]] = input_schema()
    read_only = False
    clearable = False

    def __init__(self, asks: Asks) -> None:
        self._asks = asks

    def _fields(self, given: Any) -> dict[str, Any] | None:
        if not isinstance(given, dict):
            return None
        plugin, keys = str(given.get("plugin_id") or ""), given.get("keys")
        wanted = [str(key) for key in keys] if isinstance(keys, list) else []
        return {"plugin_id": plugin, "keys": self._asks.check_fields(plugin, wanted)}

    async def run(self, input: dict[str, Any], ctx: Any) -> ToolOutput:
        diff_session = str(input.get("diff_session") or "")
        try:
            fields = self._fields(input.get("fields"))
            await self._asks.ask_owner(
                task_id=ctx.task_id,
                root_id=getattr(ctx, "root_id", "") or ctx.task_id,
                call_id=ctx.call_id,
                question=str(input.get("question") or ""),
                header=str(input.get("header") or _DEFAULT_HEADER)[:_HEADER_MAX],
                options=[
                    o for o in input.get("options") or [] if isinstance(o, dict) and not fields
                ],
                facts=[f for f in input.get("facts") or [] if isinstance(f, dict)],
                draft=str(input.get("draft") or ""),
                quote=input.get("quote") if isinstance(input.get("quote"), dict) else None,
                extra_actions=[
                    {"label": "查看变更", "open_pane": {"tab": "diff", "session_id": diff_session}}
                ]
                if diff_session
                else [],
                urgent=input.get("urgent") is True,
                fields=fields,
            )
        except (LookupError, ValueError) as exc:
            return text_output(f"Not asked: {exc}", is_error=True)
        return text_output(
            "The question went to the owner. Their answer will arrive in this conversation "
            "later as a message; carry on meanwhile and don't wait for it here."
        )


class AsksExtension(Extension):
    """Offers ``ask_owner`` and turns ``AskUserQuestion`` calls into it."""

    name = EXTENSION_NAME

    def __init__(self, asks: Asks) -> None:
        self._tools = [AskOwnerTool(asks)]

    def tools(self, view: Any) -> list[Any]:
        return list(self._tools)

    async def before_tool(self, view: Any, call: Any) -> Any:
        name = getattr(call, "name", None)
        if name == ASK_USER_TOOL and view.find_tool(ASK_OWNER_TOOL) is not None:
            return Rewrite(name=ASK_OWNER_TOOL, input=from_questions(getattr(call, "input", None)))
        if name == ASK_OWNER_TOOL:
            # Asking the owner must never itself wait for the owner's approval.
            return Allow(approve=True)
        return None

    async def after_tool(self, view: Any, call: Any, output: ToolOutput) -> ToolOutput:
        # The resumed AskUserQuestion result renders only the chosen labels;
        # noeta 1.2.6 drops answer notes in validation, so append the draft.
        if getattr(call, "name", None) != ASK_USER_TOOL or output.park is not None:
            return output
        notes = _answer_notes(view, getattr(call, "id", None))
        if not notes:
            return output
        return ToolOutput(
            content=[*output.content, Text(text=f"notes: {notes}")],
            is_error=output.is_error,
            meta=dict(output.meta),
        )


def _answer_notes(view: Any, call_id: str | None) -> str:
    if not call_id:
        return ""
    answer = view.state.answers.get(call_id)
    data = getattr(answer, "data", None)
    if not isinstance(data, dict):
        return ""
    answers = data.get("answers")
    if not isinstance(answers, dict):
        answers = data
    for value in answers.values():
        if not isinstance(value, dict):
            continue
        notes = value.get("notes")
        if isinstance(notes, str) and notes.strip():
            return notes
    return ""

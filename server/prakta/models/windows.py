"""How many tokens a model takes, as noeta plans for it."""

from __future__ import annotations

from typing import Any

from noeta.core.models import (
    CATALOG,
    UNKNOWN_MODEL_CONTEXT_WINDOW,
    UNKNOWN_MODEL_MAX_OUTPUT_TOKENS,
    ModelSpec,
    register_models,
    resolve_alias,
)

#: What noeta plans for on a model nothing is known of.
ASSUMED_WINDOW = UNKNOWN_MODEL_CONTEXT_WINDOW

#: What noeta's row of a model says of how it is asked, while nothing is known
#: of that: what noeta does for a model without a row. ``real_model_id`` is
#: where it reads the vendor from, whose way of thinking it would then ask for.
#: A summary that ran out of room is written again with twice the room.
_UNKNOWN: dict[str, Any] = {
    "real_model_id": "",
    "default_output_tokens": UNKNOWN_MODEL_MAX_OUTPUT_TOKENS,
    "max_output_tokens": 2 * UNKNOWN_MODEL_MAX_OUTPUT_TOKENS,
    "supports_vision": True,
    "is_reasoning": False,
}
#: The ids by which noeta tells OpenAI's reasoning models, which take their
#: output limit under another name over Chat Completions.
_OPENAI_REASONING = ("o1", "o3", "o4", "gpt-5")
_OPENAI_REASONING_ROW = {"real_model_id": "o1", "is_reasoning": True}

#: The rows added to noeta's list. It takes one per model and never gives it
#: back, but reads it anew for every call.
_added: dict[str, ModelSpec] = {}


def listed_window(model_id: str) -> int:
    """The window noeta's own list gives a model; 0 where it is not in it."""
    spec = CATALOG.get(resolve_alias(model_id))
    return spec.context_window if spec is not None else 0


def plan_for(model_id: str, window: int, api: str) -> None:
    """Have noeta plan for ``window`` tokens on a model its own list does not
    have, which is asked over ``api``; 0 is back to its assumption. Nothing
    else changes about how the model is asked."""
    if listed_window(model_id) or not (window or model_id in _added):
        return
    said = {**_UNKNOWN, "context_window": window or ASSUMED_WINDOW}
    if api == "openai_compat" and model_id.startswith(_OPENAI_REASONING):
        said |= _OPENAI_REASONING_ROW
    row = _added.get(model_id)
    if row is None:
        row = _added[model_id] = ModelSpec(**said)
        register_models({model_id: row})
    for name, value in said.items():
        object.__setattr__(row, name, value)

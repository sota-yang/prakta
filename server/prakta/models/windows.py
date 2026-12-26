"""How many tokens a model takes, as noeta plans for it."""

from __future__ import annotations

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

#: How the ids start by which noeta tells OpenAI's reasoning models, which
#: take their output limit under another name, while it has no row of them.
_OPENAI_REASONING = ("o1", "o3", "o4", "gpt-5")

#: The rows added to noeta's list. It takes one per model and never gives it
#: back, but reads it anew for every call.
_added: dict[str, ModelSpec] = {}


def listed_window(model_id: str) -> int:
    """The window noeta's own list gives a model; 0 where it is not in it."""
    spec = CATALOG.get(resolve_alias(model_id))
    return spec.context_window if spec is not None else 0


def plan_for(model_id: str, window: int) -> None:
    """Have noeta plan for ``window`` tokens on a model its own list does not
    have; 0 is back to its assumption.

    A row also says how a model is asked: its vendor's way of thinking,
    whether it takes pictures, how much it writes. Nothing new is known of
    that, so the row names no vendor (noeta takes it from ``real_model_id``)
    and says what noeta assumes without one."""
    if listed_window(model_id):
        return
    row = _added.get(model_id)
    if row is not None:
        object.__setattr__(row, "context_window", window or ASSUMED_WINDOW)
    elif window:
        reasoning = model_id.startswith(_OPENAI_REASONING)
        row = ModelSpec(
            real_model_id="o1" if reasoning else "",
            context_window=window,
            max_output_tokens=UNKNOWN_MODEL_MAX_OUTPUT_TOKENS,
            is_reasoning=reasoning,
            supports_vision=True,
        )
        register_models({model_id: row})
        _added[model_id] = row

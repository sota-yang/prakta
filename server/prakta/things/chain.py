"""Who a thing passed through, in the order they acted."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .values import Participant, TimelineEntry

OWNER_ACTOR: dict[str, Any] = {"kind": "owner", "id": "owner", "name": "你"}


@dataclass(frozen=True, slots=True)
class Item:
    """A timeline entry of one member session."""

    session_id: str
    entry: TimelineEntry


def iso(at: datetime | None) -> str | None:
    return at.isoformat() if at is not None else None


def chain(participants: Mapping[str, Participant], items: Sequence[Item]) -> list[dict[str, Any]]:
    """Who the thing passed through, consecutive repeats collapsed; an ask
    hands to the owner."""
    actors: list[dict[str, Any]] = []
    for item in items:
        kind = item.entry.entry.get("kind")
        if kind == "ask":
            actor: dict[str, Any] | None = OWNER_ACTOR
        elif kind in ("message", "tool") and not item.entry.extra.get("ask_answer"):
            actor = _actor(item, participants.get(item.session_id))
        else:
            continue
        if actor is not None and (not actors or _who(actors[-1]) != _who(actor)):
            actors.append(actor)
    return actors


def _who(actor: Mapping[str, Any]) -> tuple[Any, Any]:
    return actor.get("kind"), actor.get("id")


def _actor(item: Item, session: Participant | None) -> dict[str, Any] | None:
    speaker = item.entry.entry.get("speaker") or {}
    kind = speaker.get("kind")
    if kind == "owner":
        return OWNER_ACTOR
    if kind == "person":
        return speaker
    if kind == "agent":
        # A Bot in a Worker's session is the one that started it.
        return None if session is not None and session.kind == "worker" else speaker
    return session.actor if session is not None else None

# ruff: noqa: RUF001
"""The words outputs put into a conversation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence


def comments(
    title: str, version: int | None, places: Sequence[Mapping[str, str]], more: str
) -> str:
    """The owner's comments as one message, which they also read back."""
    at = f"「{title}」" + (f"第 {version} 版" if version is not None else "")
    lines = [f"对{at}的意见："]
    for number, place in enumerate(places, 1):
        lines.append(f"{number}. 「{place['place']}」：{place['text'].strip()}")
    if more.strip():
        lines += ["", more.strip()]
    return "\n".join(lines)


def about_comments(
    output_id: str, version: int, name: str, places: Sequence[Mapping[str, str]]
) -> str:
    """What the Bot has to know about them and the owner need not read."""
    parts = [
        f'The comments are on version {version} of the output {output_id} ("{name}"). Get it '
        f"with `prakta output get {output_id} <folder>`, change what they ask for and nothing "
        f"else, and hand the result over with `prakta output add <path> --replaces {output_id}`."
    ]
    paths = [f"{n}: {p['path']}" for n, p in enumerate(places, 1) if p.get("path")]
    if paths:
        parts.append(f"Where the comments point in the page, as CSS paths: {'; '.join(paths)}.")
    return " ".join(parts)


def about_change_comments(session_id: str, project_id: str, branch: str) -> str:
    return (
        f"The comments are on the code changes on branch {branch} of project {project_id}, made "
        f"by the Worker session {session_id}. Pass them on with `prakta worker tell {session_id}`."
    )


def corrected(title: str, output_id: str, version: int) -> str:
    return (
        f'Your owner corrected the output "{title}" ({output_id}) themselves; version {version} '
        "is theirs. Start from it for any further change."
    )


def restored(title: str, output_id: str, old: int, version: int) -> str:
    return (
        f'Your owner went back to version {old} of the output "{title}" ({output_id}); it is '
        f"version {version} now. Start from it for any further change."
    )

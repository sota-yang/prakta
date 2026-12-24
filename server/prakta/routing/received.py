"""Pictures and files that came with chat messages: copies in a folder of the
conversation, named in the message for the Bot to open."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from pathlib import Path

from prakta import config
from prakta_sdk import Channel, InboundFile, InboundMessage

log = logging.getLogger(__name__)

#: For all files of one message. The Bot hears what is said next in the chat
#: only after them, as it may be about them.
FETCH_TIMEOUT = 30.0
#: Files kept of one conversation; the oldest go first, the chat still has them.
KEPT = 200
_NOT_IN_A_NAME = re.compile(r"[\x00-\x1f/\\\[\]]+")
_LINE = re.compile(r"\[received file: [^\]\n]*/[0-9a-f]{8}-(?P<name>[^/\]\n]+)\]")


def before_files(msg: InboundMessage, channel: object, text: str) -> str:
    """:func:`with_files` as it stays when nobody gets round to fetching."""
    if not isinstance(channel, Channel):
        return text
    return "\n".join([text, *(_missed(_name(file)) for file in msg.files)])


async def with_files(conversation_id: str, msg: InboundMessage, channel: object, text: str) -> str:
    """``text`` and a line for each of ``msg.files``: where it is now, or that
    it could not be had."""
    if not msg.files or not isinstance(channel, Channel):
        return text
    folder = config.received_dir() / conversation_id
    lines = [text]
    try:
        async with asyncio.timeout(FETCH_TIMEOUT):
            for file in msg.files:
                lines.append(await _received(folder, msg, channel, file))
    except TimeoutError:
        lines.append("[its other files took too long to fetch]")
    return "\n".join(lines)


async def _received(folder: Path, msg: InboundMessage, channel: Channel, file: InboundFile) -> str:
    name = _name(file)
    path = folder / f"{hashlib.sha256(file.id.encode()).hexdigest()[:8]}-{name}"
    try:
        if not path.exists():
            await asyncio.to_thread(_keep, path, await channel.fetch(msg, file))
    except Exception as exc:  # noqa: BLE001 -- the message matters more than its file
        log.warning("%s: file of %s not fetched: %s", msg.channel, msg.message_id, exc)
        return _missed(name)
    return f"[received file: {path}]"


def _name(file: InboundFile) -> str:
    return _NOT_IN_A_NAME.sub("_", file.name).strip()[-80:] or "file"


def _missed(name: str) -> str:
    return f"[{name} could not be fetched]"


def _keep(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    part = path.with_name(f".{path.name}")
    part.write_bytes(content)
    part.chmod(0o600)
    part.replace(path)
    files = sorted(path.parent.iterdir(), key=lambda p: p.stat().st_mtime)
    for old in files[:-KEPT]:
        old.unlink(missing_ok=True)


def without_places(text: str) -> str:
    """``text`` as its readers know it: a file by its name."""
    return _LINE.sub(lambda line: line["name"], text)

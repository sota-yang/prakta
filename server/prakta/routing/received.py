"""Pictures and files that came with messages, from a chat or pasted in the
shell: copies in a folder of the conversation, named in the message for the Bot
to open."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import threading
import urllib.parse
from pathlib import Path

from prakta import config
from prakta_sdk import Channel, InboundFile, InboundMessage

log = logging.getLogger(__name__)

#: For all files of one message. The Bot hears what is said next in the chat
#: only after them, as it may be about them.
FETCH_TIMEOUT = 30.0
#: Files of its chat kept for one conversation; when one more comes the oldest go,
#: the chat still has them. What the owner pasted is nowhere else, and stays.
KEPT = 200
_PASTED = "pasted-"
_NOT_IN_A_NAME = re.compile(r"[\x00-\x1f/\\\[\]]+")
_LINE = re.compile(
    r"(?P<before>\n?)"
    r"\[received file: (?P<folder>[^\[\]\n]*)/"
    r"(?P<file>(?:pasted-)?[0-9a-f]{8}-(?P<name>[^/\]\n]+))\]"
)

MAX_PICTURE = 20 * 1024 * 1024
#: Where pictures wait that were pasted before their conversation began.
NO_CONVERSATION = "web"
#: What a browser can show and run nothing from; SVG can carry scripts.
_SUFFIXES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
}
_PICTURES = (*_SUFFIXES.values(), ".jpeg")
_keeping = threading.Lock()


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
            await asyncio.to_thread(_drop_oldest, folder)
    except Exception as exc:  # noqa: BLE001 -- the message matters more than its file
        log.warning("%s: file of %s not fetched: %s", msg.channel, msg.message_id, exc)
        return _missed(name)
    return f"[received file: {path}]"


def picture_type(head: bytes) -> str:
    """The media type of a picture by its first 12 bytes, empty for anything else."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return ""


def keep_picture(conversation_id: str, name: str, content: bytes) -> dict[str, str]:
    """Keep a picture the owner sends: its ``name``, the ``url`` it is shown
    from and the ``mention`` a message carries it with. Raises
    :class:`ValueError` when it is no picture."""
    suffix = _SUFFIXES.get(picture_type(content[:12]))
    if suffix is None:
        raise ValueError("只支持 PNG、JPEG、GIF 和 WebP 图片")
    # Bots and Workers go by the ending.
    name = (_clean(Path(name).stem) or "picture") + suffix
    folder = config.received_dir() / (conversation_id or NO_CONVERSATION)
    path = folder / f"{_PASTED}{hashlib.sha256(content).hexdigest()[:8]}-{name}"
    _keep(path, content)
    return {"name": name, "url": _url(path), "mention": f"[received file: {path}]"}


def picture_at(folder: str, file: str) -> tuple[Path, str] | None:
    """A kept picture and its media type; None for any other file."""
    root = config.received_dir().resolve()
    try:
        path = (root / folder / file).resolve()
        if path.parent.parent != root:
            return None
        with path.open("rb") as content:
            kind = picture_type(content.read(12))
    except (OSError, ValueError):
        return None
    return (path, kind) if kind else None


def _url(path: Path) -> str:
    folder, file = (urllib.parse.quote(part, safe="") for part in (path.parent.name, path.name))
    return f"/api/pictures/{folder}/{file}"


def _name(file: InboundFile) -> str:
    return _clean(file.name) or "file"


def _clean(name: str) -> str:
    # A file system counts bytes.
    end = _NOT_IN_A_NAME.sub("_", name).strip()[-80:].encode(errors="ignore")
    return end[-200:].decode(errors="ignore")


def _missed(name: str) -> str:
    return f"[{name} could not be fetched]"


def _keep(path: Path, content: bytes) -> None:
    # The same picture can be on its way twice.
    with _keeping:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        part = path.with_name(f".{path.name}")
        part.write_bytes(content)
        part.chmod(0o600)
        part.replace(path)


def _drop_oldest(folder: Path) -> None:
    with _keeping:
        fetched = (p for p in folder.iterdir() if not p.name.startswith(_PASTED))
        files = sorted(fetched, key=lambda p: p.stat().st_mtime)
        for old in files[:-KEPT]:
            old.unlink(missing_ok=True)


def without_places(text: str) -> str:
    """``text`` as its readers know it: a file by its name."""
    return _LINE.sub(lambda line: line["before"] + line["name"], text)


def with_pictures(text: str) -> tuple[str, list[dict[str, str]]]:
    """``text`` as :func:`without_places`, and apart from it the pictures it
    names: the ``name`` and ``url`` of each."""
    root = config.received_dir()
    pictures: list[dict[str, str]] = []

    def shown(line: re.Match[str]) -> str:
        folder = Path(line["folder"])
        if folder.parent != root or Path(line["file"]).suffix.lower() not in _PICTURES:
            return line["before"] + line["name"]
        pictures.append({"name": line["name"], "url": _url(folder / line["file"])})
        return ""

    rest = _LINE.sub(shown, text)
    return (rest.strip("\n") if pictures else rest), pictures

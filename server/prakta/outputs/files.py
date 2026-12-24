"""Output files on disk, what kind they are, and the signed paths they are
served under."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import mimetypes
import os
import re
import secrets
import shutil
import tarfile
import time
import urllib.parse
import zipfile
from collections.abc import AsyncIterable
from dataclasses import dataclass
from pathlib import Path

#: Largest output, a folder's files together, and the most files in a folder.
MAX_BYTES = 50 * 1024 * 1024
MAX_FILES = 2000
#: A larger text is offered as a file to download.
MAX_TEXT_BYTES = 1024 * 1024
#: How long a signed path works.
SIGNED_SECONDS = 60 * 60

MARKDOWN = (".md", ".markdown", ".mdx")
PAGES = (".html", ".htm", ".xhtml")
IMAGES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg", ".bmp", ".ico")
_UNSAFE_NAME = re.compile(r"[\x00-\x1f/\\]+")
_NUMBER = re.compile(r"[0-9]{1,12}")

#: Put into a page the owner comments on; see the comments in it.
POINT_SCRIPT = (Path(__file__).parent / "point.js").read_text(encoding="utf-8")


class OutputTooLarge(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Stored:
    """One version as it was written."""

    kind: str
    name: str
    entry: str
    size: int


@dataclass(frozen=True, slots=True)
class Served:
    """One file to answer a signed path with."""

    path: Path
    media_type: str
    page: bool


def clean_name(name: str) -> str:
    """A file name without directories or control characters."""
    name = _UNSAFE_NAME.sub(" ", name.replace("\\", "/").rstrip("/").rpartition("/")[2]).strip()
    if name in ("", ".", ".."):
        raise ValueError("the file needs a name")
    return name[-200:]


def kind_of(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in PAGES:
        return "page"
    if suffix in IMAGES:
        return "image"
    if path.stat().st_size > MAX_TEXT_BYTES:
        return "file"
    data = path.read_bytes()
    if b"\x00" in data:
        return "file"
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return "file"
    return "text"


class OutputFiles:
    """``<root>/<output id>/<version>/files`` holds a version as it was handed
    over, ``…/work/<opener>`` what an opener derived from it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        # Paths are short-lived, so they need not outlive the server.
        self._key = secrets.token_bytes(32)

    def folder(self, output_id: str, version: int, part: str = "files") -> Path:
        return self.root / output_id / str(version) / part

    # -- writing -----------------------------------------------------------

    async def receive(
        self, output_id: str, version: int, name: str, data: AsyncIterable[bytes], *, folder: bool
    ) -> Stored:
        """Write a version from an upload; ``folder`` says it is a tar of a
        web page with its files."""
        name = clean_name(name)
        target = self._cleared(output_id, version)
        target.mkdir(parents=True)
        try:
            upload = target.parent / "upload" if folder else target / name
            size = 0
            with upload.open("wb") as out:
                async for chunk in data:
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise OutputTooLarge(f"larger than {MAX_BYTES // 1024 // 1024} MB")
                    out.write(chunk)
            if not folder:
                return Stored(kind_of(upload), name, name, size)
            size = await asyncio.to_thread(_unpack, upload, target)
            upload.unlink()
            if not (target / "index.html").is_file():
                raise ValueError("a folder needs an index.html; hand other files over one by one")
            return Stored("page", name, "index.html", size)
        except BaseException:
            shutil.rmtree(target.parent, ignore_errors=True)
            raise

    def copy(self, output_id: str, version: int, new_version: int) -> None:
        shutil.copytree(self.folder(output_id, version), self._cleared(output_id, new_version))

    def _cleared(self, output_id: str, version: int) -> Path:
        """The folder of a version about to be written. Files there are of one
        that was never recorded: the server stopped in between."""
        target = self.folder(output_id, version)
        shutil.rmtree(target.parent, ignore_errors=True)
        return target

    def remove(self, output_id: str) -> None:
        shutil.rmtree(self.root / output_id, ignore_errors=True)

    def archive(self, output_id: str, version: int) -> Path:
        """A zip of a version's files, made once."""
        path = self.folder(output_id, version, "archive.zip")
        if not path.exists():
            files = self.folder(output_id, version)
            part = path.with_suffix(".part")
            with zipfile.ZipFile(
                part, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False
            ) as archive:
                for file in sorted(files.rglob("*")):
                    if file.is_file():
                        archive.write(file, file.relative_to(files))
            os.replace(part, path)
        return path

    # -- serving -----------------------------------------------------------

    def _signature(self, output_id: str, version: int, expires: int) -> str:
        message = f"{output_id}/{version}/{expires}".encode()
        return hmac.new(self._key, message, hashlib.sha256).hexdigest()[:40]

    def signed(self, output_id: str, version: int, path: str) -> str:
        """The path below ``/files/`` that serves ``path`` of a version, and
        everything next to it, for one to two hours. It stays the same within an
        hour: a page that is open reloads when its address changes."""
        expires = (int(time.time()) // SIGNED_SECONDS + 2) * SIGNED_SECONDS
        signature = self._signature(output_id, version, expires)
        return f"{expires}-{signature}/{output_id}/{version}/{urllib.parse.quote(path)}"

    def serve(self, token: str, output_id: str, version: str, path: str) -> Served | None:
        """The file a signed path names; None when it names none or has
        expired."""
        expires, _, signature = token.partition("-")
        if not _NUMBER.fullmatch(expires) or not _NUMBER.fullmatch(version):
            return None
        wanted = self._signature(output_id, int(version), int(expires))
        if int(expires) < time.time() or not hmac.compare_digest(
            signature.encode(errors="replace"), wanted.encode()
        ):
            return None
        try:
            root = (self.root / output_id / version).resolve()
            file = (root / path).resolve()
            if not file.is_relative_to(root) or path.split("/")[0] not in ("files", "work"):
                return None
            if not file.is_file():
                return None
        except (OSError, ValueError):
            # A name no file can have.
            return None
        page = file.suffix.lower() in PAGES
        media_type = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        return Served(file, media_type, page)


def with_pointer(page: bytes) -> bytes:
    """A page that also reports which element the owner picks."""
    return page + f"\n<script>{POINT_SCRIPT}</script>\n".encode()


def _unpack(archive: Path, target: Path) -> int:
    """Unpack plain files and folders only; returns their size."""
    size = count = 0
    try:
        with tarfile.open(archive) as tar:
            for member in tar:
                if member.isdir():
                    continue
                if not member.isfile():
                    raise ValueError(f"{member.name} is no plain file")
                size += member.size
                count += 1
                if size > MAX_BYTES:
                    raise OutputTooLarge(f"larger than {MAX_BYTES // 1024 // 1024} MB unpacked")
                if count > MAX_FILES:
                    raise OutputTooLarge(f"more than {MAX_FILES} files")
                tar.extract(member, target, filter="data")
    except tarfile.TarError as exc:
        raise ValueError(f"the folder could not be unpacked: {exc}") from None
    return size

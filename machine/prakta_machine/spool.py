"""The on-disk output spool of one run: line records shared by writer and reader.

A record is one byte naming the stream (``o`` stdout, ``e`` stderr), the raw
line bytes and ``\\n``. Line numbers are implicit: the Nth complete record is
line N. The supervisor appends records; the daemon reads them back after any
restart, so this format is the only state the two share besides small JSON
files.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

#: A line longer than this is cut into several records.
MAX_LINE = 64 * 1024 * 1024

STREAM_CODES = {"stdout": b"o", "stderr": b"e"}
_CODE_STREAMS = {ord("o"): "stdout", ord("e"): "stderr"}
_CHUNK = 1024 * 1024


class SpoolWriter:
    """Splits raw stream chunks into line records appended to the spool fd."""

    def __init__(self, fd: int) -> None:
        self._fd = fd
        self._partial: dict[str, bytearray] = {"stdout": bytearray(), "stderr": bytearray()}

    def feed(self, stream: str, data: bytes) -> None:
        buf = self._partial[stream]
        buf += data
        start = 0
        while True:
            end = buf.find(b"\n", start)
            if end < 0:
                break
            self._record(stream, bytes(buf[start:end]))
            start = end + 1
        del buf[:start]
        while len(buf) >= MAX_LINE:
            self._record(stream, bytes(buf[:MAX_LINE]))
            del buf[:MAX_LINE]

    def finish(self, stream: str) -> None:
        """Flush an unterminated last line at end of stream."""
        buf = self._partial[stream]
        if buf:
            self._record(stream, bytes(buf))
            buf.clear()

    def _record(self, stream: str, line: bytes) -> None:
        data = memoryview(STREAM_CODES[stream] + line + b"\n")
        while data:
            written = os.write(self._fd, data)
            data = data[written:]


@dataclass(frozen=True, slots=True)
class SpooledLine:
    no: int
    stream: str
    text: str


class SpoolReader:
    """Indexes complete records of a growing spool file by line number."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._fd: int | None = None
        self._starts: list[int] = []
        self._end = 0  # byte offset just past the last complete record
        self._probe = 0  # bytes past _end already known to hold no newline

    @property
    def count(self) -> int:
        return len(self._starts)

    def refresh(self) -> int:
        """Index records appended since the last call; returns the line count."""
        if self._fd is None:
            try:
                self._fd = os.open(self._path, os.O_RDONLY)
            except FileNotFoundError:
                return 0
        size = os.fstat(self._fd).st_size
        pos = self._end + self._probe
        while pos < size:
            chunk = os.pread(self._fd, min(_CHUNK, size - pos), pos)
            if not chunk:
                break
            index = 0
            while True:
                newline = chunk.find(b"\n", index)
                if newline < 0:
                    break
                self._starts.append(self._end)
                self._end = pos + newline + 1
                index = newline + 1
            pos += len(chunk)
            self._probe = pos - self._end
        return len(self._starts)

    def read(self, first_no: int, max_bytes: int) -> list[SpooledLine]:
        """Lines from ``first_no`` on, stopping past ``max_bytes`` (at least one)."""
        if self._fd is None or first_no > len(self._starts) or first_no < 1:
            return []
        out: list[SpooledLine] = []
        total = 0
        no = first_no
        while no <= len(self._starts) and (not out or total < max_bytes):
            start = self._starts[no - 1]
            end = self._starts[no] if no < len(self._starts) else self._end
            raw = os.pread(self._fd, end - start, start)
            out.append(
                SpooledLine(
                    no, _CODE_STREAMS.get(raw[0], "stdout"), raw[1:-1].decode(errors="replace")
                )
            )
            total += len(raw)
            no += 1
        return out

    def close(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

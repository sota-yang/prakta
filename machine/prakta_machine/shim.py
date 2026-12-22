"""Per-run supervisor: ``python -m prakta_machine.shim <run-dir>``.

The daemon starts one supervisor per run in its own session, so the run
outlives a daemon restart. The supervisor owns the child's pipes:

* stdout/stderr are spooled to ``out.log`` (see :mod:`prakta_machine.spool`);
* ``in.fifo`` carries frames from the daemon — ``d`` + 4-byte length + data
  for stdin bytes, ``c`` + 4 zero bytes to close stdin. The supervisor opens
  the FIFO read-write so a daemon going away is not an end of file;
* ``pid`` holds the child pid (= its process group, the child calls setsid);
* ``exit.json`` is written atomically after the last line is spooled.

Its environment is the daemon's plus the spawn overlay, passed on to the child
unchanged, so secrets in the overlay never touch the disk.
"""

from __future__ import annotations

import contextlib
import json
import os
import selectors
import signal
import subprocess
import sys
import time
from pathlib import Path

from prakta_machine.spool import SpoolWriter

FRAME_DATA = ord("d")
FRAME_CLOSE = ord("c")
#: After the child exits, keep draining output its descendants still write
#: for this long before giving up on the pipes.
DRAIN_AFTER_EXIT = 1.0


def write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)


def exit_status(returncode: int) -> dict:
    if returncode < 0:
        return {"exit_code": 128 - returncode, "signaled": True}
    return {"exit_code": returncode, "signaled": False}


def run(run_dir: Path) -> None:
    meta = json.loads((run_dir / "meta.json").read_text())
    out_fd = os.open(run_dir / "out.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    spool = SpoolWriter(out_fd)
    fifo_fd = os.open(run_dir / "in.fifo", os.O_RDWR | os.O_NONBLOCK) if meta["stdin"] else None
    try:
        child = subprocess.Popen(
            meta["argv"],
            cwd=meta.get("cwd") or None,
            stdin=subprocess.PIPE if fifo_fd is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as exc:
        spool.feed("stderr", f"spawn failed: {exc}\n".encode())
        write_json(run_dir / "exit.json", {"exit_code": 127, "signaled": False})
        return
    write_json(run_dir / "pid.json", {"pid": child.pid})
    assert child.stdout is not None and child.stderr is not None

    selector = selectors.DefaultSelector()
    selector.register(child.stdout, selectors.EVENT_READ, "stdout")
    selector.register(child.stderr, selectors.EVENT_READ, "stderr")
    if fifo_fd is not None:
        selector.register(fifo_fd, selectors.EVENT_READ, "fifo")
    stdin = child.stdin
    if stdin is not None:
        os.set_blocking(stdin.fileno(), False)
    open_streams = 2
    frames = bytearray()
    pending = bytearray()
    close_requested = False
    writing = False
    exited_at: float | None = None
    last_output = time.monotonic()

    def close_stdin() -> None:
        nonlocal stdin, writing
        if stdin is None:
            return
        if writing:
            selector.unregister(stdin)
            writing = False
        with contextlib.suppress(OSError):
            stdin.close()
        stdin = None
        pending.clear()

    while True:
        for key, _mask in selector.select(0.2):
            if key.data in ("stdout", "stderr"):
                chunk = os.read(key.fd, 65536)
                if chunk:
                    spool.feed(key.data, chunk)
                    last_output = time.monotonic()
                else:
                    selector.unregister(key.fileobj)
                    spool.finish(key.data)
                    open_streams -= 1
            elif key.data == "fifo":
                with contextlib.suppress(BlockingIOError):
                    frames += os.read(key.fd, 65536)
                while len(frames) >= 5:
                    size = int.from_bytes(frames[1:5], "big")
                    if len(frames) < 5 + size:
                        break
                    kind, payload = frames[0], bytes(frames[5 : 5 + size])
                    del frames[: 5 + size]
                    if kind == FRAME_DATA and stdin is not None:
                        pending += payload
                    elif kind == FRAME_CLOSE:
                        close_requested = True
        if stdin is not None and pending:
            try:
                written = os.write(stdin.fileno(), pending)
                del pending[:written]
            except BlockingIOError:
                pass
            except OSError:
                close_stdin()
        if stdin is not None:
            if pending and not writing:
                selector.register(stdin, selectors.EVENT_WRITE, "stdin")
                writing = True
            elif not pending and writing:
                selector.unregister(stdin)
                writing = False
            if close_requested and not pending:
                close_stdin()
        if child.poll() is not None:
            now = time.monotonic()
            exited_at = exited_at or now
            if open_streams == 0 or now - max(exited_at, last_output) > DRAIN_AFTER_EXIT:
                break

    spool.finish("stdout")
    spool.finish("stderr")
    os.close(out_fd)
    write_json(run_dir / "exit.json", exit_status(child.returncode))


def main() -> None:
    # The daemon stops runs by signalling the child's group; the supervisor
    # must survive terminal hangups of whoever started the daemon.
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    run(Path(sys.argv[1]))


if __name__ == "__main__":
    main()

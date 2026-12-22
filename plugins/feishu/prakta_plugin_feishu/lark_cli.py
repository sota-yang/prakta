"""Logging the official ``lark-cli`` in as the bot, for the history skill.

The plugin adds a named lark-cli profile with the app's credentials and
never switches the owner's active profile; agents pass ``--profile``.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable

log = logging.getLogger("prakta_plugin_feishu")

#: ``(argv, stdin) -> (exit code, stdout)``; 127 when the program is missing.
Runner = Callable[[list[str], str], Awaitable[tuple[int, str]]]
NOT_FOUND = 127


async def run_command(argv: list[str], stdin: str = "") -> tuple[int, str]:
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        return NOT_FOUND, ""
    out, _ = await process.communicate(stdin.encode())
    return process.returncode or 0, out.decode(errors="replace")


async def ensure_profile(
    profile: str,
    app_id: str,
    app_secret: str,
    *,
    brand: str = "feishu",
    lark_cli: str = "lark-cli",
    run: Runner = run_command,
) -> bool:
    """Add ``profile`` to lark-cli unless it is there. ``False`` when
    lark-cli is missing or refuses (the channel works without it)."""
    code, out = await run([lark_cli, "profile", "list"], "")
    if code == NOT_FOUND:
        log.info("feishu: %s not found; agents cannot read chat history", lark_cli)
        return False
    try:
        names = {p.get("name") for p in json.loads(out)} if code == 0 else set()
    except (ValueError, AttributeError):
        names = set()
    if profile in names:
        return True
    argv = [lark_cli, "profile", "add", "--name", profile, "--app-id", app_id, "--brand", brand]
    code, _ = await run([*argv, "--app-secret-stdin"], app_secret)
    if code != 0:
        log.warning("feishu: adding the lark-cli profile %s failed (exit %s)", profile, code)
        return False
    return True

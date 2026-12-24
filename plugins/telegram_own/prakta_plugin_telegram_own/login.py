"""prakta-telegram-login: log the owner's account in once, interactively.

Writes the Telethon session file into the plugin data dir (or, with
``--string``, prints a session string for the ``TELEGRAM_SESSION`` secret).
Telegram asks for the phone number, the login code and the 2FA password. The
api_id, api_hash and password are taken from the environment when they are
there: ``prakta plugin run telegram_own -- prakta-telegram-login`` passes what
the plugin has.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
from pathlib import Path
from typing import Any

from .channel import SESSION_NAME, default_data_dir, make_client


async def _login(data_dir: Path, api_id: int, api_hash: str, as_string: bool) -> None:
    if as_string:
        from telethon import TelegramClient
        from telethon.sessions import StringSession

        client: Any = TelegramClient(StringSession(), api_id, api_hash)
    else:
        client = make_client(data_dir, api_id, api_hash)
    password = os.environ.get("TELEGRAM_PASSWORD")
    # Prompts on the terminal for what it is not given.
    await client.start(**({"password": password} if password else {}))
    try:
        me = await client.get_me()
        print(f"Logged in as {getattr(me, 'username', None) or getattr(me, 'first_name', '')}.")
        if as_string:
            print(
                "Paste this as the TELEGRAM_SESSION secret (it is your account; keep it private):"
            )
            print(client.session.save())
        else:
            session = data_dir / f"{SESSION_NAME}.session"
            session.chmod(0o600)
            print(f"Session saved to {session}.")
    finally:
        await client.disconnect()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="prakta-telegram-login", description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=None, help="the plugin data dir")
    parser.add_argument("--string", action="store_true", help="print a session string instead")
    args = parser.parse_args(argv)
    api_id = os.environ.get("TELEGRAM_API_ID") or input("api_id (from my.telegram.org): ")
    api_hash = os.environ.get("TELEGRAM_API_HASH") or getpass.getpass("api_hash: ")
    data_dir = args.data_dir or default_data_dir()
    asyncio.run(_login(data_dir, int(api_id), api_hash.strip(), args.string))
    return 0

# ruff: noqa: RUF001
"""Whether the saved session still signs in as the owner."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import prakta_sdk

from .channel import API_HASH_SECRET, API_ID_SECRET, SESSION_NAME, SESSION_SECRET

SECONDS = 10.0


async def check(ctx: prakta_sdk.PluginContext, *, client: Any = None) -> prakta_sdk.Check:
    """Asks Telegram whose session it is."""
    api_id, api_hash, session = [
        (await ctx.secret(key)).strip() for key in (API_ID_SECRET, API_HASH_SECRET, SESSION_SECRET)
    ]
    if not (api_id and api_hash):
        return prakta_sdk.Check(False, "未填写 api_id 和 api_hash")
    if not api_id.isdigit():
        return prakta_sdk.Check(False, "api_id 应该是一串数字")
    file = Path(ctx.data_dir) / f"{SESSION_NAME}.session"
    if not session and not file.exists():
        return prakta_sdk.Check(False, "没有登录：运行 prakta-telegram-login")
    try:
        client = client or _client(file, int(api_id), api_hash, session)
        async with asyncio.timeout(SECONDS):
            await client.connect()
            if not await client.is_user_authorized():
                return prakta_sdk.Check(False, "登录已失效：重新运行 prakta-telegram-login")
            me = await client.get_me()
    except (TimeoutError, OSError):
        return prakta_sdk.Check(False, "无法连接 Telegram：检查网络或代理")
    except Exception as exc:  # noqa: BLE001 - Telethon's errors, and an unreadable session
        ctx.log.warning("telegram_own: the check failed: %s", type(exc).__name__)
        return prakta_sdk.Check(False, "登录信息不可用：重新运行 prakta-telegram-login")
    finally:
        if client is not None:
            await client.disconnect()
    username = getattr(me, "username", None)
    name = f"@{username}" if username else str(getattr(me, "first_name", "") or "")
    return prakta_sdk.Check(True, "已登录", name)


def _client(file: Path, api_id: int, api_hash: str, session: str) -> Any:
    """A client beside the running channel's: on a copy of its session, since
    the file takes one writer, and without its updates."""
    from telethon import TelegramClient
    from telethon.sessions import SQLiteSession, StringSession

    if not session:
        saved = SQLiteSession(str(file))
        session = StringSession.save(saved)
        saved.close()
    return TelegramClient(StringSession(session), api_id, api_hash, receive_updates=False)

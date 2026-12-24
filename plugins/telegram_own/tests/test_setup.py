"""Connecting the Telegram own-account plugin: its check."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import prakta_sdk
from prakta_plugin_telegram_own import check
from prakta_plugin_telegram_own.check import _client

KEYS = {"TELEGRAM_API_ID": "12345", "TELEGRAM_API_HASH": "s3cret"}


class Secrets:
    def __init__(self, values: dict[str, str]) -> None:
        self.values = values

    async def get(self, key: str) -> str:
        return self.values.get(key, "")

    async def require(self, key: str) -> str:
        return self.values[key]


class Client:
    def __init__(self, *, authorized: bool = True, failure: Exception | None = None) -> None:
        self.authorized, self.failure, self.closed = authorized, failure, False

    async def connect(self) -> None:
        if self.failure is not None:
            raise self.failure

    async def is_user_authorized(self) -> bool:
        return self.authorized

    async def get_me(self) -> Any:
        return SimpleNamespace(username="owner", first_name="Owner")

    async def disconnect(self) -> None:
        self.closed = True


def context(folder: Path, **more: str) -> prakta_sdk.PluginContext:
    return prakta_sdk.PluginContext(
        name="telegram_own", secrets=Secrets({**KEYS, **more}), data_dir=str(folder)
    )


async def test_check_names_the_owner(tmp_path: Path) -> None:
    client = Client()
    signed_in = await check(context(tmp_path, TELEGRAM_SESSION="string"), client=client)
    assert signed_in == prakta_sdk.Check(True, "已登录", "@owner") and client.closed


async def test_check_says_how_to_sign_in(tmp_path: Path) -> None:
    empty = prakta_sdk.PluginContext(name="telegram_own", secrets=Secrets({}))
    assert "未填写 api_id" in (await check(empty)).text
    assert "数字" in (await check(context(tmp_path, TELEGRAM_API_ID="abc"))).text
    out = await check(context(tmp_path))
    assert not out.ok and "prakta-telegram-login" in out.text
    assert not list(tmp_path.iterdir())  # looking makes no session file

    (tmp_path / "account.session").write_text("not a session")
    broken = await check(context(tmp_path))
    assert not broken.ok and "重新运行 prakta-telegram-login" in broken.text
    old = await check(context(tmp_path), client=Client(authorized=False))
    assert not old.ok and "登录已失效" in old.text
    offline = await check(context(tmp_path), client=Client(failure=ConnectionError("s3cret")))
    assert not offline.ok and "无法连接" in offline.text and "s3cret" not in offline.text


async def test_the_running_channels_session_file_is_only_read(tmp_path: Path) -> None:
    from telethon.crypto import AuthKey
    from telethon.sessions import SQLiteSession

    file = tmp_path / "account.session"
    saved = SQLiteSession(str(file))
    saved.set_dc(2, "149.154.167.51", 443)
    saved.auth_key = AuthKey(b"k" * 256)
    saved.save()
    client = _client(file, 12345, "hash", "")
    assert client.session.auth_key.key == b"k" * 256
    assert not isinstance(client.session, SQLiteSession)
    saved.close()

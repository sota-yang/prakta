"""Owner token, secrets file, session cookie and the /api guard."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any

import httpx
import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from prakta.auth import Auth, LoginThrottle
from prakta.config import Config
from prakta.db import Database

UNOPENED = Database("postgresql://unused.invalid/none")


@pytest.fixture
def secrets_path(tmp_path: Path) -> Path:
    return tmp_path / "home" / "secrets.json"


@pytest.fixture
async def auth(db: Database, secrets_path: Path) -> Auth:
    auth = Auth(db, secrets_path=secrets_path)
    await auth.initialize()
    return auth


def guarded_app(auth: Auth, *, open_paths: tuple[str, ...] = ()) -> Starlette:
    from starlette.routing import Route

    async def tree(_request: Request) -> JSONResponse:
        return JSONResponse({"tree": True})

    return Starlette(
        routes=[
            *auth.routes(),
            Route("/api/tree", tree, methods=["GET", "POST"]),
            Route("/api/daemon/hello", tree),
        ],
        middleware=[auth.middleware(open_paths=open_paths)],
    )


def client(app: Starlette, base_url: str = "http://prakta") -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base_url)


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


# -- secrets file ------------------------------------------------------------


async def test_first_start_creates_a_0600_secrets_file_and_shows_the_token_once(
    secrets_path: Path,
) -> None:
    auth = Auth(UNOPENED, secrets_path=secrets_path)
    created = await auth.initialize()

    assert created is not None and created.startswith("ptok_")
    assert mode(secrets_path) == 0o600
    assert mode(secrets_path.parent) == 0o700
    assert json.loads(secrets_path.read_text())["owner_token"] == created
    assert await auth.initialize() is None
    assert await Auth(UNOPENED, secrets_path=secrets_path).token() == created
    assert await auth.verify_token(created)
    assert not await auth.verify_token(created + "x")
    assert not await auth.verify_token("")


async def test_token_creates_the_file_when_missing(secrets_path: Path) -> None:
    token = await Auth(UNOPENED, secrets_path=secrets_path).token()
    assert json.loads(secrets_path.read_text())["owner_token"] == token


async def test_a_secrets_file_readable_by_others_is_reset_to_0600(secrets_path: Path) -> None:
    auth = Auth(UNOPENED, secrets_path=secrets_path)
    await auth.initialize()
    os.chmod(secrets_path, 0o644)

    await auth.token()

    assert mode(secrets_path) == 0o600


async def test_writes_keep_mode_0600_and_pick_up_hand_edits(secrets_path: Path) -> None:
    auth = Auth(UNOPENED, secrets_path=secrets_path)
    await auth.initialize()
    data = json.loads(secrets_path.read_text())
    data["owner_token"] = "ptok_edited_by_hand"
    secrets_path.write_text(json.dumps(data))

    assert await auth.token() == "ptok_edited_by_hand"
    await auth.set_provider_key("ds", "sk-123456789")
    assert mode(secrets_path) == 0o600
    assert json.loads(secrets_path.read_text())["owner_token"] == "ptok_edited_by_hand"


async def test_plugin_secrets_are_namespaced_and_never_shown(secrets_path: Path) -> None:
    auth = Auth(UNOPENED, secrets_path=secrets_path)
    telegram = auth.plugin_secrets("telegram")
    feishu = auth.plugin_secrets("feishu")

    await telegram.set("bot_token", "123:secret-value")
    await feishu.set("bot_token", "other-secret")

    assert await telegram.get("bot_token") == "123:secret-value"
    assert await feishu.require("bot_token") == "other-secret"
    assert await telegram.get("missing") == ""
    with pytest.raises(KeyError):
        await telegram.require("missing")
    assert await telegram.keys() == ["bot_token"]
    assert "secret-value" not in repr(telegram)
    assert json.loads(secrets_path.read_text())["plugins"] == {
        "telegram": {"bot_token": "123:secret-value"},
        "feishu": {"bot_token": "other-secret"},
    }

    await telegram.delete("bot_token")
    assert await telegram.keys() == []
    assert "telegram" not in json.loads(secrets_path.read_text())["plugins"]
    assert mode(secrets_path) == 0o600


async def test_provider_keys(secrets_path: Path) -> None:
    auth = Auth(UNOPENED, secrets_path=secrets_path)
    assert await auth.provider_key("ds") == ""
    await auth.set_provider_key("ds", "sk-abc")
    assert await auth.provider_key("ds") == "sk-abc"
    await auth.delete_provider_key("ds")
    assert await auth.provider_key("ds") == ""


def test_config_from_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PRAKTA_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("PRAKTA_DATA_DIR", raising=False)
    config = Config.from_env()
    assert config.secrets_path == tmp_path / "home" / "secrets.json"
    assert config.data_dir == tmp_path / "home" / "data"

    monkeypatch.setenv("PRAKTA_DATA_DIR", str(tmp_path / "home"))
    with pytest.raises(ValueError, match="must not be inside the data dir"):
        Config.from_env()


# -- HTTP --------------------------------------------------------------------


async def test_login_sets_a_strict_httponly_cookie_that_opens_the_api(auth: Auth) -> None:
    async with client(guarded_app(auth)) as http:
        assert (await http.get("/api/tree")).status_code == 401

        response = await http.post("/api/auth/login", json={"token": await auth.token()})
        assert response.status_code == 200
        assert response.json() == {"authenticated": True, "owner": auth.owner()}
        cookie = response.headers["set-cookie"]
        assert cookie.startswith("prakta_session=")
        assert "HttpOnly" in cookie
        assert "SameSite=strict" in cookie
        assert "Path=/" in cookie
        assert "Secure" not in cookie

        tree = await http.get("/api/tree")
        assert tree.status_code == 200
        assert tree.json() == {"tree": True}
        assert (await http.get("/api/auth/session")).json()["authenticated"] is True


async def test_the_cookie_stores_only_a_hash(auth: Auth, db: Database) -> None:
    session_id = await auth.login(await auth.token())
    assert session_id is not None
    async with db.transaction() as conn:
        rows = await (await conn.execute("SELECT id_hash FROM prakta.auth_sessions")).fetchall()
    assert len(rows) == 1
    assert session_id not in rows[0][0]


async def test_the_cookie_is_secure_over_https(auth: Auth) -> None:
    async with client(guarded_app(auth), base_url="https://prakta") as http:
        response = await http.post("/api/auth/login", json={"token": await auth.token()})
    assert "Secure" in response.headers["set-cookie"]


async def test_missing_or_invalid_credentials_get_401(auth: Auth) -> None:
    async with client(guarded_app(auth)) as http:
        missing = await http.get("/api/tree")
        assert missing.status_code == 401
        assert missing.json()["error"]["code"] == "unauthorized"

        wrong = await http.post("/api/auth/login", json={"token": "ptok_wrong"})
        assert wrong.status_code == 401
        assert "set-cookie" not in wrong.headers
        assert (await http.post("/api/auth/login", content=b"nope")).status_code == 400

        http.cookies.set("prakta_session", "forged")
        assert (await http.get("/api/tree")).status_code == 401
        http.cookies.clear()
        bad_bearer = await http.get("/api/tree", headers={"Authorization": "Bearer ptok_wrong"})
        assert bad_bearer.status_code == 401
        session = await http.get("/api/auth/session")
        assert session.json() == {"authenticated": False, "owner": None}


async def test_health_and_auth_routes_are_open(auth: Auth) -> None:
    async with client(guarded_app(auth)) as http:
        health = await http.get("/api/health")
        assert health.status_code == 200
        assert health.json() == {"ok": True}
        assert (await http.get("/api/auth/session")).status_code == 200
        assert (await http.post("/api/auth/logout")).status_code == 204
        # Outside /api nothing is guarded (the shell's static files).
        assert (await http.get("/index.html")).status_code == 404


async def test_bearer_token_opens_the_api(auth: Auth) -> None:
    headers = {"Authorization": f"Bearer {await auth.token()}"}
    async with client(guarded_app(auth)) as http:
        assert (await http.get("/api/tree", headers=headers)).status_code == 200
        session = await http.get("/api/auth/session", headers=headers)
        assert session.json()["authenticated"] is True


async def test_cookie_requests_from_another_origin_may_only_read(auth: Auth) -> None:
    async with client(guarded_app(auth)) as http:
        await http.post("/api/auth/login", json={"token": await auth.token()})
        foreign = {"Origin": "http://localhost:8080"}

        refused = await http.post("/api/tree", headers=foreign)
        assert refused.status_code == 403
        assert refused.json()["error"]["code"] == "forbidden"
        assert (await http.get("/api/tree", headers=foreign)).status_code == 200
        assert (
            await http.post("/api/tree", headers={"Origin": "http://prakta"})
        ).status_code == 200
        assert (await http.post("/api/tree")).status_code == 200
        proxied = {"Origin": "https://prakta.example", "X-Forwarded-Host": "prakta.example"}
        assert (await http.post("/api/tree", headers=proxied)).status_code == 200

    bearer = {"Authorization": f"Bearer {await auth.token()}", "Origin": "http://elsewhere"}
    async with client(guarded_app(auth)) as http:
        assert (await http.post("/api/tree", headers=bearer)).status_code == 200


async def test_logout_ends_the_session(auth: Auth) -> None:
    async with client(guarded_app(auth)) as http:
        await http.post("/api/auth/login", json={"token": await auth.token()})
        cookie = http.cookies["prakta_session"]
        response = await http.post("/api/auth/logout")
        assert response.status_code == 204
        assert 'prakta_session=""' in response.headers["set-cookie"]
    assert not await auth.verify_session(cookie)


async def test_rotating_the_token_ends_every_session(auth: Auth) -> None:
    old = await auth.token()
    session_id = await auth.login(old)
    assert session_id is not None

    new = await auth.rotate_token()

    assert new != old
    assert not await auth.verify_token(old)
    assert not await auth.verify_session(session_id)


async def test_extra_open_paths(auth: Auth) -> None:
    async with client(guarded_app(auth, open_paths=("/api/daemon/",))) as http:
        assert (await http.get("/api/daemon/hello")).status_code == 200
        assert (await http.get("/api/tree")).status_code == 401


# -- WebSocket ----------------------------------------------------------------


async def websocket_attempt(auth: Auth, headers: list[tuple[bytes, bytes]]) -> list[Any]:
    """Drive the guard with a WebSocket scope; returns what reached the client."""
    reached: list[Any] = []

    async def inner(scope: Scope, receive: Receive, send: Send) -> None:
        reached.append("app")

    cls, args, kwargs = auth.middleware()
    guard = cls(inner, *args, **kwargs)
    scope = {
        "type": "websocket",
        "path": "/api/live",
        "headers": headers,
        "query_string": b"",
        "extensions": {"websocket.http.response": {}},
    }

    async def receive() -> dict[str, Any]:
        return {"type": "websocket.connect"}

    async def send(message: dict[str, Any]) -> None:
        reached.append(message)

    await guard(scope, receive, send)
    return reached


async def test_websocket_needs_the_cookie(auth: Auth) -> None:
    denied = await websocket_attempt(auth, [])
    assert denied[0]["type"] == "websocket.http.response.start"
    assert denied[0]["status"] == 401

    bearer = [(b"authorization", f"Bearer {await auth.token()}".encode())]
    assert (await websocket_attempt(auth, bearer))[0]["status"] == 401

    session_id = await auth.login(await auth.token())
    cookie = [(b"host", b"prakta"), (b"cookie", f"prakta_session={session_id}".encode())]
    assert await websocket_attempt(auth, cookie) == ["app"]
    same = [*cookie, (b"origin", b"http://prakta")]
    assert await websocket_attempt(auth, same) == ["app"]
    foreign = [*cookie, (b"origin", b"http://localhost:8080")]
    assert (await websocket_attempt(auth, foreign))[0]["status"] == 401


def test_dot_segments_never_match_an_open_prefix(auth: Auth) -> None:
    guard = auth.middleware().cls(Starlette(), auth=auth)  # type: ignore[call-arg]
    assert not guard.guarded("/api/auth/login")
    assert guard.guarded("/api/auth/../tree")
    assert guard.guarded("/api/auth/./../tree")
    assert guard.guarded("/api/tree")


def test_login_throttle_windows_failures() -> None:
    throttle = LoginThrottle(max_failures=3, window=100)
    for t in (0.0, 1.0, 2.0):
        assert throttle.allowed("ip", now=t)
        throttle.failure("ip", now=t)
    assert not throttle.allowed("ip", now=3.0)
    # Old failures fall out of the sliding window.
    assert throttle.allowed("ip", now=101.0)
    throttle.failure("ip", now=101.0)
    # A successful login clears the counter.
    throttle.success("other")
    assert throttle.allowed("other", now=102.0)

"""The output routes, the signed paths and the `prakta output` verbs against
a real server."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.server.api.test_control_cli_http import _run_cli, _serve
from tests.spec.contract import assert_matches

pytestmark = pytest.mark.asyncio


async def test_an_output_over_the_api(world: dict[str, Any]) -> None:
    http = world["http"]
    await world["container"].routing.owner_dm("main")
    where = "/api/sessions/dm-main/outputs"
    made = await http.post(where, params={"name": "a.md", "title": "A"}, content=b"one")
    assert made.status_code == 201, made.text
    assert_matches("addOutput", 201, made.json())
    output = f"/api/outputs/{made.json()['id']}"
    assert_matches("listOutputs", 200, (await http.get(where)).json())

    corrected = await http.post(f"{output}/versions", json={"text": "two", "base": 1})
    assert corrected.status_code == 201, corrected.text
    assert_matches("addOutputVersion", 201, corrected.json())
    late = await http.post(f"{output}/versions", json={"text": "three", "base": 1})
    assert late.status_code == 409
    back = await http.post(f"{output}/versions", json={"restore": 1})
    assert (back.status_code, back.json()["version"]) == (201, 3)
    detail = await http.get(output)
    assert_matches("getOutput", 200, detail.json())
    renamed = await http.patch(output, json={"title": "B"})
    assert_matches("updateOutput", 200, renamed.json())
    sent = await http.post(
        f"{output}/comments", json={"comments": [{"place": "one", "text": "longer"}]}
    )
    assert sent.status_code == 200, sent.text
    assert_matches("commentOutput", 200, sent.json())
    saved = await http.get(f"{output}/download", params={"version": 2})
    assert (saved.content, "a.md" in saved.headers["content-disposition"]) == (b"two", True)

    for response, status in (
        (await http.post(where, content=b"x"), 422),
        (await http.post(where, params={"name": "a", "replaces": "o-none"}, content=b"x"), 404),
        (await http.post("/api/sessions/nope/outputs", params={"name": "a"}, content=b"x"), 404),
        (await http.get("/api/sessions/nope/outputs"), 404),
        (await http.get("/api/outputs/o-none"), 404),
        (await http.get(f"{output}/opened"), 404),
        (await http.get(f"{output}/download", params={"version": "x"}), 422),
        (await http.post(f"{output}/versions", json={"text": "x"}), 422),
        (await http.post(f"{output}/comments", json={"comments": [{"place": "x"}]}), 422),
        (await http.post(f"{output}/comments", json={"comments": "x"}), 422),
        (await http.patch(output, json={"title": " "}), 422),
    ):
        assert response.status_code == status, response.text
    gone = await http.delete(output)
    assert gone.status_code == 204
    assert (await http.get(output)).status_code == 404


async def test_a_page_is_served_apart_from_the_shell(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    container = world["container"]
    await container.routing.owner_dm("main")
    made = await world["http"].post(
        "/api/sessions/dm-main/outputs", params={"name": "a.html"}, content=b"<h1>hi</h1>"
    )
    detail = (await world["http"].get(f"/api/outputs/{made.json()['id']}")).json()
    url = detail["versions"][0]["url"]
    server, serving = await _serve(container, monkeypatch)
    try:
        base = f"http://127.0.0.1:{server.config.port}"
        async with httpx.AsyncClient(base_url=base, trust_env=False) as stranger:
            page = await stranger.get(url)
            assert (page.status_code, page.content) == (200, b"<h1>hi</h1>")
            assert page.headers["content-type"].startswith("text/html")
            policy = page.headers["content-security-policy"]
            assert policy.startswith("sandbox ") and "allow-same-origin" not in policy
            assert "frame-ancestors 'self'" in policy
            assert page.headers["x-frame-options"] == "SAMEORIGIN"
            assert page.headers["referrer-policy"] == "no-referrer"
            assert "set-cookie" not in page.headers
            commented = await stranger.get(url, params={"comment": ""})
            assert commented.text.startswith("<h1>hi</h1>") and "postMessage" in commented.text
            assert commented.headers["content-security-policy"] == policy
            assert (await stranger.get(url.replace("a.html", "b.html"))).status_code == 404
            assert (await stranger.get(url.replace("/files/", "/files/1", 1))).status_code == 404
            assert (await stranger.get(f"/api/outputs/{detail['id']}")).status_code == 401
    finally:
        server.should_exit = True
        await serving


async def test_output_verbs(
    world: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    container = world["container"]
    await container.routing.owner_dm("main")
    monkeypatch.setenv("PRAKTA_CONVERSATION_ID", "dm-main")
    site = tmp_path / "site"
    (site / "img").mkdir(parents=True)
    (site / "index.html").write_text("<img src=img/a.png>")
    (site / "img" / "a.png").write_bytes(b"png")
    note = tmp_path / "note.md"
    note.write_text("one")
    server, serving = await _serve(container, monkeypatch)
    try:
        code, out, err = await _run_cli(
            capsys, "output", "add", str(note), "--title", "Note", "--json"
        )
        assert code == 0, err
        output_id = json.loads(out)["id"]
        note.write_text("two")
        code, out, err = await _run_cli(capsys, "output", "add", str(note), "--replaces", output_id)
        assert code == 0 and f"{output_id}  v2" in out, err
        code, out, err = await _run_cli(capsys, "output", "add", str(site))
        assert code == 0 and "page" in out, err
        page_id = out.split()[2]

        code, out, err = await _run_cli(capsys, "output", "list")
        assert code == 0 and [page_id, output_id] == [x.split()[0] for x in out.splitlines()], err
        code, out, err = await _run_cli(capsys, "output", "show", output_id)
        assert code == 0 and "Note" in out and "agent main" in out, err
        saved = tmp_path / "saved"
        code, out, err = await _run_cli(
            capsys, "output", "get", output_id, str(saved), "--version", "1"
        )
        assert code == 0 and (saved / "note.md").read_text() == "one", err
        code, out, err = await _run_cli(capsys, "output", "get", page_id, str(saved / "site"))
        assert code == 0 and (saved / "site" / "img" / "a.png").read_bytes() == b"png", err

        for wrong in (
            ("add", str(tmp_path / "none.md")),
            ("add", str(tmp_path / "saved")),
            ("get", output_id, str(saved), "--version", "9"),
        ):
            code, _, err = await _run_cli(capsys, "output", *wrong)
            assert code == 1 and err.startswith("prakta: "), wrong
        monkeypatch.delenv("PRAKTA_CONVERSATION_ID")
        code, _, err = await _run_cli(capsys, "output", "list")
        assert code == 1 and "--conversation" in err
    finally:
        server.should_exit = True
        await serving

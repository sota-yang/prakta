"""Writing a plugin: checking and trying a folder, and the server picking it up."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from prakta.cli import main
from prakta.plugins import Plugins

NOTES = """\
import prakta_sdk


async def notes(ctx, target):
    return prakta_sdk.Rows(rows=(prakta_sdk.Row(text=ctx.settings["heading"]),))


async def add(ctx, input):
    await ctx.emit("added", key=input["text"], text="A note was added")
    return "wrote " + input["text"]


async def broken(ctx, target):
    return prakta_sdk.Rows(rows=(prakta_sdk.Row(text=3),))


async def blank(ctx, target):
    return prakta_sdk.Number(None)


async def lost(ctx, target):
    return prakta_sdk.Markdown(text="", actions=(prakta_sdk.Button("remove"),))


async def with_key(ctx, target):
    return prakta_sdk.Markdown(text=await ctx.secrets.require("NOTES_KEY"))
"""


def _notes(write_plugin: Any, root: Path, view: Any) -> Path:
    return write_plugin(
        root,
        "notes",
        manifest={
            "settings": [
                {"key": "heading", "title": "Heading", "type": "string", "default": "Notes"}
            ],
            "secrets": [{"key": "NOTES_KEY", "title": "Key"}],
            "actions": [
                {
                    "name": "add",
                    "title": "Add",
                    "run": "notes_parts:add",
                    "input": [{"key": "text", "title": "Text", "type": "text", "required": True}],
                }
            ],
            "events": [{"name": "added", "title": "A note was added"}],
            "views": [
                view("notes", "notes_parts:notes", "page"),
                view("broken", "notes_parts:broken", "page"),
                view("blank", "notes_parts:blank", "page"),
                view("lost", "notes_parts:lost", "page"),
                view("with_key", "notes_parts:with_key", "page"),
            ],
        },
        modules={"notes_parts": NOTES},
    )


def test_a_folder_is_checked_and_its_parts_tried(
    write_plugin: Any, view: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = str(_notes(write_plugin, tmp_path, view))

    main(["plugin", "check", folder])
    assert capsys.readouterr().out.startswith("ok")

    main(["plugin", "try", folder, "view", "notes", "--settings", '{"heading": "Mine"}'])
    assert json.loads(capsys.readouterr().out)["rows"][0]["text"] == "Mine"

    main(["plugin", "try", folder, "action", "add", "--input", '{"text": "milk"}'])
    out = capsys.readouterr().out
    assert "reported added (milk): A note was added" in out and "wrote milk" in out


def test_a_new_plugin_starts_out_working(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PRAKTA_DATA_DIR", str(tmp_path))
    main(["plugin", "new", "week-notes", "--title", 'Notes of "the week"'])
    folder = capsys.readouterr().out.strip()
    assert folder == str(tmp_path / "plugins" / "week-notes")
    main(["plugin", "check", folder])
    main(["plugin", "try", folder, "view", "latest"])
    main(["plugin", "try", folder, "action", "add", "--input", '{"text": "milk"}'])
    assert "reported added (1): 记了：milk" in capsys.readouterr().out  # noqa: RUF001

    for name, says in (("week-notes", "is already there"), ("Week Notes", "lower case")):
        with pytest.raises(SystemExit):
            main(["plugin", "new", name])
        assert says in capsys.readouterr().err


@pytest.mark.parametrize(
    ("argv", "says"),
    [
        (["action", "add"], "text: is required"),
        (["view", "broken"], "rows/0/text"),
        (["view", "blank"], "value: None is not of type 'number'"),
        (["view", "lost"], "declares no action 'remove'"),
        (["view", "with_key"], "once the owner has filled it in"),
        (["view", "nothing"], "declares no view 'nothing'"),
    ],
)
def test_trying_says_what_is_wrong(
    write_plugin: Any,
    view: Any,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    says: str,
) -> None:
    folder = str(_notes(write_plugin, tmp_path, view))
    with pytest.raises(SystemExit):
        main(["plugin", "try", folder, *argv])
    assert says in capsys.readouterr().err


def test_checking_names_what_keeps_a_folder_from_loading(
    write_plugin: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = write_plugin(tmp_path, "typo", modules={"typo_view": "import no_such_module\n"})
    old = write_plugin(tmp_path, "old", manifest={"api": 1})
    (tmp_path / "empty").mkdir()
    for folder, says in (
        (broken, "no_such_module"),
        (old, "plugin API 1"),
        (tmp_path / "empty", "no .noeta-plugin/plugin.json"),
        (tmp_path / "missing", "is not a plugin folder"),
    ):
        with pytest.raises(SystemExit):
            main(["plugin", "check", str(folder)])
        assert says in capsys.readouterr().err


async def test_a_new_folder_waits_for_the_owner_and_a_changed_one_is_loaded_afresh(
    write_plugin: Any, view: Any, make_plugins: Any, data_dir: Path
) -> None:
    plugins: Plugins = make_plugins()
    await plugins.start()
    changes: list[int] = []

    async def changed() -> None:
        changes.append(1)

    plugins.on_change(changed)
    root = data_dir / "plugins"
    folder = write_plugin(root, "notes", manifest={"enabled_by_default": True})

    item = await plugins.reread("notes")
    assert item["enabled"] is False and item["loaded"] is False and changes == [1]
    assert item["manifest"]["name"] == "notes" and item["path"] == str(folder)

    await plugins.enable("notes")
    write_plugin(root, "notes", manifest={"views": [view("later", "notes_view:hello", "page")]})
    await plugins.reread("notes")
    assert [v["id"] for v in await plugins.views()] == ["notes.later"]

    with pytest.raises(KeyError):
        await plugins.reread("nothing_there")

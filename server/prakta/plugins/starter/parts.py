# ruff: noqa: RUF001
"""A view, an action and an event. Replace the file kept here with the
service this plugin is for; ``httpx`` is there for its API."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import prakta_sdk


def _path(ctx: prakta_sdk.PluginContext) -> Path:
    return Path(ctx.data_dir) / "lines.json"


def _lines(ctx: prakta_sdk.PluginContext) -> list[str]:
    path = _path(ctx)
    return json.loads(path.read_text("utf-8")) if path.exists() else []


async def latest(ctx: prakta_sdk.PluginContext, target: prakta_sdk.ViewTarget) -> prakta_sdk.Shape:
    limit = int(ctx.settings["limit"])
    return prakta_sdk.Rows(
        rows=tuple(prakta_sdk.Row(text=line) for line in reversed(_lines(ctx)[-limit:])),
        actions=(prakta_sdk.Button("add"),),
    )


async def add(ctx: prakta_sdk.PluginContext, input: dict[str, Any]) -> str:
    lines = [*_lines(ctx), input["text"]]
    _path(ctx).write_text(json.dumps(lines, ensure_ascii=False), "utf-8")
    await ctx.emit("added", key=str(len(lines)), text=f"记了：{input['text']}")
    return f"记下了，现在有 {len(lines)} 条。"

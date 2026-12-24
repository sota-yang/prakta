"""A plugin nothing in Prakta knows of: what the shell shows of it comes from
its manifest alone."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import prakta_sdk


def _titles(ctx: prakta_sdk.PluginContext) -> list[str]:
    path = Path(ctx.data_dir) / "titles.json"
    return json.loads(path.read_text("utf-8")) if path.exists() else []


async def borrowed(
    ctx: prakta_sdk.PluginContext, target: prakta_sdk.ViewTarget
) -> prakta_sdk.Shape:
    rows = tuple(prakta_sdk.Row(text=title) for title in _titles(ctx))
    return prakta_sdk.Rows(rows=rows, actions=(prakta_sdk.Button("borrow"),))


async def borrow(ctx: prakta_sdk.PluginContext, input: dict[str, Any]) -> str:
    titles = [*_titles(ctx), input["title"]]
    (Path(ctx.data_dir) / "titles.json").write_text(json.dumps(titles, ensure_ascii=False), "utf-8")
    await ctx.emit(
        "borrowed", key=str(len(titles)), text=input["title"], data={"title": input["title"]}
    )
    return f"记下了 {input['title']}"


async def book(ctx: prakta_sdk.PluginContext, file: prakta_sdk.OpenedFile) -> prakta_sdk.Pages:
    chapters = Path(file.path).read_text("utf-8").splitlines()
    spot = prakta_sdk.Spot(name="整章", x=0, y=0, width=1, height=1)
    (Path(file.work_dir) / "cover.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="160" height="90"/>', "utf-8"
    )
    return prakta_sdk.Pages(
        pages=tuple(prakta_sdk.Page(title=c, image="cover.svg", spots=(spot,)) for c in chapters)
    )

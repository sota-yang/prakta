"""The slides opener: what it reads from a ``.pptx``, and what it makes of
the pictures LibreOffice and poppler draw (both played by scripts here)."""

from __future__ import annotations

import asyncio
import os
import struct
import zipfile
from importlib.metadata import version
from pathlib import Path
from typing import Any, cast

import pytest

import prakta_sdk
from prakta_plugin_slides import check, deck
from prakta_plugin_slides.pptx import read_deck

NS = (
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
)
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WIDE, HIGH = 1000, 500


def place(x: int, y: int, w: int, h: int, tag: str = "a:xfrm", more: str = "") -> str:
    return f'<{tag}><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/>{more}</{tag}>'


def box(text: str, at: str = "", holder: str = "", size: int = 0) -> str:
    run = f'<a:rPr sz="{size}"/>' if size else ""
    lines = "".join(f"<a:p><a:r>{run}<a:t>{t}</a:t></a:r></a:p>" for t in text.split("\n"))
    return (
        f"<p:sp><p:nvSpPr><p:nvPr>{holder}</p:nvPr></p:nvSpPr>"
        f"<p:spPr>{at}</p:spPr><p:txBody>{lines}</p:txBody></p:sp>"
    )


def tree(*shapes: str) -> str:
    return f"<p:cSld><p:spTree>{''.join(shapes)}</p:spTree></p:cSld>"


def rels(**targets: tuple[str, str]) -> str:
    items = "".join(
        f'<Relationship Id="{i}" Type="{REL}/{kind}" Target="{target}"/>'
        for i, (kind, target) in targets.items()
    )
    ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    return f'<Relationships xmlns="{ns}">{items}</Relationships>'


TITLE = '<p:ph type="title"/>'
SLIDES = [
    f"<p:sld {NS}>"
    + tree(
        box("第三季度", holder=TITLE),
        box("收入\n涨了两成", at=place(100, 200, 400, 100), size=2400),
        box("", at=place(0, 0, 10, 10)),
        "<p:pic><p:nvPicPr><p:nvPr/></p:nvPicPr><p:spPr>"
        + place(600, 200, 300, 200)
        + "</p:spPr></p:pic>",
        "<p:grpSp><p:grpSpPr>"
        + place(500, 0, 200, 100, more='<a:chOff x="0" y="0"/><a:chExt cx="100" cy="100"/>')
        + "</p:grpSpPr>"
        + box("收入", at=place(50, 0, 50, 50))
        + "</p:grpSp>",
    )
    + "</p:sld>",
    f'<p:sld {NS} show="0">' + tree(box("藏起来的", at=place(0, 0, 100, 100))) + "</p:sld>",
    f"<p:sld {NS}>"
    + tree(
        "<p:graphicFrame>"
        + place(100, 100, 800, 300, tag="p:xfrm")
        + "<a:tbl><a:p><a:r><a:t>价格</a:t></a:r></a:p></a:tbl></p:graphicFrame>"
    )
    + "</p:sld>",
]


@pytest.fixture
def pptx(tmp_path: Path) -> Path:
    path = tmp_path / "deck.pptx"
    ids = "".join(f'<p:sldId id="{i}" r:id="s{i}"/>' for i in range(len(SLIDES)))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "ppt/presentation.xml",
            f"<p:presentation {NS}><p:sldIdLst>{ids}</p:sldIdLst>"
            f'<p:sldSz cx="{WIDE}" cy="{HIGH}"/></p:presentation>',
        )
        z.writestr(
            "ppt/_rels/presentation.xml.rels",
            rels(**{f"s{i}": ("slide", f"slides/slide{i}.xml") for i in range(len(SLIDES))}),
        )
        for i, slide in enumerate(SLIDES):
            z.writestr(f"ppt/slides/slide{i}.xml", slide)
            z.writestr(
                f"ppt/slides/_rels/slide{i}.xml.rels",
                rels(l=("slideLayout", "../slideLayouts/slideLayout1.xml")),
            )
        z.writestr(
            "ppt/slideLayouts/slideLayout1.xml",
            f"<p:sldLayout {NS}>"
            + tree(box("", at=place(50, 25, 900, 75), holder=TITLE))
            + "</p:sldLayout>",
        )
    return path


def programs(folder: Path, **scripts: str) -> str:
    folder.mkdir()
    for name, script in scripts.items():
        (folder / name).write_text(f"#!/bin/sh\n{script}\n")
        (folder / name).chmod(0o755)
    return f"{folder}{os.pathsep}/usr/bin{os.pathsep}/bin"


def png(width: int, height: int) -> str:
    head = b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", width, height)
    return "".join(f"\\{byte:03o}" for byte in head)


def opened(path: Path, work: Path) -> prakta_sdk.OpenedFile:
    work.mkdir(exist_ok=True)
    return prakta_sdk.OpenedFile(path=str(path), name=path.name, work_dir=str(work))


CTX = cast(Any, None)


def test_the_places_on_a_slide_have_names(pptx: Path) -> None:
    read = read_deck(pptx)

    assert read.ratio == 2
    first, last = read.pages
    assert (first.title, last.title) == ("第三季度", "")
    assert [s.name for s in first.spots] == ["标题", "收入", "图片", "收入 2"]
    title, text, _, grouped = first.spots
    assert (title.x, title.y, title.width, title.height) == (0.05, 0.05, 0.9, 0.15)
    assert text.text == "收入\n涨了两成"
    assert (grouped.x, grouped.y, grouped.width, grouped.height) == (0.6, 0, 0.1, 0.1)
    assert [(s.name, s.text) for s in last.spots] == [("表格", "价格")]


async def test_a_deck_is_drawn_once(
    pptx: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SECRET", "s")
    path = programs(
        tmp_path / "bin",
        soffice='test -z "$SECRET" && echo x >> "$(dirname "$0")/runs" && : > deck.pdf',
        pdftoppm=f"for n in 1 2; do printf '{png(800, 400)}' > page-$n.png; done",
    )
    monkeypatch.setenv("PATH", path)
    file = opened(pptx, tmp_path / "work")

    shown = await deck(CTX, file)
    again = await deck(CTX, file)

    assert again == shown
    assert (tmp_path / "bin" / "runs").read_text() == "x\n"
    assert shown.ratio == 2
    assert [p.image for p in shown.pages] == ["page-1.png", "page-2.png"]
    assert all((tmp_path / "work" / p.image).is_file() for p in shown.pages)
    assert [s.name for s in shown.pages[1].spots] == ["表格"]


async def test_a_pdf_takes_comments_on_whole_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "PATH", programs(tmp_path / "bin", pdftoppm=f"printf '{png(400, 800)}' > page-1.png")
    )
    (tmp_path / "a.pdf").write_bytes(b"%PDF-")
    shown = await deck(CTX, opened(tmp_path / "a.pdf", tmp_path / "work"))
    assert shown.ratio == 0.5
    assert [s.name for s in shown.pages[0].spots] == ["整页"]


async def test_without_the_programs(
    pptx: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    shown = await deck(CTX, opened(pptx, tmp_path / "work"))
    assert [p.image for p in shown.pages] == ["", ""]
    assert shown.pages[0].spots[1].size > 0
    assert "LibreOffice" in shown.note

    (tmp_path / "a.pdf").write_bytes(b"%PDF-")
    with pytest.raises(RuntimeError, match="LibreOffice"):
        await deck(CTX, opened(tmp_path / "a.pdf", tmp_path / "work"))


async def test_a_conversion_nobody_waits_for_is_ended(
    pptx: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = tmp_path / "started"
    path = programs(tmp_path / "bin", soffice=f"echo $$ > {started}; sleep 60", pdftoppm=":")
    monkeypatch.setenv("PATH", path)
    opening = asyncio.create_task(deck(CTX, opened(pptx, tmp_path / "work")))
    while not (started.exists() and started.read_text().strip()):
        await asyncio.sleep(0.01)
    opening.cancel()
    with pytest.raises(asyncio.CancelledError):
        await opening
    with pytest.raises(ProcessLookupError):
        os.kill(int(started.read_text()), 0)


def test_the_manifest_has_the_package_version() -> None:
    import json

    manifest = Path(__file__).parents[1] / ".noeta-plugin" / "plugin.json"
    assert json.loads(manifest.read_text())["version"] == version("prakta-plugin-slides")


async def test_check_says_which_program_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    context = prakta_sdk.PluginContext(name="slides")
    without = await check(context)
    assert without.ok and "LibreOffice 和 poppler" in without.text and "PDF" in without.text
    for program in ("pdftoppm", "soffice"):
        (tmp_path / program).write_text("#!/bin/sh\n")
        (tmp_path / program).chmod(0o755)
        without = await check(context)
        assert without.ok and "poppler" not in without.text
    assert without.text == ""

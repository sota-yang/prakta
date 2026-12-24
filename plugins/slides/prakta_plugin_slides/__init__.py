# ruff: noqa: RUF001
"""Opens decks and PDF files as pages.

LibreOffice and poppler, when the server has them, make a picture of every
page. Where things stand on a slide is read from the file itself, so that a
comment can point at them; without the two programs a ``.pptx`` is drawn from
those places alone.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import signal
import tempfile
from collections.abc import Sequence
from pathlib import Path

import prakta_sdk

from .pptx import Deck, read_deck

#: Pages after this one are not shown.
MAX_PAGES = 100
#: Where the pages of an opened file are written down, beside their pictures.
DONE = "pages.json"
WHOLE = prakta_sdk.Spot(name="整页", x=0, y=0, width=1, height=1)

#: LibreOffice takes one document at a time per profile, and a lot of memory.
_one_at_a_time = asyncio.Lock()


async def check(ctx: prakta_sdk.PluginContext) -> prakta_sdk.Check:
    """Works in any case; says what stays without a picture."""
    programs = (("soffice", "LibreOffice"), ("pdftoppm", "poppler"))
    lacking = [name for program, name in programs if shutil.which(program) is None]
    if not lacking:
        return prakta_sdk.Check(True)
    lost = "PDF 不能预览，幻灯片" if "poppler" in lacking else "幻灯片"
    return prakta_sdk.Check(True, f"未安装 {' 和 '.join(lacking)}：{lost}只显示文字和位置")


async def deck(ctx: prakta_sdk.PluginContext, file: prakta_sdk.OpenedFile) -> prakta_sdk.Pages:
    path, work = Path(file.path), Path(file.work_dir)
    suffix = Path(file.name).suffix.lower()
    read = await asyncio.to_thread(read_deck, path) if suffix == ".pptx" else None
    async with _one_at_a_time:
        pictures, ratio = _made(work) or await _draw(path, suffix, work)
    if not pictures:
        if read is None:
            raise RuntimeError("未安装 LibreOffice 和 poppler，不能预览这种文件")
        return prakta_sdk.Pages(
            pages=read.pages[:MAX_PAGES],
            ratio=read.ratio,
            note="未安装 LibreOffice 和 poppler，只显示文字和位置",
        )
    return prakta_sdk.Pages(pages=_pages(pictures, read), ratio=ratio, note=_note(len(pictures)))


def _pages(pictures: Sequence[str], read: Deck | None) -> tuple[prakta_sdk.Page, ...]:
    known = read.pages if read is not None and len(read.pages) >= len(pictures) else ()
    return tuple(
        prakta_sdk.Page(
            title=known[i].title if known else "",
            image=name,
            spots=(known[i].spots if known else ()) or (WHOLE,),
        )
        for i, name in enumerate(pictures)
    )


def _note(shown: int) -> str:
    return f"只显示前 {MAX_PAGES} 页" if shown >= MAX_PAGES else ""


def _made(work: Path) -> tuple[list[str], float] | None:
    try:
        done = json.loads((work / DONE).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return done["pictures"], done["ratio"]


async def _draw(path: Path, suffix: str, work: Path) -> tuple[list[str], float]:
    """A picture of every page in ``work``; none when a program is missing."""
    office, poppler = shutil.which("soffice"), shutil.which("pdftoppm")
    if poppler is None or (suffix != ".pdf" and office is None):
        return [], 0
    with tempfile.TemporaryDirectory(prefix="prakta-slides-") as tmp:
        pdf = path
        if suffix != ".pdf":
            # Its own name could be taken for an option.
            source = Path(tmp) / f"deck{suffix}"
            await asyncio.to_thread(shutil.copyfile, path, source)
            await _run(
                tmp,
                str(office),
                f"-env:UserInstallation=file://{tmp}/profile",
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                tmp,
                str(source),
            )
            pdf = Path(tmp) / "deck.pdf"
        await _run(
            tmp,
            poppler,
            "-png",
            "-scale-to-x",
            "1600",
            "-scale-to-y",
            "-1",
            "-l",
            str(MAX_PAGES),
            str(pdf),
            f"{tmp}/page",
        )
        drawn = sorted(
            Path(tmp).glob("page-*.png"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0)
        )
        if not drawn:
            raise RuntimeError("文件没有可显示的页")
        ratio = _ratio(drawn[0])
        pictures = [p.name for p in drawn]
        for picture in drawn:
            await asyncio.to_thread(shutil.move, picture, work / picture.name)
    (work / DONE).write_text(json.dumps({"pictures": pictures, "ratio": ratio}), "utf-8")
    return pictures, ratio


def _ratio(png: Path) -> float:
    with png.open("rb") as f:
        head = f.read(24)
    width, height = int.from_bytes(head[16:20]), int.from_bytes(head[20:24])
    return width / height if height else 16 / 9


async def _run(home: str, *command: str) -> None:
    """Run a program with nothing of the server's in its environment, and end
    it with everything it started when nobody waits for it any more."""
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=home,
        env={"PATH": os.environ.get("PATH", ""), "HOME": home, "LANG": "C.UTF-8"},
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    try:
        _, err = await process.communicate()
    except asyncio.CancelledError:
        os.killpg(process.pid, signal.SIGKILL)
        await process.wait()
        raise
    if process.returncode:
        said = err.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(f"没能转换：{said[-1] if said else process.returncode}")

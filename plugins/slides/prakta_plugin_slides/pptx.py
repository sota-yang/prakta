"""Where things stand on the slides of a ``.pptx``: its text boxes, pictures
and tables with their place, read from the XML inside."""

from __future__ import annotations

import posixpath
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

import prakta_sdk

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
#: A part larger than this is not read.
MAX_PART = 20_000_000
NAME_CHARS = 24
#: The height of a line of text, in its font size.
POINT = 12700

Box = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class Deck:
    """The slides that are shown, in order; hidden ones are left out as
    LibreOffice leaves them out."""

    pages: tuple[prakta_sdk.Page, ...]
    ratio: float


class _Parts:
    def __init__(self, archive: zipfile.ZipFile) -> None:
        self.archive = archive

    def xml(self, name: str) -> ET.Element | None:
        try:
            info = self.archive.getinfo(name)
        except KeyError:
            return None
        if info.file_size > MAX_PART:
            raise ValueError(f"{name} is too large")
        return ET.fromstring(self.archive.read(info))

    def related(self, name: str) -> dict[str, tuple[str, str]]:
        """``id -> (kind, part)`` of what a part refers to."""
        folder, base = posixpath.split(name)
        root = self.xml(f"{folder}/_rels/{base}.rels")
        return {
            rel.get("Id", ""): (
                rel.get("Type", "").rsplit("/", 1)[-1],
                posixpath.normpath(posixpath.join(folder, rel.get("Target", ""))).lstrip("/"),
            )
            for rel in (root if root is not None else ())
        }


def read_deck(path: Path) -> Deck:
    with zipfile.ZipFile(path) as archive:
        parts = _Parts(archive)
        main = "ppt/presentation.xml"
        presentation = parts.xml(main)
        if presentation is None:
            raise ValueError("文件不是有效的 PPTX")
        size = presentation.find(f"{P}sldSz")
        wide = int(size.get("cx", 0)) if size is not None else 0
        high = int(size.get("cy", 0)) if size is not None else 0
        if not (wide and high):
            wide, high = 12192000, 6858000
        related = parts.related(main)
        pages = []
        for entry in presentation.iterfind(f"{P}sldIdLst/{P}sldId"):
            _, name = related.get(entry.get(f"{R}id", ""), ("", ""))
            slide = parts.xml(name) if name else None
            if slide is not None and slide.get("show") != "0":
                pages.append(_page(parts, name, slide, wide, high))
        return Deck(tuple(pages), wide / high)


def _page(parts: _Parts, name: str, slide: ET.Element, wide: int, high: int) -> prakta_sdk.Page:
    inherited = _inherited(parts, name)
    title, spots, used = "", [], {}
    for shape, box in _shapes(slide.find(f"{P}cSld/{P}spTree"), (0, 0, 1, 1)):
        holder = shape.find(f"*/{P}nvPr/{P}ph")
        kind = holder.get("type", "body") if holder is not None else ""
        if box is None and holder is not None:
            box = inherited.get((kind, holder.get("idx", ""))) or inherited.get((kind, ""))
        if box is None or not (box[2] and box[3]):
            continue
        text = _text(shape)
        if kind in ("title", "ctrTitle") and text and not title:
            title = text.splitlines()[0]
        if kind in ("sldNum", "dt", "ftr"):
            continue
        called = _called(shape, kind, text)
        if not called:
            continue
        used[called] = used.get(called, 0) + 1
        left, top = max(0.0, box[0] / wide), max(0.0, box[1] / high)
        spots.append(
            prakta_sdk.Spot(
                name=called if used[called] == 1 else f"{called} {used[called]}",
                x=round(left, 4),
                y=round(top, 4),
                width=round(min(box[2] / wide, 1 - left), 4),
                height=round(min(box[3] / high, 1 - top), 4),
                text=text,
                size=round(_font(shape, kind) * POINT / high, 4),
                bold=kind in ("title", "ctrTitle"),
            )
        )
    return prakta_sdk.Page(title=title, spots=tuple(s for s in spots if s.width and s.height))


def _called(shape: ET.Element, kind: str, text: str) -> str:
    """What the owner would call it; nothing for a mere line or box."""
    if kind in ("title", "ctrTitle"):
        return "标题"
    if shape.tag == f"{P}pic":
        return "图片"
    if shape.tag == f"{P}graphicFrame":
        return "表格" if shape.find(f".//{A}tbl") is not None else "图表"
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    return first if len(first) <= NAME_CHARS else f"{first[: NAME_CHARS - 1]}…"


def _shapes(tree: ET.Element | None, frame: Box) -> Iterator[tuple[ET.Element, Box | None]]:
    """Every shape with its place on the slide; ``frame`` is how the group
    around it moves (``x``, ``y``) and stretches (``width``, ``height``) it."""
    for shape in tree if tree is not None else ():
        if shape.tag == f"{P}grpSp":
            yield from _shapes(shape, _group(shape, frame))
        elif shape.tag in (f"{P}sp", f"{P}pic", f"{P}graphicFrame"):
            place = _place(shape)
            if place is not None:
                x, y, w, h = place
                place = (
                    frame[0] + x * frame[2],
                    frame[1] + y * frame[3],
                    w * frame[2],
                    h * frame[3],
                )
            yield shape, place


def _pair(node: ET.Element | None, first: str, second: str) -> tuple[float, float]:
    return (float(node.get(first, 0)), float(node.get(second, 0))) if node is not None else (0, 0)


def _group(group: ET.Element, outer: Box) -> Box:
    move = group.find(f"{P}grpSpPr/{A}xfrm")
    if move is None:
        return outer
    x, y = _pair(move.find(f"{A}off"), "x", "y")
    w, h = _pair(move.find(f"{A}ext"), "cx", "cy")
    inner_x, inner_y = _pair(move.find(f"{A}chOff"), "x", "y")
    inner_w, inner_h = _pair(move.find(f"{A}chExt"), "cx", "cy")
    by_x, by_y = (w / inner_w if inner_w else 1), (h / inner_h if inner_h else 1)
    return (
        outer[0] + (x - inner_x * by_x) * outer[2],
        outer[1] + (y - inner_y * by_y) * outer[3],
        by_x * outer[2],
        by_y * outer[3],
    )


def _place(shape: ET.Element) -> Box | None:
    move = shape.find(f"{P}spPr/{A}xfrm")
    if move is None:
        move = shape.find(f"{P}xfrm")
    if move is None:
        return None
    return *_pair(move.find(f"{A}off"), "x", "y"), *_pair(move.find(f"{A}ext"), "cx", "cy")


def _inherited(parts: _Parts, name: str) -> dict[tuple[str, str], Box]:
    """The places a slide's placeholders have from its layout and master."""
    out: dict[tuple[str, str], Box] = {}
    for kind in ("slideLayout", "slideMaster"):
        name = next((part for k, part in parts.related(name).values() if k == kind), "")
        root = parts.xml(name) if name else None
        if root is None:
            break
        for shape, box in _shapes(root.find(f"{P}cSld/{P}spTree"), (0, 0, 1, 1)):
            holder = shape.find(f"*/{P}nvPr/{P}ph")
            if holder is not None and box is not None:
                called = holder.get("type", "body")
                out.setdefault((called, holder.get("idx", "")), box)
                out.setdefault((called, ""), box)
    if "title" not in {k for k, _ in out} and ("ctrTitle", "") in out:
        out[("title", "")] = out[("ctrTitle", "")]
    return out


def _text(shape: ET.Element) -> str:
    lines = (
        "".join(t.text or "" for t in paragraph.iter(f"{A}t")) for paragraph in shape.iter(f"{A}p")
    )
    return "\n".join(lines).strip()


def _font(shape: ET.Element, kind: str) -> float:
    """The largest font size it names, in points; else what is usual."""
    sizes = [int(r.get("sz", 0)) for r in shape.iter(f"{A}rPr")]
    return max(sizes, default=0) / 100 or (36 if kind in ("title", "ctrTitle") else 18)

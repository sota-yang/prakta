"""A branch's changes (a Diff against where it was cut from, uncommitted
work and new files included) and its files (a FileTree with what changed
marked), read with git on the branch's machine."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import prakta_sdk

from .diff import parse_diff
from .tree import build_tree, parse_name_status

#: Paths printed as they are (not octal-escaped) and with the usual a/ b/
#: prefixes whatever the machine's git config says.
_GIT = ("-c", "core.quotepath=false")
_DIFF = ("--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/")
#: New files beyond this many are listed without their contents.
MAX_NEW_FILE_PATCHES = 200


def _setting(ctx: Any, key: str, default: Any) -> Any:
    settings = getattr(ctx, "settings", None) or {}
    value = settings.get(key)
    return default if value in (None, "") else value


async def _git(
    target: prakta_sdk.PanelTarget, args: Sequence[str], *, ok: Sequence[int] = (0,)
) -> str:
    if target.machine is None or not target.path:
        raise RuntimeError("the branch has no machine or worktree to read")
    result = await target.machine.git([*_GIT, *args], target.path)
    if result.code not in ok:
        raise RuntimeError(f"git {args[0]} failed: {result.stderr.strip()[:300]}")
    return result.stdout


def _split_z(text: str) -> list[str]:
    return [part for part in text.split("\0") if part]


async def _merge_base(target: prakta_sdk.PanelTarget, base: str) -> str:
    for ref in (base, f"origin/{base}"):
        if target.machine is None:
            break
        result = await target.machine.git([*_GIT, "merge-base", ref, "HEAD"], target.path)
        if result.code == 0 and result.stdout.strip():
            return result.stdout.strip()
    raise RuntimeError(f"the base branch {base!r} is not in this repository")


class ChangesPanel(prakta_sdk.Panel):
    """Everything the branch changed since it left its base: commits,
    uncommitted edits and untracked files."""

    name = "changes"
    title = "改动"
    icon = "diff"
    applies_to = "branch"

    async def data(
        self, ctx: prakta_sdk.PluginContext, target: prakta_sdk.PanelTarget
    ) -> prakta_sdk.Shape:
        base = target.base or str(_setting(ctx, "default_base", "main"))
        max_lines = int(_setting(ctx, "max_patch_lines", 2000))
        since = await _merge_base(target, base)
        files = parse_diff(await _git(target, ["diff", *_DIFF, "-M", since]), max_lines)
        untracked = _split_z(
            await _git(target, ["ls-files", "--others", "--exclude-standard", "-z"])
        )
        for i, path in enumerate(sorted(untracked)):
            if i >= MAX_NEW_FILE_PATCHES:
                files.append(prakta_sdk.DiffFile(path=path))
                continue
            # --no-index exits 1 when the files differ, which they always do here.
            text = await _git(
                target, ["diff", *_DIFF, "--no-index", "--", "/dev/null", path], ok=(0, 1)
            )
            files.extend(parse_diff(text, max_lines) or [prakta_sdk.DiffFile(path=path)])
        return prakta_sdk.Diff(files=tuple(files), base=base, head=target.branch or "HEAD")


class FilesPanel(prakta_sdk.Panel):
    """The worktree's files (tracked and untracked, ignored ones left out),
    with what the branch changed since its base marked new, modified or
    deleted."""

    name = "files"
    title = "文件"
    icon = "doc"
    applies_to = "branch"

    async def data(
        self, ctx: prakta_sdk.PluginContext, target: prakta_sdk.PanelTarget
    ) -> prakta_sdk.Shape:
        tracked = _split_z(await _git(target, ["ls-files", "-z"]))
        untracked = _split_z(
            await _git(target, ["ls-files", "--others", "--exclude-standard", "-z"])
        )
        base = target.base or str(_setting(ctx, "default_base", "main"))
        since = await _merge_base(target, base)
        changed = await _git(target, ["diff", "--name-status", "-z", "-M", since])
        paths: dict[str, str] = dict.fromkeys(tracked, "")
        paths.update(parse_name_status(changed))
        paths.update(dict.fromkeys(untracked, "new"))
        return prakta_sdk.FileTree(root=target.path, nodes=build_tree(paths))


__all__ = ["ChangesPanel", "FilesPanel"]

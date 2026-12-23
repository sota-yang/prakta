"""Plugin markets: a git repo with a Claude-plugin-format ``marketplace.json``
whose entries are pinned to commits (Decision 29).

Fetching runs nothing from the fetched code: git runs without the owner's
configuration and with hooks off, clones never recurse into submodules,
and ``.git`` is not copied into an install.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import manifest as mf

_GIT_URL = re.compile(r"^(https://|ssh://|file://|[\w.-]+@[\w.-]+:)")
_FULL_COMMIT = re.compile(r"^([0-9a-f]{40}|[0-9a-f]{64})$")
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_LISTINGS = (Path(".claude-plugin") / "marketplace.json", Path("marketplace.json"))
_FIELD = "\x1f"


def capability_gives(
    manifest: dict[str, Any], declared: dict[str, Any] | None = None
) -> list[dict[str, str]]:
    """Every declaration the trust prompt must show, including optional
    settings and secrets (``needs`` lists only the required ones).
    ``declared`` supplies runtime-discovered contribution names for entry
    points, whose manifest need not repeat them under ``brings``."""
    brings = manifest.get("brings") if declared is None else declared
    out: list[dict[str, str]] = []
    for kind in (*mf.DECLARED, "events"):
        titles = [str(e.get("title") or e["name"]) for e in mf.entries(manifest, kind)]
        if titles:
            out.append({"what": mf.LABELS[kind], "detail": "、".join(titles)})
    if isinstance(brings, dict):
        for kind, values in brings.items():
            if kind in mf.DECLARED or not isinstance(values, list) or not values:
                continue
            names = []
            for value in values:
                if isinstance(value, dict):
                    names.append(
                        str(value.get("name") or value.get("url") or value.get("command") or "?")
                    )
                else:
                    names.append(str(value).rsplit(":", 1)[-1])
            out.append({"what": mf.LABELS.get(kind, kind), "detail": "、".join(names)})
    for _kind, fields, label in (
        ("settings", mf.setting_fields(manifest), "设置"),
        ("secrets", mf.secret_fields(manifest), "Secret"),
    ):
        if fields:
            names = [str(f.get("title") or f.get("key") or "") for f in fields]
            out.append({"what": label, "detail": "、".join(n for n in names if n)})
    return out


class MarketError(RuntimeError):
    """A market or entry could not be read or fetched; the message says why."""


def check_url(url: str) -> str:
    """Accept git URLs over an encrypted transport, ``file://`` and absolute
    local paths; refuse what could smuggle in a git option or travel in the
    clear (``http://``, ``git://``)."""
    url = url.strip()
    if not url or url.startswith("-"):
        raise MarketError(f"{url!r} is not a git repository URL")
    if _GIT_URL.match(url) or Path(url).is_absolute():
        return url
    raise MarketError(
        f"{url!r} is not a git URL over an encrypted transport "
        "(https://, ssh://, user@host:path, file:// or an absolute path)"
    )


def _env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        LC_ALL="C",
    )
    return env


async def git(*args: str, cwd: Path | None = None, timeout: float = 300) -> str:
    proc = await asyncio.create_subprocess_exec(
        "git",
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "protocol.ext.allow=never",
        *args,
        cwd=cwd,
        env=_env(),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError as exc:
        proc.kill()
        await proc.wait()
        raise MarketError(f"git {args[0]} took longer than {timeout:.0f} s") from exc
    if proc.returncode != 0:
        raise MarketError(f"git {args[0]} failed: {err.decode(errors='replace').strip()}")
    return out.decode("utf-8", errors="replace").strip()


async def _clone(url: str, into: Path, *, branch: str = "") -> None:
    args = ["clone", "--quiet", "--no-checkout"]
    if branch:
        args += ["--branch", branch]
    await git(*args, "--", check_url(url), str(into))


def _inside(root: Path, sub: str) -> Path:
    path = (root / sub).resolve()
    if not path.is_relative_to(root.resolve()):
        raise MarketError(f"{sub!r} is outside the repository")
    return path


@dataclass(frozen=True, slots=True)
class Listing:
    """A market as read at ``commit``: its name and normalized entries."""

    name: str
    commit: str
    entries: list[dict[str, Any]] = field(default_factory=list)


async def read_market(url: str, branch: str) -> Listing:
    """Clone the market at the tip of ``branch`` and normalize its entries.

    A path entry is pinned to the last market commit that touched its
    directory, so an unrelated market commit is not an update; a repository
    entry is pinned to the ``sha`` it lists.
    """
    with tempfile.TemporaryDirectory(prefix="prakta-market-") as tmp:
        repo = Path(tmp) / "market"
        await _clone(url, repo, branch=branch)
        await git("checkout", "--quiet", "--detach", "HEAD", cwd=repo)
        head = await git("rev-parse", "HEAD", cwd=repo)
        listing = next((repo / p for p in _LISTINGS if (repo / p).is_file()), None)
        if listing is None:
            raise MarketError(f"{url} has no .claude-plugin/marketplace.json")
        try:
            data = json.loads(listing.read_text("utf-8"))
        except ValueError as exc:
            raise MarketError(f"{url}: marketplace.json is not JSON: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("plugins"), list):
            raise MarketError(f"{url}: its marketplace.json lists no plugins")
        name = str(data.get("name") or "")
        entries = [
            await _entry(repo, url, data, raw) for raw in data["plugins"] if isinstance(raw, dict)
        ]
        return Listing(name=name, commit=head, entries=entries)


def _relative(data: dict[str, Any], src: str) -> str:
    # A bare name is under metadata.pluginRoot, as in the Claude plugin format.
    root = (data.get("metadata") or {}).get("pluginRoot", ".")
    return src if src.startswith("./") or src == "." or "/" in src else f"{root}/{src}"


def _entry_url(src: dict[str, Any]) -> str:
    kind = src.get("source")
    if kind == "github":
        return f"https://github.com/{src.get('repo')}.git"
    if kind in ("url", "git-subdir"):
        url = str(src.get("url") or "")
        if kind == "git-subdir" and re.fullmatch(r"[\w.-]+/[\w.-]+", url):
            url = f"https://github.com/{url}.git"
        return url
    return ""


async def _entry(repo: Path, market_url: str, data: dict[str, Any], raw: dict[str, Any]) -> dict:
    name = str(raw.get("name") or "")
    listed = raw.get("prakta")
    prakta: dict[str, Any] = listed if isinstance(listed, dict) else {}
    entry: dict[str, Any] = {
        "name": name,
        "description": str(raw.get("description") or ""),
        "version": str(raw.get("version") or ""),
        "url": "",
        "subdir": "",
        "commit": "",
        "manifest": {},
        "error": "",
    }
    if not _NAME.match(name):
        entry["error"] = f"{name!r} is not a usable plugin name"
    src = raw.get("source")
    manifest: dict[str, Any] = {}
    manifest_read = False
    try:
        if isinstance(src, str):
            rel = _relative(data, src)
            path = _inside(repo, rel)
            sub = path.relative_to(repo.resolve()).as_posix()
            entry["url"] = market_url
            entry["subdir"] = "" if sub == "." else sub
            entry["commit"] = await git("log", "-1", "--format=%H", "HEAD", "--", sub, cwd=repo)
            found, _ = mf.read(path)
            manifest = found or {}
            manifest_read = found is not None
            if not entry["commit"]:
                entry["error"] = f"{src!r} is not in the market repository"
        elif isinstance(src, dict):
            entry["url"] = _entry_url(src)
            if src.get("source") == "git-subdir":
                entry["subdir"] = str(src.get("path") or "").strip("/")
            sha = str(src.get("sha") or "").lower()
            entry["commit"] = sha if _FULL_COMMIT.match(sha) else ""
            if not entry["url"]:
                entry["error"] = f"a {src.get('source')!r} source is not supported"
            elif not entry["commit"]:
                ref = f" (its ref {src['ref']!r} can move)" if src.get("ref") else ""
                entry["error"] = f"the entry pins no full commit sha{ref}"
        else:
            entry["error"] = "the entry has no source"
    except MarketError as exc:
        entry["error"] = str(exc)
    # The plugin's own manifest (readable for path entries) wins over the
    # listing; a repository entry describes itself in its "prakta" object.
    described = {**prakta, **manifest}
    entry["manifest"] = described
    for key in ("description", "version"):
        if described.get(key):
            entry[key] = str(described[key])
    if not entry["description"] and isinstance(raw.get("description"), str):
        entry["description"] = raw["description"]
    category = raw.get("category")
    if "kind" not in described and category in mf.PLUGIN_KINDS:
        described = {**described, "kind": category}
    declared = described.get("brings")
    brings: dict[str, Any] = declared if isinstance(declared, dict) else {}
    entry["kind"] = mf.plugin_kind(described, brings)
    entry["icon"] = str(described.get("icon") or "")
    entry["title"] = str(described.get("title") or name)
    entry["brings"] = {k: list(v) for k, v in brings.items() if isinstance(v, list)}
    entry["gives"] = capability_gives(described)
    if not manifest_read:
        entry["gives"].append(
            {
                "what": "清单范围",
                "detail": "Listing metadata only; the full manifest is checked after download",
            }
        )
    entry["needs"] = [
        {"key": f.get("key"), "title": f.get("title"), "kind": "setting"}
        for f in mf.setting_fields(described)
        if f.get("required") and "default" not in f
    ] + [
        {"key": f.get("key"), "title": f.get("title"), "kind": "secret"}
        for f in mf.secret_fields(described)
        if f.get("required")
    ]
    return entry


async def fetch(url: str, commit: str, subdir: str, into: Path) -> None:
    """Copy the plugin directory at ``commit`` into ``into`` (which must not
    exist). Clones without hooks or submodules and copies no ``.git``."""
    if not _FULL_COMMIT.match(commit):
        raise MarketError(f"{commit!r} is not a full commit id")
    with tempfile.TemporaryDirectory(prefix="prakta-plugin-") as tmp:
        repo = Path(tmp) / "repo"
        await _clone(url, repo)
        await git("checkout", "--quiet", "--detach", commit, cwd=repo)
        full = await git("rev-parse", "HEAD", cwd=repo)
        if full != commit:
            raise MarketError(f"{url}@{commit} resolved to {full}")
        source = _inside(repo, subdir or ".")
        if not (source / mf.MANIFEST).is_file():
            raise MarketError(f"{url}@{commit[:7]}/{subdir} has no {mf.MANIFEST}")
        into.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            source, into, symlinks=True, ignore=shutil.ignore_patterns(".git", "__pycache__")
        )


async def changes(url: str, old: str, new: str, subdir: str) -> dict[str, Any]:
    """What changed in the plugin directory between two commits: the commit
    log (newest first) and git's diffstat."""
    with tempfile.TemporaryDirectory(prefix="prakta-update-") as tmp:
        repo = Path(tmp) / "repo"
        await _clone(url, repo)
        where = subdir or "."
        try:
            log = await git("log", f"--format=%H{_FIELD}%s", f"{old}..{new}", "--", where, cwd=repo)
            stat = await git("diff", "--stat", old, new, "--", where, cwd=repo)
        except MarketError:
            # The installed commit is gone from the repository (history rewritten).
            log = await git("log", "-20", f"--format=%H{_FIELD}%s", new, "--", where, cwd=repo)
            stat = ""
    entries = []
    for line in log.splitlines():
        sha, _, subject = line.partition(_FIELD)
        entries.append({"commit": sha, "subject": subject})
    return {"log": entries, "diffstat": stat}

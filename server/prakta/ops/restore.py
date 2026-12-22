"""Restore one backup after explicit confirmation.

The server unit is stopped while the database and data dir are replaced.
``prakta-machine.service`` is deliberately left alone: its workers outlive
daemon and server restarts, and stopping it would kill unrelated runs.
"""

from __future__ import annotations

import os
import shutil
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

from . import postgres, units
from . import upgrade as upgrading
from .backup import DATA, DUMP, MANIFEST, SECRETS, read_json, write_private
from .context import Context
from .runner import OpsError

DEFAULT_TIMEOUT = upgrading.DEFAULT_TIMEOUT


def resolve_source(path: Path) -> Path:
    """The backup directory named directly or through its ``manifest.json``."""
    source = path.expanduser()
    if source.is_file():
        if source.name != MANIFEST:
            raise OpsError(f"{source} is not a backup manifest ({MANIFEST})")
        source = source.parent
    if not source.is_dir():
        raise OpsError(f"backup not found: {path}")
    missing = [name for name in (DUMP, DATA) if not (source / name).is_file()]
    if missing:
        raise OpsError(f"{source} is not a complete backup: missing {', '.join(missing)}")
    return source


def _member_name(name: str, root: str) -> PurePosixPath:
    if not name or "\\" in name or "\x00" in name:
        raise OpsError(f"unsafe path in {DATA}: {name!r}")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part == ".." for part in path.parts):
        raise OpsError(f"unsafe path in {DATA}: {name!r}")
    if not path.parts or path.parts[0] != root:
        raise OpsError(f"{DATA} must contain only {root}/ entries; found {name!r}")
    return path


def validate_archive(archive: Path, data_dir: Path) -> None:
    """Reject entries that escape the data dir or are not plain files/dirs.

    Links are refused rather than resolved: an archive must not use a link
    member to make a later file escape the extraction directory.
    """
    root = data_dir.name
    if not root or root in (".", ".."):
        raise OpsError(f"invalid data directory name: {data_dir}")
    try:
        with tarfile.open(archive, "r:gz") as opened:
            for info in opened.getmembers():
                _member_name(info.name, root)
                if not (info.isdir() or info.isreg()):
                    raise OpsError(
                        f"unsupported entry in {DATA}: {info.name!r} "
                        "(links, devices and FIFOs are not restored)"
                    )
    except (tarfile.TarError, OSError) as exc:
        raise OpsError(f"cannot read {archive}: {exc}") from exc


def _remove(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def _inside(path: Path, data_dir: Path) -> Path | None:
    """``path`` relative to ``data_dir`` when it lies strictly inside it."""
    inner, outer = path.expanduser().resolve(), data_dir.resolve()
    return inner.relative_to(outer) if inner != outer and inner.is_relative_to(outer) else None


def replace_data_dir(archive: Path, data_dir: Path, *, keep: Path | None = None) -> None:
    """Extract into a temporary sibling and swap it into place.

    Nothing is extracted through a pre-existing symlink, and a failed swap
    puts the old data dir back. ``keep`` (a backup directory inside the data
    dir, which backups leave out of the archive) moves across instead of
    being deleted with the old data dir.
    """
    validate_archive(archive, data_dir)
    carry = _inside(keep, data_dir) if keep is not None else None
    parent = data_dir.parent
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    old: Path | None = None
    with tempfile.TemporaryDirectory(prefix=f".{data_dir.name}.restore-", dir=parent) as tmp:
        staging = Path(tmp)
        with tarfile.open(archive, "r:gz") as opened:
            opened.extractall(staging, filter="data")
        extracted = staging / data_dir.name
        if not extracted.is_dir():
            raise OpsError(f"{DATA} does not contain {data_dir.name}/")
        if data_dir.exists() or data_dir.is_symlink():
            old = parent / f".{data_dir.name}.old-{os.getpid()}"
            if old.exists() or old.is_symlink():
                _remove(old)
            os.replace(data_dir, old)
        try:
            os.replace(extracted, data_dir)
        except BaseException:
            if old is not None and not data_dir.exists():
                os.replace(old, data_dir)
            raise
    if old is not None:
        if carry is not None and (old / carry).exists():
            target = data_dir / carry
            if target.exists() or target.is_symlink():
                _remove(target)
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.replace(old / carry, target)
        _remove(old)


def _plan(ctx: Context, source: Path, *, has_secrets: bool, timeout: float) -> None:
    data_dir = ctx.config.data_dir
    ctx.runner.say(f"restore plan for {source}:")
    ctx.runner.say(
        f"  1. stop {units.SERVER_UNIT}; leave {units.MACHINE_UNIT} and its workers running"
    )
    ctx.runner.say(f"  2. restore the database from {source / DUMP}")
    ctx.runner.say(f"  3. replace {data_dir} with the contents of {source / DATA}")
    if _inside(source.parent, data_dir) is not None:
        ctx.runner.say(f"     keeping the backups in {source.parent}")
    if has_secrets:
        ctx.runner.say(
            f"  4. restore {source / SECRETS} to {ctx.config.secrets_path} with mode 0600"
        )
    else:
        ctx.runner.say(
            f"  4. no {SECRETS} in this backup; leave {ctx.config.secrets_path} unchanged"
        )
    ctx.runner.say(f"  5. start {units.SERVER_UNIT} and check /api/health for up to {timeout:.0f}s")
    ctx.runner.say("Writes made after this backup was taken are lost.")


async def restore(
    ctx: Context,
    path: Path,
    *,
    yes: bool,
    timeout: float = DEFAULT_TIMEOUT,
) -> Path:
    """Restore the backup at ``path``; without ``yes`` or a dry run, only print
    the plan and refuse. Returns the resolved backup directory."""
    runner = ctx.runner
    source = resolve_source(path)
    validate_archive(source / DATA, ctx.config.data_dir)
    has_secrets = (source / SECRETS).is_file()
    if not yes and not runner.dry_run:
        _plan(ctx, source, has_secrets=has_secrets, timeout=timeout)
        raise OpsError("restore is destructive; re-run with --yes to execute it")

    manifest = read_json(source / MANIFEST)
    if manifest:
        runner.say(
            f"backup taken at {manifest.get('created_at', 'unknown')} "
            f"(server {manifest.get('version', 'unknown')}, "
            f"database {manifest.get('database', 'unknown')})"
        )
    runner.say(
        f"{units.MACHINE_UNIT} is not stopped: daemon restarts can disrupt workers, "
        "and its runs are left alone during restore."
    )
    url = ctx.config.database_url
    container = read_json(ctx.install_record).get("container")
    # Resolve client tooling while the old server is still up.
    tools = await postgres.tools(url, container)
    await runner.run([*ctx.systemctl, "stop", units.SERVER_UNIT])
    await postgres.restore(runner, tools, url, source / DUMP)
    await runner.do(
        f"replace {ctx.config.data_dir} from {source / DATA}",
        lambda: replace_data_dir(source / DATA, ctx.config.data_dir, keep=source.parent),
    )
    if has_secrets:
        text = (source / SECRETS).read_text(encoding="utf-8")
        await runner.do(
            f"restore {ctx.config.secrets_path} with mode 0600",
            lambda: write_private(ctx.config.secrets_path, text),
        )
    else:
        runner.say(f"no {SECRETS} in the backup; leaving {ctx.config.secrets_path} unchanged")

    await runner.run([*ctx.systemctl, "start", units.SERVER_UNIT])
    healthy = runner.dry_run or await ctx.wait_healthy(upgrading.server_url(ctx), timeout)
    if not healthy:
        raise OpsError(
            f"{units.SERVER_UNIT} did not pass /api/health within {timeout:.0f}s after restore; "
            f"see `journalctl --user -u {units.SERVER_UNIT}`"
        )
    runner.say(f"restored {source}")
    return source

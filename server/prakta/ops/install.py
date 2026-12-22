"""``prakta install``: Postgres, the data dir, the secrets file, the systemd user
units and this machine's daemon, each step skipped when already in place."""

from __future__ import annotations

import os
import pwd
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from . import postgres, units
from .backup import read_json, write_json, write_private
from .context import Context
from .runner import OpsError

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 7820
READY_TIMEOUT = 60.0


@dataclass(frozen=True, slots=True)
class InstallOptions:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    #: Start the Postgres container without asking.
    yes: bool = False
    #: Allow installing Postgres with the system package manager (sudo).
    install_postgres: bool = False


async def run(
    ctx: Context, options: InstallOptions, create_token: Callable[[], Awaitable[str | None]]
) -> None:
    runner, config = ctx.runner, ctx.config
    web_changed = await ensure_web_shell(ctx)
    url, container = await ensure_postgres(ctx, options)
    record = {"host": options.host, "port": options.port, "container": container}
    if {key: read_json(ctx.install_record).get(key) for key in record} != record:
        await runner.do(
            f"record the install in {ctx.install_record}",
            lambda: write_json(ctx.install_record, {**read_json(ctx.install_record), **record}),
        )

    saved = read_json(config.secrets_path)
    if saved.get("database_url") != url:

        def save_url() -> None:
            write_json(config.secrets_path, {**read_json(config.secrets_path), "database_url": url})

        await runner.do(f"save the database URL in {config.secrets_path}", save_url)

    if not config.data_dir.is_dir():
        await runner.do(
            f"create {config.data_dir}",
            lambda: config.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True),
        )

    token: str | None = None
    if not saved.get("owner_token"):

        async def make_token() -> None:
            nonlocal token
            token = await create_token()

        await runner.do(f"create the owner token in {config.secrets_path}", make_token)

    environment = units.environment(
        ctx.environ,
        {
            "PRAKTA_HOME": config.home,
            "PRAKTA_DATA_DIR": config.data_dir,
            "PRAKTA_SECRETS_FILE": config.secrets_path,
            "PRAKTA_WORK_DIR": config.work_dir,
        },
    )
    files = {
        ctx.env_path: units.env_file(environment),
        ctx.units_dir / units.SERVER_UNIT: units.server_unit(
            ctx.source.prakta, host=options.host, port=options.port, env_path=ctx.env_path
        ),
        ctx.units_dir / units.BACKUP_SERVICE: units.backup_service(
            ctx.source.prakta, env_path=ctx.env_path
        ),
        ctx.units_dir / units.BACKUP_TIMER: units.backup_timer(),
    }
    changed = [path for path, text in files.items() if not _same(path, text)]
    for path in changed:
        text = files[path]
        if path == ctx.env_path:
            await runner.do(f"write {path}", lambda path=path, text=text: write_private(path, text))
        else:
            await runner.do(
                f"write {path}",
                lambda path=path, text=text: _write_unit(path, text),
                preview=text,
            )

    systemctl = ctx.systemctl
    if changed:
        await runner.run([*systemctl, "daemon-reload"])
    await runner.run([*systemctl, "enable", units.SERVER_UNIT, units.BACKUP_TIMER])
    server_changed = (
        web_changed or ctx.env_path in changed or ctx.units_dir / units.SERVER_UNIT in changed
    )
    await runner.run([*systemctl, "restart" if server_changed else "start", units.SERVER_UNIT])
    await runner.run([*systemctl, "start", units.BACKUP_TIMER])

    server_url = f"http://{_local(options.host)}:{options.port}"
    if not runner.dry_run and not await ctx.wait_healthy(server_url, READY_TIMEOUT):
        raise OpsError(
            f"{units.SERVER_UNIT} did not answer {server_url}/api/health within "
            f"{READY_TIMEOUT:.0f}s; see `journalctl --user -u prakta`"
        )

    await ctx.install_daemon()
    machine = await ctx.daemon_executable()
    joined = await runner.run([str(ctx.source.prakta), "local-join", "--server", server_url])
    join_token = joined.stdout.strip() or "<token from local-join>"
    runner.redact(joined.stdout.strip())
    await runner.run([str(machine), "install", "--server", server_url, "--token", join_token])

    version = await ctx.current_version()
    good = {"good": version.to_json()}
    await runner.do(
        f"record {version.label} as the running version",
        lambda: write_json(ctx.install_record, {**read_json(ctx.install_record), **good}),
    )

    if not lingering():
        # Best effort: enabling linger for the current user often succeeds via
        # polkit; on a locked-down box it needs root, so fall back to the hint.
        try:
            await runner.run(["loginctl", "enable-linger", user()], check=False)
        except Exception:  # noqa: BLE001 - linger is optional; the hint remains
            pass
        if not lingering():
            runner.say(
                "hint: services stop when you log out; run "
                f"`loginctl enable-linger {user()}` (may need sudo) to keep them running"
            )
    if runner.dry_run:
        runner.say(f"dry run: nothing changed; Prakta {version.label} would serve {server_url}")
        return
    runner.say(f"Prakta {version.label} is at {server_url}")
    if token:
        runner.say(f"Owner token (shown once; `prakta token` prints it again): {token}")


async def ensure_web_shell(ctx: Context) -> bool:
    """Build the checkout's shell once; return whether the build step ran."""
    root = ctx.source.checkout
    if root is None:
        return False
    shell = root / "web" / "shell"
    if not (shell / "package.json").is_file() or (shell / "dist" / "index.html").is_file():
        return False
    try:
        await ctx.runner.run(["pnpm", "install", "--frozen-lockfile"], cwd=root)
        await ctx.runner.run(["pnpm", "--filter", "@prakta/shell", "build"], cwd=root)
    except OpsError as error:
        raise OpsError(
            f"{error}\nCould not build the web shell. Node.js 24+ and pnpm are required; "
            "fix the error above and rerun `prakta install`, or build it manually with:\n"
            f"  cd {root}\n"
            "  pnpm install --frozen-lockfile\n"
            "  pnpm --filter @prakta/shell build"
        ) from error
    return True


def _same(path: Path, text: str) -> bool:
    try:
        return path.read_text(encoding="utf-8") == text
    except FileNotFoundError:
        return False


def _write_unit(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _local(host: str) -> str:
    return "127.0.0.1" if host in ("", "0.0.0.0", "::") else host


def user() -> str:
    return pwd.getpwuid(os.getuid()).pw_name


def lingering() -> bool:
    return Path("/var/lib/systemd/linger", user()).exists()


async def ensure_postgres(ctx: Context, options: InstallOptions) -> tuple[str, str | None]:
    """The database URL to use and the install's container name, if any."""
    runner = ctx.runner
    container = read_json(ctx.install_record).get("container")
    if ctx.database_configured:
        url = ctx.config.database_url
        found = await postgres.probe(url)
        if not found.reachable and container and await _container_exists(ctx):
            await runner.run(["docker", "start", container])
            found = await _wait_ready(ctx, url)
        if not found.reachable:
            raise OpsError(f"cannot reach Postgres at {_where(url)}; start it or fix the URL")
        return await _usable(ctx, found), container

    for url in postgres.local_urls(ctx.environ):
        found = await postgres.probe(url)
        if found.reachable:
            runner.say(f"found Postgres at {_where(url)}")
            return await _usable(ctx, found), None

    if options.install_postgres:
        return await _install_system_postgres(ctx), None
    if not (await runner.probe(["docker", "info", "--format", "{{.ServerVersion}}"])).ok:
        raise OpsError(
            "no Postgres found and docker is unavailable: set PRAKTA_DATABASE_URL to an "
            "existing server, or re-run with --install-postgres to install it with apt (sudo)"
        )
    if await _container_exists(ctx):
        raise OpsError(
            f"container {postgres.CONTAINER} exists but the secrets file has no database URL "
            "for it; set PRAKTA_DATABASE_URL, or remove the container to start over"
        )
    question = (
        f"No Postgres found. Run {postgres.IMAGE} in a docker container named "
        f"{postgres.CONTAINER} (data in volume {postgres.VOLUME})?"
    )
    if not options.yes and not runner.confirm(question):
        raise OpsError(
            "no Postgres: re-run with --yes to start the container, set PRAKTA_DATABASE_URL, "
            "or use --install-postgres"
        )
    return await _run_container(ctx), postgres.CONTAINER


async def _usable(ctx: Context, found: postgres.Probe) -> str:
    if found.error:
        raise OpsError(
            f"Postgres at {_where(found.url)} refused the connection: {found.error}. Create a "
            f"role (`sudo -u postgres createuser --createdb {user()}`) or set PRAKTA_DATABASE_URL"
        )
    if not found.database_exists:
        name = postgres.database_name(found.url)
        await ctx.runner.do(f"create database {name}", lambda: postgres.create_database(found.url))
    return found.url


async def _container_exists(ctx: Context) -> bool:
    return (await ctx.runner.probe(["docker", "container", "inspect", postgres.CONTAINER])).ok


async def _run_container(ctx: Context) -> str:
    runner = ctx.runner
    password = postgres.new_password()
    runner.redact(password)
    port = postgres.free_port()
    url = postgres.container_url(password, port)
    await runner.run(["docker", "volume", "create", postgres.VOLUME])
    argv = [
        "docker", "run", "--detach",
        "--name", postgres.CONTAINER,
        "--restart", "unless-stopped",
        "--env", f"POSTGRES_USER={postgres.CONTAINER_USER}",
        "--env", "POSTGRES_PASSWORD",
        "--env", f"POSTGRES_DB={postgres.CONTAINER_DB}",
        "--volume", f"{postgres.VOLUME}:/var/lib/postgresql/data",
        "--publish", f"127.0.0.1:{port}:5432",
        postgres.IMAGE,
    ]  # fmt: skip
    await runner.run(argv, env={"POSTGRES_PASSWORD": password})
    found = await _wait_ready(ctx, url)
    if not runner.dry_run and not found.database_exists:
        raise OpsError(f"the {postgres.CONTAINER} container did not become ready")
    return url


async def _wait_ready(ctx: Context, url: str) -> postgres.Probe:
    if ctx.runner.dry_run:
        return postgres.Probe(url, reachable=True, database_exists=True)
    deadline = ctx.clock.monotonic() + READY_TIMEOUT
    while True:
        # Over TCP: the image's first-boot init runs a socket-only server that is not ready yet.
        found = await postgres.probe(url)
        if found.reachable or ctx.clock.monotonic() > deadline:
            return found
        await ctx.clock.sleep(1.0)


async def _install_system_postgres(ctx: Context) -> str:
    runner = ctx.runner
    if not (await runner.probe(["apt-get", "--version"])).ok:
        raise OpsError("--install-postgres supports apt only; install Postgres yourself")
    await runner.run(["sudo", "apt-get", "install", "-y", "postgresql"])
    # Fails harmlessly when the role exists already.
    await runner.run(["sudo", "-u", "postgres", "createuser", "--createdb", user()], check=False)
    url = postgres.LOCAL_URLS[0]
    if runner.dry_run:
        await runner.do(f"create database {postgres.database_name(url)}", lambda: None)
        return url
    return await _usable(ctx, await postgres.probe(url))


def _where(url: str) -> str:
    """Host, port and database of ``url``, never its password."""
    conninfo, _ = postgres.split_password(url)
    return conninfo

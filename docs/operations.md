# Operating Prakta

Commands run from the checkout (or environment) Prakta is installed from.
`install`, `upgrade`, `rollback`, `backup`, `restore` and
`ops verify-rollback` take `--dry-run`, which prints each step without making
it. `restore` additionally requires `--yes` before it changes anything.

## Install

```sh
uv sync && uv run prakta install --dry-run   # read the plan
uv run prakta install
```

Postgres comes from `PRAKTA_DATABASE_URL`, then a server on the local socket
or `localhost`. With none, install offers a `postgres:16` container
(`prakta-postgres`, volume `prakta-pgdata`; `--yes` skips the question).
System packages are installed only with `--install-postgres` (apt, via sudo).
The URL is saved in the secrets file, never in a unit's environment: agent
shells inherit the server's environment but are denied the secrets file.

What it writes:

- `~/.prakta/secrets.json` (0600): owner token (printed once) and database URL
- `~/.prakta/prakta.env` (0600): the shell's PATH and proxy, Prakta's paths
- `~/.config/systemd/user/`: `prakta.service` (`prakta serve`),
  `prakta-backup.service` + `.timer` (daily)
- the daemon as its own uv tool, joined via `prakta local-join` and
  `prakta-machine install`, which writes `prakta-machine.service`
  (`KillMode=process`: workers outlive daemon restarts)

Re-running install changes only what differs. Services stop at logout
unless lingering is on: `loginctl enable-linger $USER`. Logs:
`journalctl --user -u prakta -u prakta-machine`.

Another machine: install the daemon package (`uv tool install ./machine`
from a checkout), then `prakta-machine install --server <url> --token <join
token>`. In **Settings → Machines → Add a machine**, edit the server URL before
copying the command: it defaults to the web origin, but a remote daemon cannot
use a `127.0.0.1` address or a local Vite proxy. Use the scheme, host and port
the daemon can reach, with no path. The generated command installs and starts
`prakta-machine.service`; the page also shows the foreground `join` command
and the legacy one-line installer when the server supplies one.

## Upgrade and roll back

```sh
prakta upgrade [--to <commit or version>]   # default: the checkout's HEAD
prakta upgrade --daemon                      # the daemon, separately
prakta rollback                              # undo the last upgrade
```

`prakta upgrade` refuses a dirty checkout, backs up, records the last
version that passed its health check, installs the target (`git checkout
--detach` + `uv sync` + a web shell build, or `uv pip install`) and restarts `prakta.service`
only — the daemon and its workers keep running. Migrations run when the
server starts. If `/api/health` does not answer within `--timeout` (60 s),
the previous version is reinstalled and the pre-upgrade dump restored.
Rolling back loses database writes made since the upgrade. State lives in
`~/.prakta/ops/`.

## Backups

The timer runs `prakta backup` daily: one directory per run under the
general setting `backup_dir` (default `~/.prakta/backups`) with
`database.dump` (`pg_dump -Fc`), `data.tar.gz` and `secrets.json`; the
newest 7 are kept (`--keep`).

Check the current machine without changing it:

```sh
prakta ops status          # readable report
prakta ops status --json   # stable fields for scripts
```

It reports the running package version, checkout commit when applicable, a
real `SELECT 1` database probe, `prakta.service` active/enabled and linger, the main daemon's reported
protocol/version/last heartbeat, and the latest completed backup's time, age
and whether its dump/data archive are present. The web **About** page shows
the same health data. A probe the CLI cannot perform is `unknown`; in
particular, the standalone CLI cannot see the API process's live socket, so
its daemon connection state is `unknown` rather than “online”. With the
database unavailable, the backup directory setting and daemon row are also
unknown.

Restore a backup by directory or manifest:

```sh
prakta restore ~/.prakta/backups/20261220T030000Z --dry-run
prakta restore ~/.prakta/backups/20261220T030000Z --yes
```

Without `--yes` (and without `--dry-run`) it prints the plan and exits 1.
A confirmed restore stops **only** `prakta.service`, restores the dump with
`pg_restore --clean --if-exists --single-transaction`, replaces the whole data
directory from `data.tar.gz` (a backup directory inside it that holds the
restored backup is kept), and writes the archived `secrets.json` back with
mode 0600 when present. It then starts the server and waits for
`/api/health` (`--timeout`, default 60 s). **`prakta-machine.service` is not
stopped**: its workers outlive server/daemon restarts, so stopping it would
interrupt unrelated runs.

Archive entries must stay under the data directory's own name; absolute
paths, `..`, links and special files are rejected before the service stops.
`prakta backup` therefore archives only plain files and directories: hard
links become copies, and symlinks (e.g. inside a market-installed plugin) and
special files are left out with a logged warning, so reinstall such a plugin
if it relied on a link.
On a replacement host, set `PRAKTA_DATABASE_URL` for the target database
first; restoring `secrets.json` can replace the saved URL. Extraction goes to
a temporary sibling and is swapped into place. Writes made after the backup
are lost. Worker runs started after the backup keep running on the daemon but
vanish from the restored database; stop them first if they matter. The daily
backup timer is not paused, so avoid its run time (or stop
`prakta-backup.timer` and start it again afterwards). If a restore step
fails, the server is left stopped for inspection rather than pretending the
restore succeeded; check
`journalctl --user -u prakta`, fix the cause, and start it with
`systemctl --user start prakta`.

The automated tests cover confirmation, archive containment and the data /
secrets swap with a scripted database runner. They do **not** constitute a
full disaster-recovery rehearsal against real Postgres and systemd; rehearse
on a spare machine before relying on this procedure.

## Self-upgrade

Prakta may merge and upgrade itself only when `self_upgrade_enabled` is on,
and that can be switched on only after a rollback rehearsal succeeded on
this machine:

```sh
prakta ops verify-rollback    # upgrade to the same version, health check, roll back
prakta ops self-upgrade on
```

The rehearsal restores its own pre-rehearsal dump, so writes made during it
are lost.

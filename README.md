# prakta

Prakta is a self-hosted service where agents with memory, built on
[noeta](https://github.com/initxy/noeta), talk in your chat channels and start
coding workers (Claude Code, Codex, noeta) in git worktrees. Everything is a
plugin, and a web UI ties it together.

## Install

The install path targets Linux with systemd. You need `uv`, plus Node.js 24+
and `pnpm` for the first web-shell build. Prakta also needs Postgres: it uses
an existing server first, can offer a `postgres:16` Docker container when none
is found, and supports apt via sudo with `--install-postgres`; see
[docs/operations.md](docs/operations.md#install) for the exact lookup order
and options.

From a checkout:

```sh
uv sync && uv run prakta install
```

The web UI is at <http://127.0.0.1:7820> by default (`--host` / `--port`
change the bind address). Install prints the owner token once; run
`uv run prakta token` to print it again.

Install sets up the data dir and systemd user services for the server,
this machine's daemon and daily backups. Upgrade, rollback and backups:
[docs/operations.md](docs/operations.md).

## Plugins

Services, channels, models, coding agents, views and file kinds all come as
plugins. Ask a Bot for one, or write it: [docs/plugins.md](docs/plugins.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Humans and coding agents follow the
same conventions in [AGENTS.md](AGENTS.md).

## License

[MIT](LICENSE)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
    <img alt="Prakta" src="docs/assets/logo-light.svg" height="64">
  </picture>
</p>

<h3 align="center">Agents that remember, and ship code in branches you review.</h3>

<p align="center">
  Self-hosted · lives in your chats · runs Claude Code, Codex and noeta · everything is a plugin
</p>

<p align="center">
  <a href="https://github.com/sota-yang/prakta/actions/workflows/check.yml"><img alt="check" src="https://github.com/sota-yang/prakta/actions/workflows/check.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-0b8262"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-0b8262">
  <a href="https://github.com/sota-yang/noeta"><img alt="Built on noeta" src="https://img.shields.io/badge/built%20on-noeta-ff9a4d"></a>
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#plugins">Plugins</a> ·
  <a href="docs/operations.md">Operations</a> ·
  <a href="CONTRIBUTING.md">Contributing</a> ·
  <a href="README.zh-CN.md">中文</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.webp">
  <img alt="The day's page: what waits for an answer, what runs and what is done, on a desktop and a phone" src="docs/assets/hero-light.webp">
</picture>

Prakta is a server for one person and their agents. You tell a Bot what you want, in the
browser, Telegram or Feishu. It remembers how you work, opens a task, sends coding agents
into git worktrees on your machines, and comes back when there is something to decide.

## Why Prakta

- **One place for what needs you.** Every question meant for you, from a Bot or a coding agent,
  waits on one page with the facts to decide it. Answer there, in the task, or in the chat.
- **Bots with a memory you can read.** What a Bot learns is kept as Markdown files: open
  them, correct them, delete them. A nightly job merges duplicates and drops what is stale.
- **Coding agents you already use.** Claude Code, Codex and noeta run in a worktree and a
  branch of their own, several at once, and keep running while the server restarts.
- **Review before merge.** Read the diff beside the conversation, comment on a line, open a
  terminal in the branch, then merge or open a pull request.
- **Work that starts by itself.** On a schedule, or when a plugin reports something, such as
  a failed check or a review request.
- **Set up by talking.** Ask the main Bot for a new Bot, a skill or a plugin. You see each
  change before and after, and can undo it.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/review-dark.webp">
  <img alt="A task: the conversation on the left, the diff its coding agent made on the right, and a question whether to merge" src="docs/assets/review-light.webp">
</picture>

<table>
  <tr>
    <td width="50%">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/channel-dark.webp">
        <img alt="A Bot's group chat, with a question to the owner" src="docs/assets/channel-light.webp">
      </picture>
      <p align="center"><b>Chats.</b> A Bot answers a group; what matters is asked of you.</p>
    </td>
    <td width="50%">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/trace-dark.webp">
        <img alt="What a task did, model call by model call, with one call opened on what filled its context" src="docs/assets/trace-light.webp">
      </picture>
      <p align="center"><b>Trace.</b> Every model call: what it did, what it cost, what it had in its context.</p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/memory-dark.webp">
        <img alt="The memories of a Bot, beside a conversation to change them" src="docs/assets/memory-light.webp">
      </picture>
      <p align="center"><b>Memory.</b> What a Bot knows, open to edit.</p>
    </td>
    <td width="50%">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/plugins-dark.webp">
        <img alt="Plugins and skills" src="docs/assets/plugins-light.webp">
      </picture>
      <p align="center"><b>Plugins.</b> Which Bot may use what.</p>
    </td>
  </tr>
</table>

<sub>The pictures show the real interface on made-up data.</sub>

## How it works

```mermaid
flowchart LR
  you([You]) --> ways["Web · Telegram · Feishu"]
  ways --> bots
  subgraph server["Prakta server"]
    bots["Bots<br/>instructions · memory · skills"] --> tasks["Tasks<br/>one conversation each"]
    tasks --> asks["Questions for you"]
  end
  tasks -- start --> daemon
  subgraph machine["Each of your machines"]
    daemon["Daemon"] --> workers["Claude Code · Codex · noeta<br/>one worktree per branch"]
  end
  workers -- report --> tasks
  asks --> ways
  server --- pg[("Postgres")]
```

Bots run in the server on [noeta](https://github.com/sota-yang/noeta), an agent runtime that
keeps every conversation in Postgres, so a restart continues where it stopped. The concepts
behind the code are in [CONTEXT.md](CONTEXT.md).

## Install

You need Linux with systemd, `uv` 0.12+, Postgres, and Node.js 24+ with `pnpm` to build the
web UI. Without a Postgres, install offers to start one in Docker.

```sh
git clone https://github.com/sota-yang/prakta.git && cd prakta
uv sync && uv run prakta install
```

Open <http://127.0.0.1:7820> and log in with the token install prints (`uv run prakta token`
prints it again). The first page asks for a model: any API in the OpenAI or Anthropic format.

Options, upgrades, rollback, backups and more machines:
[docs/operations.md](docs/operations.md).

## Plugins

| | Comes with Prakta |
|---|---|
| Coding agents | Claude Code, Codex, noeta |
| Chats | Telegram (a bot or your own account), Feishu (a bot or your own account) |
| Models | any relay or API in the OpenAI or Anthropic format |
| Pages and files | GitHub pull requests, RSS and Atom feeds, slides and PDF |
| Housekeeping | nightly tidying of memories |

A plugin is a manifest and a few Python functions. It returns data, Prakta draws it, and so
a new kind of plugin needs no front-end code:

```sh
uv run prakta plugin new my-notes --title "My notes"
```

Or ask a Bot to write it. The guide: [docs/plugins.md](docs/plugins.md).

## Status

Prakta is young: there is no release yet, `main` is what runs, and things still change.

- It serves **one owner**. Others can talk to a Bot in a chat; they get no account.
- The interface is in **Chinese** only.
- Plugins run with your rights. What is defended and what is not:
  [SECURITY.md](SECURITY.md).

## Contributing

Issues and pull requests are welcome, also those written with an agent:
[CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)

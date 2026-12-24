# Writing a plugin

A plugin is a folder with a manifest and a few Python functions. It has no user
interface of its own: the shell draws what the manifest declares and what the
functions return.

- **Contract:** `schemas/plugin.schema.json` (every field is described there)
  and `prakta_sdk` (contexts, shapes, results).
- **Step by step, with the tables of fields and shapes:** the skill the Bots
  themselves follow, `server/prakta/agents/seed/skills/prakta-plugins/SKILL.md`.
- **Examples:** `plugins/`. `news` is a view and a job, `github_prs` has views,
  actions and events, `model_relay` is a source of models, `slides` opens a
  kind of file, `claude_code` is a coding engine, `telegram` a channel.

## Start

```sh
prakta plugin new my-notes --title "My notes"   # a small plugin that works
prakta plugin check <folder>                    # is the manifest right, does the code load
prakta plugin try <folder> view latest          # run one part and print what it returns
prakta plugin reload my-notes                   # make the server look again
```

A folder under `<data dir>/plugins/` starts switched off; the owner connects it
on its page. The shell can also hand the whole job to a Bot (插件 → 添加插件).

## Rules worth knowing before writing code

- Module names are shared by all plugins: name them after yours.
- An action's description is what a Bot reads to decide when to use it. Declare
  `"ask": true` for what costs money, reaches other people or cannot be undone.
- Name only your own actions and events, by their short names. Prakta makes the
  ids.
- `ctx.emit` with the same `key` counts once, so a job can report all it sees
  each time.
- An exception's message is shown to the owner: say what to do about it, and
  never put a secret in it.
- The code runs in the server process with the owner's reach. Grants limit what
  a Bot may start, not what the code can do.

## In this repository

A bundled plugin is a package under `plugins/<name>` with its manifest in
`.noeta-plugin/plugin.json` and its own `tests/`. Nothing outside `plugins/` may
name it (`tests/arch` checks the server). If the shell cannot show what it
needs, extend a shape for everyone rather than adding a special case.

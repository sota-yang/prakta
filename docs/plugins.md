# Writing a plugin

A plugin is a folder with a manifest and a few Python functions. It has no user
interface of its own: the shell draws what the manifest declares and what the
functions return.

- **Contract:** `schemas/plugin.schema.json` (every field is described there)
  and `prakta_sdk` (contexts, shapes, results).
- **Step by step, with the tables of fields and shapes:** the skill the Bots
  themselves follow, `server/prakta/agents/seed/skills/prakta/plugin-writing.md`.
- **Examples:** `plugins/`. `news` is a view and a job, `github_prs` has views,
  actions and events, `model_relay` is a source of models, `slides` opens a
  kind of file, `claude_code` is a coding engine, `telegram` a channel, `feishu`
  has accounts, two channels and a skill.

## Start

```sh
prakta plugin new my-notes --title "My notes"   # a small plugin that works
prakta plugin check <folder>                    # is the manifest right, does the code load
prakta plugin try <folder> view latest          # run one part and print what it returns
prakta plugin reload my-notes                   # make the server look again
```

A folder under `<data dir>/plugins/` starts switched off. The owner connects it
on its page, or `prakta plugin enable` does. The shell can also hand the whole
job to a Bot (插件 → 创建插件).

## Setting it up

`setup` in the manifest says how a plugin gets to work:

- `check`, an async function returning `prakta_sdk.Check(ok, text, account)`. It
  runs while the plugin is still off, so it must work from settings and secrets
  alone, change nothing and make one real request. A plugin with Workers needs
  none: its engine's `check` is asked.
- `accounts`, beside `setup`, for a service with a login of its own. Each has a
  `check` and a `sign_in(ctx, show)`: it shows the owner an address to confirm at,
  waits, and returns `prakta_sdk.SignedIn` with what to save. Its page gets a
  button for each, and `prakta plugin login` does the same. One account that works
  is enough, and turns the plugin on. `feishu` has two; ask for ids and keys only
  where a service offers no such page. The owner may give up while `sign_in`
  waits, which cancels it: end what it started. After an update or a reread an old
  address is given up too.
- `guide`, a Markdown file for the main Bot: what is needed, where to get it,
  which command to run, how to tell that it works. Settings that hardly anyone
  touches get `"advanced": true`.

A plugin that needs nothing filled in may ship with `"enabled_by_default": true`;
one that needs an account ships off. Opening the page of one that did not come
with Prakta runs none of its code: the owner says first that they trust it. If the
check of a plugin that is off
succeeds, the shell offers it as found on this machine.

## What its page says

The page shows `description`, `abilities`, `limits` and `examples` as they are
written. Write them for somebody deciding whether to turn it on: what they can do
afterwards, in whole short phrases, and every one true. A limit is what will
surprise them: whose account it uses, what it costs, what it cannot see. Parts of
the plugin (commands, files, scopes) are not abilities.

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
- A channel that is brought but has nothing to work with says so in `wanted`, and
  is not run. Files that come with a message are named in `InboundMessage.files`
  and fetched when a Bot is called.
- The code runs in the server process with the owner's reach. Grants limit what
  a Bot may start, not what the code can do.

## In this repository

A bundled plugin is a package under `plugins/<name>` with its manifest in
`.noeta-plugin/plugin.json` and its own `tests/`. Nothing outside `plugins/` may
name it (`tests/arch` checks the server). If the shell cannot show what it
needs, extend a shape for everyone rather than adding a special case.

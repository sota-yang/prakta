# CONTEXT

Prakta is the owner's single-user orchestrator for coding agents. The web shell
(`web/shell`) and the Python server (`server/prakta`) are the two halves; the
daemon and worker engines live under `server/prakta/workers`.

## Workspace is the container

A **workspace** is one `(project_id, branch)` pair backed by one git worktree
under `~/.prakta/worktrees`. Branch ↔ worktree is 1:1; **sessions are N:1 to a
workspace** — several worker sessions can run in the same directory. The tree
embeds the newest 30 sessions and exposes cursor/count fields for older runs.
The owner's own `project.path` is the stable synthetic **`@base` checkout**
workspace (`main_checkout`, no branch row); `live_branch` names the branch
currently checked out there. Stored `default_branch` is canonical HEAD for new
branch/merge bases; the base row diffs against live HEAD. Read-only workers may
run there `in_place`; merge/delete never touch it, and deleted incarnations are
not rebound by name.

## An address names a page and what is open beside it

`web/shell/src/frame/route.ts` parses the hash: the path is the page, `?open=`
what stands in the right column (an output, a Worker, the trace, a memory).
`?from=` is where the way back of a plugin's or skill's page leads.
Files, changes and terminals are addressed by project and branch, never by the
session that made them, so one file in a shared worktree is one place. Where the
right column covers the page, opening it is a history step, so that going back
closes it.

## The trace is made of model calls

`sessions/trace.py` makes the steps of a conversation from noeta's log, its
entries and its Workers' events: a tool stands under the call that asked for it,
a Worker under the call that started it. `noeta_host/context.py` rebuilds what a
past call was sent by folding the log up to it. The messages are those of the
time; the system prompt and the tools are the Bot's of now, and the page says so.
It uses parts of noeta that are not its API: `tests/server/noeta_host/test_context.py`
tells whether an upgrade still has them.

## Workspace operations

Commit, PR, merge, delete, rename and status are `Projects` operations behind
`/api/projects/{p}/branches/{b}/…`. The display title lives in
`prakta.workspace_titles` and goes with the branch row; the git branch name
never changes. On a GitHub project, merge goes through an open PR (recorded,
found or created), so protection and required checks apply; a refusal is
`merge_refused` (409) and removes nothing. Every delete/merge path shares the
busy-worker guard, with no force. Diff-review comments go to one chosen run as
a single message; there is no review store.

Changed-file and line counts sit on the branch row; the workers block refreshes
them while a run works and when it ends.

## Plugins are the extension point

`schemas/plugin.schema.json` (`api` 2) and `prakta_sdk` are the whole contract:
views, actions and events at the top level; workers, channels, jobs, skills,
openers, model sources and MCP servers under `brings`. A view returns a shape
and the shell draws it, so a new kind of plugin needs no shell change; server
and shell code outside `plugins/` may not name a plugin (`tests/arch` checks the
server). An id is `<plugin>.<name>` outside the plugin itself. What each Bot may
use is a grant. It bars a Bot in a chat with others; one that answers its owner
has the owner's reach, so there it only steers. The route that approves an
action is the one that refuses the owner token its command line sends. How to
write a plugin: `docs/plugins.md`.

## The main Bot sets things up

Beside the page of a Bot, a plugin or a skill stands a conversation with the
main Bot (place kind `setup`, one per thing, in no list). It changes the thing
at once, by whatever means; `prakta.setup` keeps the state a message found and
compares it when the turn ends. The difference is a change with before and
after, and undo writes `before` back where nothing changed since. So no command
reports what it did, and a new field to show or undo goes into
`server/prakta/setup/subjects.py`. Values of secrets are never part of a state.
A plugin is turned on by `POST …/connect`, which first runs its own check;
signing in to one of its accounts ends with the same step.

## Models come from plugins, strengths are five

A Bot's models come from the model sources of active plugins, a coding engine's
from its `check` (the last report per machine wins over the plugin's built-in
`models()`). Never hard-code a model list in the shell or API. The same five
strengths are offered for every model and sent unchanged; when an upstream
refuses one, the server retries with the next lower one and remembers that for a
while (`prakta.models`). A change applies from the next message.

How many tokens a model takes is what noeta's own list says, else the owner,
else its source; while nobody does, noeta plans for 128,000.

## Bots, tasks and Workers

A **Bot** is an `agent` in code and API. Each has one main chat (place kind
`owner_dm`, id `dm-<bot>`), the same thread in every channel. A piece of work is
a **task**: a conversation of its own whose id is also the task's and its
thing's. A Bot decides by itself when to open one; what it is told about that is
`server/prakta/tasks/extension.py`. A **Worker** session is an engine run in a
worktree; it belongs to the task that started it, reports back there and does
not own the files. A group chat with forum topics has one conversation per topic.
File saves use sha256 optimistic concurrency (`base_sha`/`force`, 409).
UI words: 指令 = `SOUL.md`, 个人资料 = `USER.md`, 执行过程 = trace, 产物 = output,
待确认 = open asks, 自动化 = schedules, 推理强度 = effort, 编码 Agent = worker engines.

## The server says what is an answer

Most of what an agent says is a remark on the way. `SessionEntry.answer`
(`server/prakta/sessions/answers.py`) marks what was written to be read: the
shell shows that in full and the rest of a round as one line of work, and a
task's result is made of the last round's. A report or a notice that wakes the
Bot goes on with the round it belongs to. A conversation runs as long as an agent
it started in the background does. What a Worker is told after its start is a
`told` event of its run.

## A picture is a line of its message

What comes with a message, from a chat or pasted into the shell, is kept in
`received/<conversation>/` and named in the text by one line
(`server/prakta/routing/received.py`); the Bot or Worker opens the file. So
whatever carries text carries pictures, and what shows such text to people goes
through `without_places` or `with_pictures` first. Only what is a picture by its
bytes is served.

## Outputs are handed over, not found

A file counts as the result of a task once the Bot hands it over;
each change is a new version and comments go to the Bot as one message. A page
is served from a signed path under `/files/` with a `sandbox` policy in the
response itself, so it cannot use the shell's session even when opened on its
own. An opener plugin for a file's extension goes before the built-in viewers.
`changes-<worker session>` is computed from its branch and never stored.

## One table of commands

What can be done by command is declared once, in `server/prakta/commands/`; the
`prakta` command line, its help and the Bots' tools are made from it. A noun is
the word the shell uses. A Bot has tools for what it does every day (`tools.py`
there says in which conversations) and the command line for the rest; both use
the HTTP API with the owner's token. With others present it has neither:
`ask_for_task` asks the owner. `PRAKTA_CONVERSATION_ID` in a shell says where
results go and authorizes nothing. Skills, prompts and guides say how to judge
and leave the syntax to the help; `tests/server/commands` checks what they name.
The built-in skill is one, `prakta`, with a file per subject; it refreshes
through `seeded-skills.json`, never over an owner edit.

## A read-only Worker runs commands it cannot write with

Nobody is there to ask, so an engine that judges commands by their text refuses
most of what only reads. Where the engine has a command sandbox that starts
(Codex, Claude Code, noeta from the version in `CONFINES`) the sandbox is what
holds: any command runs, writes only to its temporary folder and has no
network. Elsewhere only commands known to read are run. A Claude Code run that
may write leaves `auto` where nothing checks it, as behind most relays: the
branch it was given is no fence then.

## Trust boundaries

The only memory coding workers get is `<data_dir>/project-memory/<project>.md`,
appended once at start (12,000 chars max, links refused). The API refuses an
outsider `conversation_id` on worker starts; outsiders go through the owner
approval ask. Such a conversation sees of the machine the system's directories
and what `Sight` names, of received files its own; nothing is hidden by a list of
secrets. In a group, a channel answer must match the `ask_notifications` binding
and be the owner's reply to the bound message; unbound answers work only in the
verified owner DM. Plugins run in the server process with the owner's reach; an
MCP server's `audience` defaults to `owner`, and outsiders get only `all` servers.

## Local deployment

The `prakta.service` systemd **user** unit runs the repo venv `prakta serve`
(editable install → `server/prakta`); `prakta-machine.service` runs the
machine/PTY daemon separately. Restart `prakta.service` to load server changes;
worker engines outlive that restart. The shell is built to `web/shell/dist` (not
committed), which the running service reads: a build there changes the page the
owner is using. Gates and workflow live in `AGENTS.md`; decisions and progress
are in `docs/specs/`; install, upgrade, backup, restore and status in
`docs/operations.md`.

## One demo world for every test of the shell

`demo/world.json` is seeded into a real server (`prakta-demo`), which the
real-backend e2e drives. What such a server answers is recorded into
`web/shell/src/mock/world.json` (`prakta-demo record`) for the unit tests, the
mock e2e and the README pictures (`web/shell/visual/readme.mjs`). Never edit the
recording: change the world and record again; `tests/spec` checks it against
`schemas/api.yaml`.

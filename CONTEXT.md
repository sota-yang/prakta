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

## Routes name the workspace, not the session

Views are hash keys parsed in `web/shell/src/app/router.ts`. Workspace
files/diffs are branch-scoped: `w:<p>:<b>` (workspace), `wf:<p>:<b>:<path>`
(file), `wd:<p>:<b>[:<path>]` (diff). Legacy `s:<id>` / `file:<sid>:…` links
redirect to the canonical workspace key so one file in a shared worktree is one
tab. The right pane targets `{kind:"ws"}` for workspace routes. A deleted
incarnation keeps its route as `w:<p>:@gone/<name>`. A workspace picks its run
once on entry; only the owner changes `?session=`.

## Workspace operations

Commit, PR, merge, delete, rename and status are `Projects` operations behind
`/api/projects/{p}/branches/{b}/…` and `prakta workspace …` (`worker merge` is
an alias). The display title lives in `prakta.workspace_titles` and goes with the
branch row; the git branch name never changes. On a GitHub project, merge goes
through an open PR (recorded, found or created), so protection and required
checks apply; a refusal is `merge_refused` (409) and removes nothing. Every
delete/merge path shares the busy-worker guard, with no force. Diff-review
comments go to one chosen run as a single message; there is no review store.

Changed-file and line counts sit on the branch row; the workers block refreshes
them while a run works and when it ends.

## Simple and pro mode

`mode` in the appearance settings only decides what the shell shows: `simple`
(default) has one view at a time and hides branches, tabs, terminals and ids;
`pro` adds them. Never gate behaviour or an API on it.

## Models and efforts come from the engine

A worker's `check` reports the engine's own models, each with its efforts; the
last report per machine wins over the plugin's built-in `models()`. Never
hard-code a model or effort list in the shell or API. The effort order is one
list in the SDK; a coding conversation's change applies from its next message.

## Conversations vs workers

`owner_dm` is the permanent cross-channel thread with an agent; `web_task`
place kinds are independent web task conversations. A group chat with forum
topics has one conversation per topic (topic id in the id digest);
untopiced chats keep their old id and merged history is not split. A worker session is an
engine run in a worktree and reports back into its parent conversation; it does
not own the files. File saves use sha256 optimistic concurrency
(`base_sha`/`force`, 409 on mismatch).
UI words for code terms: 助手 = agent or worker, 对话 = conversation or worker session, 主对话 = `owner_dm`, 本地 = `@base`, 过程 = trace.
Agents ("Bots" in code and CLI) are created (`POST /api/agents`, `prakta agent create`) but never deleted.
Read state lives in `prakta.session_reads` (NULL = marked unread; `*` row = upgrade cutoff).

## Agent control plane is the CLI

Coding agents drive workers/projects/schedules via `prakta` verbs and the
`prakta-cli` skill; `app.py` registers no worker/schedule noeta tools. The
shell has no Bot form: 新建/编辑助手 and 新建/编辑定时任务 open a 我的助理
conversation whose first-message prefix (`新建 Bot：` …) the `prakta-bots` skill keys on. `worker answer` resolves
blocking asks; `tell` steers/continues; `wait`/`collect` return terminal state
and the full result while `read` pages events. Shell commands inherit
`PRAKTA_CONVERSATION_ID` (or `--conversation`) for hand-back; it is metadata,
not authorization. `WorkersExtension` survives only as the canned demo adapter.
The outsider bwrap sandbox is net-isolated and secret-denied and cannot run the
CLI. Seed skills refresh through `seeded-skills.json`, never over an owner edit.

## Trust boundaries

The only memory coding workers get is `<data_dir>/project-memory/<project>.md`,
appended once at start (12,000 chars max, links refused). The API refuses an
outsider `conversation_id` on worker starts; outsiders go through the owner
approval ask. In a group, a channel answer must match the `ask_notifications`
binding and be the owner's reply to the bound message; unbound answers work only
in the verified owner DM. Plugins run in the server process with the owner's reach;
an MCP server's `audience` defaults to `owner`, and outsiders get only `all`
servers. A failed market update restores the previous version.

## Local deployment

The `prakta.service` systemd **user** unit runs the repo venv `prakta serve`
(editable install → `server/prakta`); `prakta-machine.service` runs the
machine/PTY daemon separately. Restart `prakta.service` to load server changes;
worker engines outlive that restart. The shell is built to
`web/shell/dist` (not committed). Gates and workflow live in `AGENTS.md`;
decisions and progress are in `docs/specs/`; install, upgrade, backup, restore
and status in `docs/operations.md`.

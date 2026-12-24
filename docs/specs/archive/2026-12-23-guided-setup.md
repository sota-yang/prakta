---
status: done
created: 2026-12-23
owner: initxy
branch: guided-setup
---

# The main Bot sets things up, and lists keep still

## Goal

The owner connects a plugin, shapes a Bot or changes a skill by saying so, sees
what changed and can take it back. A fresh install needs one form (address and
key of a model source) and one page of things found on the machine. The task
list keeps its order and does not move by itself. The shell speaks in plain
product terms.

## Non-goals

- Limits or confirmations on what the main Bot may do while setting up: Prakta
  has one owner, who said they want none.
- Setting up by talking before a model is connected.
- New plugins, file upload with a message, mail and calendar.
- Isolating a coding engine that uses the machine's own login from the owner's
  settings of that engine.

## Context

Trying the first deployment of tasks and Bots showed: the pane beside a Bot
stood on "try it", which changes nothing, so a wish typed there did nothing;
Claude Code asked for a token on a machine where it was signed in, because its
Workers run in a config folder of their own; a finished task left the left
column once it was looked at; a running one had three animations; the way in was
one page among others and easily left; many texts were chatty phrases instead
of terms.

## Decisions

1. **One setup conversation per thing.** Place kind `setup`, held by the main
   Bot, id `setup-<kind>-<id>`, kind one of `bot`, `plugin`, `skill`. It stands
   in the right column of that thing's page and is in no list of tasks or chats.
   What the owner writes goes in with a note only the Bot reads: what the thing
   is now, and for a plugin its setup guide.
2. **Changes are found by comparing.** The thing's state is kept when a message
   goes in and compared when the turn ends; a difference becomes a change with
   before and after, shown in the conversation. Undo writes `before` back where
   the present value still is `after`: all of it, or nothing when a part
   refuses. How the Bot made the change does not matter, and no command has to
   report it. Of a secret only a keyed digest is kept, so undo takes out a key
   that was put in, but cannot bring one back, and the card says so.
3. **Two ways to connect a plugin.** 启用 checks and turns it on without a Bot;
   when the check fails or something is missing, the setup conversation opens
   and starts. 让主 Bot 配置 opens it at any time, also to repair. On a Bot or a
   skill it opens the box and waits for what the owner wants.
4. **The contract gets `setup`**: `check`, an async function returning
   `prakta_sdk.Check(ok, text, account)`, and `guide`, a Markdown file for the
   Bot: what is needed, where to get it, how to tell that it works. Both are
   optional. A plugin with Workers is checked by its engine's own `check`. A
   check also runs while the plugin is off, so it can say what is there.
5. **A form in a question.** `ask_owner` takes `fields: {plugin_id, keys}`: the
   card shows those settings and secrets as the plugin's page does and saves
   them there, so a secret does not pass through the conversation. A key pasted
   into the conversation works as well.
6. **Coding engines use the machine's login** unless a key is filled in: no key
   means the owner's own config folder of that engine, a key means Prakta's own
   folder as before. The default model is the engine's own.
7. **noeta uses Prakta's models.** `PluginContext.models()` gives the connected
   model sources; the noeta engine offers those models and passes address, key
   and format of the one picked. On the server's machine it runs the command
   that ships with Prakta, elsewhere the installed one.
8. **What needs no account is on from the start**: model relay, noeta, memory
   tidy, slides and PDF. Everything else ships off. The relay is
   set up under 设置 → 模型.
9. **The way in covers the whole window** until a default model was picked, and
   never again: when a service is away later, the model picker says so. Address
   and key, then what was found on this machine, all picked. The default model is
   suggested by the server and can be changed there. No questions about the owner
   afterwards.
10. **The task list is by last start**, with a tab for the automations of all
    Bots. Pinned, then waiting, then the rest by
    when the owner or an event last set them to work. Finishing or looking does
    not move a row; it leaves seven days after it was finished, or when
    archived.
11. **Lists do not animate.** One thing moves at a time: the current step of the
    conversation that is open. The line under a running task changes at most
    every few seconds.
12. **A new Bot is made at once.** The owner says what it is for; the Bot exists
    from then on and its page fills in while the main Bot writes.
13. **One word per concept**, a noun for a thing, a state for a state, a verb on
    a button; no text explains what the label says. A test refuses the old
    phrases.
14. The routes for grants accept the owner token again. Approving a question
    still needs the owner in person.

## Plan

- [x] Contract: `schemas/api.yaml`, `schemas/plugin.schema.json`, SDK types
- [x] Setup conversations, changes and undo (server)
- [x] `prakta plugin` show, set, connect, disable, install, allow; the skills that teach them
- [x] Plugin checks, `connect`, and what was found on this machine
- [x] Fields in a question
- [x] Coding engines use the machine's login; noeta uses Prakta's models
- [x] Setup guides and checks for every bundled plugin; what is on from the start
- [x] Suggested default model
- [x] Task order and how long a finished one stays
- [x] Shell: setup pane on Bot, plugin and skill pages, changes with undo, fields card
- [x] Shell: plugin pages with two ways to connect, built-in ones apart
- [x] Shell: the way in
- [x] Shell: still lists
- [x] Terms across shell, plugins and server texts, with the test
- [x] Demo world and recording
- [x] Tried with real models: a Bot made and changed, Claude Code, Codex, noeta and GitHub connected, a chat plugin set up by the Bot as far as an account allows
- [x] `CONTEXT.md`, `docs/plugins.md`

## Acceptance criteria

1. On a fresh install, address and key are the only things typed before the
   first conversation; Claude Code, Codex and GitHub signed in on the machine
   are connected with one click and a Worker of each runs.
2. A noeta Worker runs on a relay model without anything filled in for noeta.
3. A wish typed beside a new Bot changes its instructions; what changed is shown
   and 撤销 brings the old text back.
4. Every plugin page has both ways to connect; 启用 on one that cannot be
   connected yet opens the conversation, which asks for what is missing and ends
   with a check.
5. A secret given in a question's field is in no conversation, log or recording.
6. A finished task that was looked at keeps its place in the left column; no
   list has a running animation, the open conversation's running line has one.
7. No old phrase is left (test), and all gates are green.

## Risks

- A coding engine on the owner's own config folder also runs the owner's hooks
  and plugins of that engine.
- What goes on after a turn ended (a command left running) is not among its
  changes; it shows in the page, without an undo.
- A weak default model sets things up badly; the check at the end and undo
  limit the damage.

## Progress log

- 2026-12-23: shaped with the owner; both engines answered on this machine's own logins without a key.
- 2026-12-23: server done. Changes are compared field by field, a Bot's own skills, memory, schedules and grants included; JSONB loses the order of keys, so a change takes the order of the state. The test of a turn has to wait for the turn-end hook, not for the last message.
- 2026-12-23: `suggested_model` never stays empty while there is a model: a list of unknown names gives its first.
- 2026-12-23: tried on a throwaway instance (own database and home, the machine's logins linked in): Claude Code, Codex and GitHub connected without typing anything, a Worker of each engine read, changed and committed a file. The home of such an instance must not be under `/tmp`: Codex then runs no command in its sandbox and asks for each.
- 2026-12-23: the owner's own chat accounts are found on the machine too, so the first run must not preselect plugins that bring a channel.
- 2026-12-23: tried with a real relay (28 models): a sentence beside a new Bot gave it instructions and a weekly automation in 11 s and undo took both back; a shared skill rewritten; news set up with a source that works in place of one that timed out; Telegram ends at a card for the token, Feishu at the page where the owner confirms the app. A noeta Worker failed with 404 on the relay's Responses endpoint, which the local stand-in had not shown; mended and it committed a file.
- 2026-12-23: a first review of server and plugins sent undo back: it took out a key the owner had typed later, stopped half way, and called a part restored that was not. Also mended: a message sent during a turn lost that turn's changes; a chat or automation taken from another Bot was deleted instead of returned; filling in a key cut off Workers under way; a Codex home named `~/.codex` was written to; checks of a plugin that is off left its code loaded.
- 2026-12-23: parallel test runs need a database each; two on one base collide over the `_gwN` names.
- 2026-12-23: a review of the shell found the first run coming back whenever the relay was away, its second step skipped with a single model, a setup conversation started twice by two clicks, slow answers leading the owner off another page, and a fields card that said 已填写 for nothing. Mended with a test each. A second review of the server found another Bot's automations missing from what is compared and forbidden actions lost by an undo; both mended.
- 2026-12-23: 连接 on a plugin became 启用: the dialog, the message, the switch and the state already said so.
- 2026-12-23: a third review of the server found undo writing through a link into the owner's own folder, and files and folders in each other's place never undone; both mended. The same swap in a Bot's folder had stopped the commits of all Bots (`git commit --only` fails on it), older than this work, mended in a commit of its own.
- 2026-12-23: tests that failed only under load were real races. A new conversation's task waited for its first message and that counted as the end of a turn, so what the first turn then changed was in no change card; and one conversation begun twice at once was refused with 409. Both mended.
- 2026-12-23: both reviews end in "mergeable". The last rounds were about links: a skill may be a link into the owner's own folder and is undone there, but a turn that puts such a link in place of a folder is not undone, since what is seen behind it is the owner's.
- 2026-12-24: the owner's trial: a read-only noeta Worker stopped on `sed -n` and its Bot spent half
  an hour not getting an answer through. `worker answer` only knew the owner's asks; it now answers
  whatever a Worker waits for (`/api/sessions/{id}/answer`). A read-only run is told no instead of
  waiting, a message to a waiting Worker leaves it waiting, a stopped one no longer gives stderr as
  its reason, and the shipped noeta goes before an older installed one. The ring of the open
  conversation turns.
- 2026-12-24: two more reviews of the answering ended in "mergeable". What they found: a refusal lost
  while the machine was offline, two answers racing, and a read-only run that never ended after a
  restart; all mended with a test. The owner agreed to merge and deploy.

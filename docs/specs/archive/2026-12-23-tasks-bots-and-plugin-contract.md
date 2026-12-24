---
status: done
created: 2026-12-23
owner: initxy
branch: tasks-and-plugins
---

# Tasks as the unit of work, editable Bots, one plugin contract

## Goal

Prakta should be the one place the owner's work happens. Today the shell lists conversations, hides how a Bot is changed, and knows its plugins one by one. Rebuild it around three things:

- **A task** is what the owner follows: one conversation, the Workers it started, and what came out of it.
- **A Bot** is a set of files and switches the owner can see and change in one place.
- **A plugin** only declares what it has. Every page is drawn from those declarations, so a new plugin needs no change to the shell or the server.

The owner approved a clickable demo of this design (kept outside the repo, fake data). Its look and flow are the reference; what it decided is written down here.

## Non-goals

- New service plugins (mail, calendar, monitoring). The demo uses them to show the contract; each is its own later change.
- Models of a relay inside Claude Code or Codex: those engines keep their own model settings.
- Plugins shipping code to the browser. They hand the shell data shapes, as today.
- Moving old data. Existing conversations stay readable; nothing is converted.
- Wiping the owner's installation. It happens when the new version is installed, after the merge; the owner decided it needs no backup.

## Context

- `things` attributes work to one root *message*, so a follow-up that starts a Worker becomes a second thing. A separate conversation can only be opened from the web (`Routing.start_web_task`); a Bot cannot open one.
- The agent runtime already takes a strength per agent file and per task (`effort`: low, medium, high, xhigh, max) and can change model and strength from the next call on (`change_config`). Prakta never sets it.
- On both OpenAI formats the runtime sends xhigh and max as `high`. On the Anthropic format it sends the level as asked.
- `Workers._check_effort` refuses a level that an engine's own model list does not name.
- Memory files are read from one flat folder; files in subfolders would never be recalled.
- Skills are given to the runtime as folders, and every enabled plugin's skills, MCP servers and extensions load into every Bot.
- `Asks.create_action_ask` already does "ask the owner, then run it once" for actions of the server's own blocks.
- Nothing stores what a task produced.

## Decisions

### Tasks

- **A task is a conversation of its own** (place kind `task`). All work rooted in it belongs to it: `things` attributes a cause inside a task to the task, not to the single message.
- **Each Bot has one permanent main chat** (`owner_dm`), the same one in every channel. A question is answered there. Work asked for there opens a task at once, without asking first, and leaves a card that follows the task's state.
- **Bots open tasks with the CLI**: `prakta task start --title … --prompt … [--project …]`. A Worker start from a main chat is refused with the hint to open a task. An approved start from a chat with outsiders opens a task too.
- **The result goes back where it was asked.** Asked in the web, the card changes. Asked in another channel, the Bot also answers there.
- **States**: waiting for the owner (an open ask in it or in one of its Workers), running, done and not seen, done. The left column shows only the first three, at most five; everything is under 任务 with search and filters. Scheduled runs are listed there and not in the left column.
- **今天** starts with open decisions, first one unfolded; 一件一件处理 shows one at a time. Below come running work, today's results and the views plugins put on that page.
- A task can be renamed, pinned, archived, marked unseen and handed to another Bot, which continues with its history.

### Right pane

- **The middle is for talking, the right for looking at one thing.** No output, Worker or plugin view → no pane. Nothing opened → 概况: goal, state, outputs, Workers, plugin views, memories used. Something opened → only that, with a way back. A task with one output that can be read here and no Workers opens it at once.
- A finished output opens by itself only while the pane shows 概况.
- A Worker opens there with its own conversation and input box.

### Outputs

- **`outputs` is a new block**: an output belongs to a task and has versions; files live under `<data_dir>/outputs/`. Bots and Workers add one with `prakta output add <path> [--title …] [--replaces <id>]`, 50 MB at most.
- Code changes are an output computed from the branch, not stored. They are there to be opened, folded per file, and never the focus.
- **Every kind takes comments the same way**: point at a place, write a sentence, send them together. They reach the task's Bot as one message naming the output, its version and each place; the answer is a new version, and the owner can go back to an older one. There is no comment store beyond the message.
- Built-in viewers: text and Markdown (select words, or correct them in place), HTML, images, diff. Any other kind shows name, size and download until a plugin opens it.
- **HTML runs in a sandboxed frame with an opaque origin**: no cookies, no access to the shell or the API. Its files are served through a short-lived signed path.

### Plugin contract (SDK `API = 2`)

A manifest declares five things, and no page or block may name a plugin. Actions, views, model sources and openers name the async function that runs them (`module:name`), so everything about a plugin can be read without importing it:

- **Fields**: what to fill in. New types pick a thing of Prakta instead of asking for its name: `bot`, `project`, `machine`, `model`, `chat`, `time`, and `list`. `scope: bot` makes a field one value per Bot. Secrets stay as they are.
- **Actions**: what can be done, with typed input, who may start it (owner, Bot) and whether the owner is asked first. Bots get them as tools; the owner gets the same action as a button wherever the plugin's rows or views show it. "Ask first" goes through `create_action_ask`.
- **Events**: what the plugin reports (`ctx.emit`). A Bot's rule is "when this happens, do that" and opens a task. The same event key fires a rule once, and a rule fires at most 20 times an hour.
- **Views**: what it shows and where: `home`, `page` (left column), `side` (beside a conversation). One `View` replaces `Card` and `Panel`. What an action returns is drawn in the message that ran it. Shapes added: facts, metrics, agenda, form; a row can carry actions and a body.
- **Brings**: engines, channels, jobs, skills, MCP servers, model sources and **openers**. An opener names file extensions and turns a file into a shape the shell draws; `pages` is a new shape for paged documents, with named spots that comments point at.

`API = 1` plugins are refused with a message that says what to change. Bundled plugins move over in this work.

### What a Bot may use

- **Grants are kept by the server** (`prakta.agent_grants`: Bot, plugin, action, off / ask / allow), not in the Bot's files. Changing them and running an action as the owner need a signed-in browser; approving one needs that or the owner's own chat on a channel. The owner token, which a Bot's command line sends, is refused. That is a rail, not a wall: a Bot that answers its owner runs with the owner's reach and could still sign in or write the tables. No row means the action's own default.
- The plugin's page and the Bot's page edit the same rows.
- A plugin switched off for a Bot takes its actions, MCP servers and skills away from that Bot. Skills can also be switched one by one.
- The existing audience rule covers actions: owner-only unless the action says otherwise, whatever is granted.
- Claude Code and Codex are plugins a Bot uses, not Bots.

### Bots

- The page has 聊天, 说明, 记忆, 能用什么, 群和私聊, 自动. The history of changes is in the ⋯ menu.
- **说明** is `SOUL.md` shown by its sections and saved back to the same file. Beside it the owner can try a sentence; asking there for a change proposes an edit to accept or refuse. Trying never opens a task.
- **The owner's identity is optional**: one `USER.md` for all Bots. A Bot can have its own words for who the owner is, as a section of its `SOUL.md`, and that section wins.
- **记忆** shows folders, newest, and not used for 90 days, with search over title and text. The folder is the `metadata.folder` field of a memory, not a directory, so recall keeps working. Two memories that contradict each other are shown side by side to keep one.
- Each recall or read of a memory is recorded with its task. That gives 用到的记忆 in 概况 (open one, correct it there) and "last used".
- The daily tidy also sorts into folders, merges duplicates and drops what is outdated; each change is a commit that can be undone.
- **群和私聊** replaces listing other people's conversations. It shows what needs a look (an open decision, an answer that probably missed), the chats this Bot answers in and when it wakes, and what people ask about. All conversations are one click away. "这句答得不对" writes a memory and can send a correction.
- An answer probably missed when the same person writes again and a one-shot call on the default model reads it as a repeat or a complaint. Nothing is called for people who write once. What people ask about is grouped by one call an hour.
- A Bot can be paused, copied and deleted. Deleting keeps its conversations and hands its chats to the main Bot. The main Bot can only be copied.

### Models and strength

- **Models come from source plugins** into one list for all pickers. The bundled source takes an address, a key and a format, reads the relay's own model list and reads it again every hour. Models the owner marks as usual come first; the rest are found by typing. A name two sources share is qualified with its source.
- **One box picks model and strength**: five strengths on top (低 中 高 极高 最高), models below, no explanations. It is the same in the main chat, a new task, a running task, a Worker, a Bot's page and settings.
- **Each level inherits until changed**: setting → Bot → task; for a Worker, its engine's setting. Changing the main chat's model changes the Bot's. A change applies from the next message.
- **Every strength is offered on every model.** It is sent as asked; when the upstream refuses it, the call is repeated with the nearest lower one and that is remembered for the model. The owner never sees the refusal. The same goes for engines: the nearest level replaces the error in `_check_effort`.
- The runtime sends xhigh and max as `high` on the OpenAI formats; Prakta sends the level as picked.

### Skills

- One page beside 插件 lists every skill with who wrote it (owner, a Bot, a plugin, Prakta) and which Bots use it. It is not a plugin, because plugins bring skills too.

### Shell

- **No simple and pro mode.** One view at a time, no tab strip. What pro mode offered stays reachable where it belongs: branch, merge and files from a task's code changes and from the project's page, terminal from the project's menu, trace from the task's menu, usage in settings.
- Left column: 今天, 新任务, tasks under way, Bots, plugin pages, projects, settings.
- Green is the Bot's side (doing, done), orange is the owner's turn. Red is only for something broken.
- Movement shows what changed: rows slide to their new place, answered decisions leave, replies appear as they are written. It can be switched off and follows the system's reduced-motion setting.
- Words: Bot, 任务, Worker, 插件, 技能. 助手 is no longer used.
- Notifications can be held at night; an ask marked urgent by its Bot still goes out.

### First run

- Without a model source the shell opens on connecting one. After that the main Bot asks what to call the owner, what they work on, which services to connect and which habits to keep. Every question can be skipped, and all of them at once.
- The questions are fixed text, not model calls. Answers are written to `USER.md`, shown beside the chat as they come. It can be run again from settings.

### Making a plugin

- 做一个插件 has the owner say what to connect; a Bot writes a local plugin through a bundled skill. The page shows its manifest and, beside it, the settings, views and actions it will have. It is switched on by the owner, with the existing trust warning.

## Plan

Work on one branch in a separate worktree, merged once at the end. Every step leaves the gates green.

- [x] Fix the two tests that fail under load (see Progress log)
- [x] SDK and schema: `API = 2`, field types, `Action`, `ctx.emit`, `View`, model source, opener, new shapes
- [x] Plugins block: load the new kinds, per-Bot fields, grants table and API
- [x] Runtime host: actions as tools, per-Bot skills, MCP servers and extensions, ask-first through asks
- [x] Rules on events, beside schedules
- [x] Move the bundled plugins to `API = 2`; GitHub gets merge and re-run actions, check and review events, its views
- [x] Models: source plugin, strength per setting, Bot and task, retry with a lower strength, worker levels
- [x] Send every strength unchanged on the OpenAI formats: a provider of our own over the runtime's, or a runtime release
- [x] Tasks: attribution, `prakta task`, main-chat card, report back, states, hand over
- [x] Outputs block, `prakta output`, signed serving, comments as one message
- [x] Memory: folders, use records, contradictions, tidy
- [x] Bots: pause, copy, delete; chats page data (missed answers, topics); proposed edits
- [x] Seed instructions and skills: when to open a task, how to add outputs, how to write a plugin
- [x] Shell: tokens, frame, left column, movement
- [x] Shell: today, tasks, task view, right pane, viewers and comments
- [x] Shell: Bot pages, skills, plugins, plugin workshop
- [x] Shell: model box, settings, first run
- [x] Opener plugin for slides, as proof that a new kind needs no shell change
- [x] Remove mode, tab strip and the replaced views and API
- [x] Mock data, unit tests, both e2e suites, screenshots at 1440 / 1100 / 390 px in both themes
- [x] Docs: `CONTEXT.md`, operations, plugin author guide

## Acceptance criteria

- Asking for work in the main chat, in the web and in a connected channel, opens one task without a question; every Worker and follow-up in it stays in that task; the result is reported where it was asked.
- A question in the main chat opens no task.
- A decision can be answered from 今天, from the task and one by one, and leaves all three at once.
- A document, a web page, an image and a slide deck each open on the right and take comments; sending them yields a new version, and an older one can be restored.
- A page produced by a Bot cannot read the shell's cookies or call its API (tested).
- Installing a plugin that brings a view, an action, an event and an opener shows all four with no change to shell or server code. A test plugin proves it in the real-backend e2e.
- Switching a plugin, an action or a skill off for one Bot takes it from that Bot's next message and from no other Bot; an ask-first action runs once, only after the owner agrees.
- A Bot's command line cannot change grants or approve an action, and an outsider cannot reach an owner-only action.
- With one model source connected, its models appear without typing a name. The main chat, a new task, a running task and a Worker each use the model and strength shown in their box, verified in the request sent.
- All five strengths can be picked on every model; against an upstream that refuses one, the reply still arrives.
- A Bot with 200 memories opens its page in under a second and finds one by a word in its text; the memories a task used are listed in its overview.
- 群和私聊 lists an answer the person complained about, and no conversation that went fine.
- On an empty data directory the first run ends in a working chat, also when every question is skipped.
- No text in the shell says 助手, and no shell or server code outside `plugins/` names a plugin.
- All gates green.

## Risks

- **Size.** Every block of the shell and most of the server change in one branch. The steps are ordered so the server side can be checked through API and CLI before the shell is rebuilt.
- **Whether a Bot opens a task is the model's judgement.** Refusing Worker starts from the main chat catches the costly miss; the rest depends on the seed instructions and needs trying with the owner's default model.
- **Which strengths a relay accepts is unknown** until it is tried with a real key. Some models take only some of them, and an upstream may ignore a level without saying so, which Prakta cannot see.
- **Actions run in the server with the owner's reach.** Grants limit what a Bot can start, not what a plugin's code can do; the trust warning stays.
- **Reading a deck needs a converter on the server.** Without one the slides plugin says so and the file stays a download.
- `web/shell/dist` of the main checkout is what the running service serves: never build this work there.
- Other installations with `API = 1` plugins lose them until those are updated.

## Progress log

- 2026-12-23: Design approved by the owner on the demo; implementation started the same day.
- 2026-12-23: Baseline on aecd3c7: two tests failed once while other work ran beside them and passed alone: `plugins/codex/tests/test_codex.py::test_a_changed_model_and_effort_reach_the_next_turn` (10 of 10 alone) and `AgentDocView.test.tsx` "Ctrl+S saves" (5 of 5 alone).
- 2026-12-23: Both unsteady tests fixed: the Codex double logged a turn after answering it, and the shell's tests gave async waits one second. Each passed repeatedly with every core busy.
- 2026-12-23: Tried a relay with six models. Its Anthropic format accepts all five strengths on all of them, and made-up ones too, so acceptance proves nothing there. Its chat format refuses `max` on two models with a clear 400; its responses format takes all five.
- 2026-12-23: Strength measured by reasoning length, one run per level: on the OpenAI formats four of six models think more the higher the level; on the Anthropic format none does. The bundled source therefore defaults to the OpenAI responses format when a relay has one.
- 2026-12-23: SDK, manifest, plugins block and runtime host done. A Bot's agent is built without what is switched off for it; sub-agent types are shared by all Bots, so there the tools are withheld per task. Sub-agents get no actions.
- 2026-12-23: The contract walk took 97 of the suite's 150 seconds because every match parsed the API file twice; parsing it once brought it to 11.
- 2026-12-23: Event rules done as a third kind of schedule. What a plugin reports is quoted in the message: other people wrote it.
- 2026-12-23: Found on the way: a service killed during a scheduled run could not start again, because the table refused the state `interrupted`. Fixed with a test.
- 2026-12-23: Every database test migrates from scratch, 0.3 s idle and over 1 s under load, mostly waiting for the disk. The test database no longer waits for it; an existing container keeps its old settings until it is made again.
- 2026-12-23: Models come from sources only; the tables keep what the owner marked and the highest strength an upstream took (tried again after seven days). The bundled source is `plugins/model_relay`: from an address with or without `/v1` it finds the list and the format by itself. Tried against a real relay: 28 models listed, low and max answered on both OpenAI formats.
- 2026-12-23: The strengths go out unchanged through two small adapters over the runtime's; no runtime release needed.
- 2026-12-23: Tasks done. A task is a conversation of place kind `task` (was `web_task`) and one thing of its own whose id is the task's. The tasks block keeps its own copy of the state, for listing, searching and paging. A Bot in a chat with others has no command line, so it gets a tool that asks the owner to open one.
- 2026-12-23: Cron schedules keep their one conversation per schedule; only event rules open tasks. The Tasks page therefore shows scheduled runs from the schedules, as the demo does.
- 2026-12-23: Found on the way: reading a thing stored its new state without telling anyone, so "done" could go unannounced; and a Worker between its end and its report left the work looking finished. Both fixed with tests.
- 2026-12-23: Outputs done on the server. Signed paths live under `/files/`, outside the API, and carry a `sandbox` policy in the response itself, so a page opened on its own is as cut off as one in the frame. A folder with an `index.html` is one output. Workers on the server's machine get the `prakta` command; for one elsewhere its Bot takes the file with `--worker`.
- 2026-12-23: What an owner corrects or restores reaches the Bot with their next message and wakes nobody; comments wake it. `branch_panels` stays until the shell that uses it is replaced.
- 2026-12-23: Memory done on the server. The runtime can have a model pick memories for each message; that costs one more call per message, so it is on only for a Bot whose index no longer fits into its prompt (200 lines or 25,000 characters). Reads by a plugin's scheduled job count as no use, or the daily tidy would keep every memory "used".
- 2026-12-23: The daily tidy now asks every Bot, but only one whose memories changed since it was last asked.
- 2026-12-23: Found on the way: deleting a file a Bot wrote in the same turn failed, because Git refuses a path it never knew. Fixed with a test.
- 2026-12-23: Pause, copy and delete done. A paused Bot takes no new work (messages of others wait as background, schedules and events are skipped); the owner still reaches it and tasks under way go on, because stopping them has a button of its own. A deleted Bot's id is never given again: its conversations are named by it. Its own rules go with it; unfinished tasks and chats go to the main Bot.
- 2026-12-23: Chats with others done on the server. A person's words are judged 20 seconds after they stop writing, and only when they had asked the Bot and it had answered; someone who does not call the Bot by name is judged only within ten minutes of its answer. Thanking for a later answer clears the mark by itself.
- 2026-12-23: Trying a Bot and having its instructions reworded are one call to its model each, outside any conversation and without tools. The proposal is the whole new text, compared and saved by the page, so nothing pending is stored.
- 2026-12-23: When to open a task and how to hand over a file is said by the server in every Bot's main chat and tasks, not in the main Bot's `SOUL.md`: a Bot the owner made needs it too, and nobody can edit it away.
- 2026-12-23: Writing a plugin has commands: `prakta plugin new` makes a small one that works, `check` and `try` run it outside the server, `reload` makes the server look again. A folder put into `plugins/` by hand or by a Bot now starts switched off whatever its manifest says.
- 2026-12-23: The shell is written anew rather than changed: all of `web/shell/src` that drew the old views is gone, and with it mode, tabs, targets, cards, panels, the things views and the quick tiers on both sides of the API. The bundled engines stay without a setting for their model list: the box reads it from the engine.
- 2026-12-23: What the demo had only drawn needed server parts: the owner's time zone (days and quiet hours go by it), quiet hours with asks marked urgent, notes a project gives to every task in it, a Bot's whole history with a way back, skills of all Bots in one list, monthly rules, settings a plugin marks as seldom changed.
- 2026-12-23: The slides plugin is the proof for openers: it came last and the shell did not change for it. Without LibreOffice it draws a `.pptx` from the places of its texts.
- 2026-12-23: `schemas/examples/` (hand-kept answers the mock ran on, 15,000 lines) is replaced by a recording of the demo world (`prakta-demo record`); a test holds it against the API. The mock on top of it is 420 lines instead of 2,100.
- 2026-12-23: Found by the unit tests: a menu did not give the focus back, a failed list request left a blank page, one silent step took three clicks to read.
- 2026-12-23: Found by the e2e against a real server, and by nothing before it, because the tests' world was kinder than the server: the shell did not listen to the `outputs` and `memories` topics, so a new version did not show by itself; buttons a view returns carried the plugin's short action name, which no list has, so none was drawn; model and strength were sent as a pair, so picking one after the other undid the first; on a phone going back left the task instead of closing what covered it; a plugin could not open a file that is plain text. All fixed, each with a test; the unit tests now drop frames of topics nobody listens to.
- 2026-12-23: The demo's seeded times could end hours in the future, depending on the machine's clock. They now end no later than now.
- 2026-12-23: The full gates found what the parts alone had not: what changed before the live connection was subscribed, or while it was gone (a laptop asleep), stayed old on plugins, outputs, memories, rules, chats, machines and projects. Every subscribe is now answered, with the data or with the word to read again; snapshots the shell ignored are gone.
- 2026-12-23: Looked at every page in three widths and both themes. Wrong rather than ugly: the usage chart drew all high days equally high; the trace of a demo task put the owner's words last; a Bot's page offered plugins that were not connected; on a phone an address naming what is open did not show it, and the plugin builder's parts lay on top of each other.
- 2026-12-23: Found by real tasks on a real relay. A Worker a Bot starts from its command line was booked as the owner's own, so the task counted as done while it worked; it is now part of the task, with a title the Bot gives. A server told to stop while a report had just ended spun for ever. Pages of PDFs and decks had no picture on a server with LibreOffice, because nobody put the address before the file names; the tests' pages had none. After a merge the merge button came back. What a Bot changed itself on a Worker's branch was not counted. All fixed, each with a test.
- 2026-12-23: A reply could stand twice on screen for a moment, streamed and recorded, and a page of entries on its way could hide what came live meanwhile. Both fixed with a test. One full-stack test took replies meant for another conversation when the machine was busy.
- 2026-12-23: Reviewed by three fresh readers. Server: a Worker that could not start left its task running for ever; a plugin's grants and models outlived it; a report could be lost or made twice around a stop. Shell: a menu inside a box could not be clicked, a refused save or a slip of the pointer cost what was typed, one bad value from a plugin blanked the page. None of it shows in a DOM without layers or in tests where every request succeeds, so boxes now have tests in a browser and each kind of refusal has one.
- 2026-12-23: Four more rounds of review. Server: an action that worked but whose answer could not be drawn counted as failed and could be run again; a note for the owner could be told twice. Shell: a slow save could overwrite newer words, a dialog could close over what was typed. Acceptance: a plugin's extension switched off for one Bot failed that Bot's running chats, because the runtime will not go on without an extension the chat began with; a silent stand-in now takes its place. The promise that a Bot cannot change its own grants was wider than the code, so the ordinary ways are refused and the text says what is left. A refused strength no longer keeps a higher one from the model. Notices held at night are shown in the morning. People in a group are listed each on their own row, and earlier ones also on a day nobody wrote.
- 2026-12-23: Left as it was before: a chat that ran with a plugin's extension loses one message once that plugin is switched off for everyone, or removed, and the server has restarted; it goes on with the next. No bundled plugin brings an extension.
- 2026-12-23: The owner clicked through it, found the login page out of line (fixed, now checked) and agreed to the merge, the narrower promise on grants included in what they were told. Verdict of all three reviews: mergeable. All gates green on 20ffe60.

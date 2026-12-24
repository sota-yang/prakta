---
status: done
created: 2026-12-24
owner: initxy
branch: bot-commands
---

# One table of commands for the CLI and the Bots' tools

## Goal

A Bot does what it does every day with a handful of tools, and everything else
with one command line whose words are the ones the owner sees. Both come from
one definition, so they cannot drift apart, and no text repeats what the command
line says about itself.

## Non-goals

- The HTTP API and the code keep `agent`, `schedule` and `binding`.
- No old command name is kept as an alias.
- The server's own commands (`serve`, `install`, `upgrade`, …) keep their names;
  units and `docs/operations.md` use them.
- No new right for a Bot: in a conversation with its owner it has the owner's
  reach already, in one with others it gets none of this.

## Context

- Nine modules parse, call and print by hand: 58 verbs with different words for
  one act (`read`/`show`/`collect`, `tell`/`answer`, `set`/`update`), nouns the
  owner never sees (`agent`, `workspace`, `binding`, `schedule`).
- A 12 KB skill repeats them; the setup prompt, three more skills, ten setup
  guides and two seeded texts repeat parts of it again.
- What a trial run showed: a Bot spent 125 model calls on looking after one
  Worker, since every step was a shell command it had to compose, and `tell`
  did not answer a question while `answer` did.
- `workers/extension.py` holds a second set of tools only the demo uses.
  `change_binding` is refused with others present and doubles a command
  elsewhere.
- noeta offers a Bot tools that cut across Prakta: `EnterWorktree`, and
  `SendMessage`/`ListAgents`, which reach other conversations behind its back.

## Decisions

1. **One table** (`prakta.commands`). A command is a noun, a verb, a line of
   summary, its parameters and one async function `run(here, **given) -> Reply`
   (`text` for reading, `data` for `--json`) written against the HTTP API.
   Parser, help and tools are generated from it.
2. **One client.** `httpx` over the network for the command line, over the app
   itself (ASGI) for a tool. So a tool is the command, with the same checks and
   the same words.
3. **Tools**: `start_task`, `start_worker`, `send_message`, `check_progress`,
   `stop_work`, `hand_over`, next to `ask_owner`. Only for a conversation's own
   task (no sub-agent), never with others present. By place: `start_task` not in
   a task; `start_worker` and `hand_over` not in a main chat; none beside a page
   (`setup`).
4. **`send_message` to a Worker that waits answers it.** A question takes any
   text or an option's label, never its number; a permission takes allow or deny
   first. What a task asked its owner is not answered by it.
   `check_progress` says what it waits for. A Bot never polls: the report comes
   by itself.
5. **Nouns are the owner's words**: task, worker, project, branch, output, ask,
   conversation, bot, plugin, skill, automation, channel, model, machine. Verbs:
   `list show create update delete`, and where that says less, one that fits
   (`start send stop add scan commit pr merge get answer allow enable disable …`).
   A thing is named by one id in first place; a branch is `<project>/<branch>`,
   a chat without a Bot `<channel>/<chat id>`.
6. **Help is the manual.** `prakta` prints one page; `prakta <noun>` every
   command of the noun with its parameters. The setup conversation's list is
   printed from the table.
7. **Skills say how to judge.** `prakta-cli` goes; `prakta-bots`,
   `prakta-conversations` and `prakta-plugins` name no syntax the help has.
   Seeded texts an owner did not edit follow (skills and the review Bot's
   instructions).
8. **`prakta` by its name.** The server puts a folder with only `prakta` in
   front of the PATH its shells get. Workers keep `"$PRAKTA_CLI"`: their engine
   has a PATH of its own.
9. **Between Bots and chats** `tell_agent` becomes `tell_bot`; `post_to_chat` is
   offered only where there is a chat; `change_binding` goes.
10. **noeta's tools that cut across** (`EnterWorktree`, `ExitWorktree`,
    `SendMessage`, `ListAgents`) are withheld from Bots and their sub-agents.
11. The second set of Worker tools goes, with the approvals only it asked for.
    The demo's task uses the new tools; its older chats, which start Workers
    where Prakta no longer lets a Bot, keep a small tool of the demo's own.
12. A Worker has the command line and no tools of Prakta, so a text that reaches
    one names `"$PRAKTA_CLI" …`, not a tool.

## Plan

- [x] Table, client, parser and help, with the commands of all nouns
- [x] Tools from the table, where they are offered, the in-process client
- [x] `tell_bot`, `post_to_chat` only with a chat, `change_binding` gone, noeta's tools withheld
- [x] Second set of Worker tools and its approvals gone, demo moved over
- [x] Prompts, skills, seeded texts, setup guides, plugin prompts; `prakta` on the PATH
- [x] Old modules gone, tests moved, docs and `CONTEXT.md`
- [x] Gates, fresh-context review, trial instance

## Acceptance criteria

1. `prakta` prints one page naming every command; `prakta <noun>` its parameters;
   an unknown noun or verb says which there are and exits with 2.
2. A test fails when a command's parameters and its function disagree, when a
   tool offers a parameter its command lacks, or when a skill, prompt or guide
   names a `prakta` command or option that does not exist.
3. In a main chat a scripted Bot opens a task with `start_task`; in the task it
   starts a Worker, answers its question with `send_message`, reads it with
   `check_progress`, and hands a file over: no shell command among them, and the
   shell shows the same as with the commands.
4. None of the tools is offered to a sub-agent or in a conversation with others;
   by place as in decision 3.
5. No file outside `docs/specs/` mentions a removed command, tool or skill.
6. An installation with the old seeded texts has the new ones after a restart,
   and one the owner edited is left alone.
7. All gates green; the trial runs a real task with a real Worker by tools alone.

## Risks

- A Bot's own memory may name an old command: the error says which nouns there
  are, one step to mend.
- A tool's text costs tokens in every call: descriptions stay to a few lines.

## Progress log

- 2026-12-24: spec written after the trial of the guided setup; the owner agreed
  to the shape (tools for the daily acts, one command line in the UI's words, no
  aliases, `prakta-cli` gone).
- 2026-12-24: everything but the review and the trial is in. Tests found: a title
  the table asked for and the function did not; a guide that named an old command;
  an owner's own Worker told to use a tool it does not have. The shell names the
  tools in words (开任务, 派 Worker, …) instead of 调用工具.
- 2026-12-24: all gates and both browser suites green. Friction: whether the
  recorded demo shows an unread mark hung on the hour of recording (now said
  outright), and a test's machine could be the connection `join` was closing.
- 2026-12-24: two fresh-context reviews, both "revise". Mended with a test each:
  a stopped turn left a Worker nobody followed; `stop_work` on a task left its
  Worker at work; a Bot could be given an effort its model does not know, and
  `bot create --effort` was dropped; a number was taken for an option's place; a
  branch by its shown name was refused; noeta's withheld tools were still
  announced; packing a folder held the server up; conversations older than the
  kept kind had no tools; a channel without its chat matched any rule. Left: the
  demo has no scene of `ask_for_task`, and noeta's own texts still name
  `SendMessage`.
- 2026-12-24: trial with a real model and a real Worker: a task started its
  Worker, answered its question and handed a page over by tools alone, the shell
  used only to read and check the code. A main chat whose history holds the old
  skill tried old commands first and was put right by the errors.
- 2026-12-24: both reviews again: one "mergeable", one "revise" for two things
  the mending brought. Stopping a task went from one Worker to the next, so its
  Bot could start another meanwhile and one refusal left the rest at work; it now
  stops them side by side, looks again and names what goes on. A git setting meant
  for one `diff` reached the repository's own hooks. Friction: a plugin's test
  failed when another in the same process had unloaded its modules. Known: the
  result of a stopped task is the last thing said in it, maybe a Worker's half
  sentence, and it counts as done.
- 2026-12-24: third review, "revise": the looking again took a task that waits for
  its owner for one that goes on, and missed a Worker whose branch was still being
  made. Stopping a task is one request to the server now (`POST
  /api/tasks/{id}/stop`), which knows both: the Bot's turn ends first, a start
  under way comes to nothing, and what the Workers say of their end waits for the
  Bot's next message instead of waking it. Known, and older than this: a task
  whose Bot has a sub-agent at work counts as done until that one reports.
- 2026-12-24: fourth review of that: a start with a named branch still got through
  (its branch was made before the start was counted), a machine that is away held
  the stop up, and a Worker that had just ended still woke the Bot. All three
  mended with a test. It also found that no Bot could use a plugin's action: older
  than this branch, mended on its own.
- 2026-12-24: the last review ended in "mergeable". The owner tried it and agreed
  to merge, deploy and start with empty data.

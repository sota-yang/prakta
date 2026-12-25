---
status: done
created: 2026-12-24
owner: initxy
branch: feat/readable-tasks
---

# A task's conversation shows its result, and read-only Workers can read

## Goal

Whoever opens a finished task sees what was asked, that work was done, who did
it, and the answer. A read-only Worker runs any command that reads, and nothing
it runs can write. A task runs for as long as a Worker or sub-agent of it does.

## Non-goals

- How a chat with others looks: what its people saw stays as it is.
- Claude Code's read-only runs; its sandbox needs a program (`socat`) that is
  not on every machine.
- A new kind of plugin for skills: only where they are listed changes.

## Context

What one real task showed ("have Workers look at the project, compare it with a
similar product"):

- The Bot wrote the whole answer, then a memory, then "saved to memory". The
  shell folds all but the last message of a turn, so the answer was in no place
  the owner would look; `task.result` was "saved to memory" too.
- Each Worker's report woke the Bot, so the thread was four folds, three report
  lines and four remarks around one answer.
- 57 commands of the read-only noeta Workers were refused: plan mode runs only
  what it can prove from the text to be reading, and nobody is there to ask.
  Plan mode also wants a plan file, which such a run may not write; one Worker
  stopped to ask what to do about that.
- A second task was listed as done while four sub-agents of its Bot worked.
- `start_worker` was refused twice for not naming the only project there is.

## Decisions

1. **The server says which message is an answer** (`SessionEntry.answer`, on a
   reply of the conversation's own Bot or Worker): what a turn ended with while
   nobody the Bot gave work to was still at it, what leads to a question, any
   reply at length (a heading, a table, or 400 characters), and the round's
   result. Notes to memory and handing a file over do not come after it. A
   report or notice that wakes the Bot goes on with the same round.
2. **A result is what was said once everybody was back**, with what later wakes
   added. A reply at length counts for more than a short one: the result starts
   with it, also when it did not wait for the last to be back. It goes into the
   overview, the lists and the conversation that asked.
3. **One round, one line of work.** Everything but answers, questions, outputs
   and the card of the Workers is in it, reports and remarks too. A chat with
   others keeps every message. What the owner or a Bot tells a Worker after its
   start is kept with the run (`told`) and stands in its conversation.
4. **Calls that failed are not counted as done** for Prakta's own tools.
5. **Read-only noeta runs in the command sandbox** with no path to write but
   its temporary folder, in `default` mode instead of `plan`, as Codex's do.
   This needs a noeta that lets settings close the working folder (1.2.7); an
   older one keeps plan mode. Where a machine has no sandbox, what needs asking
   is refused as before. Its commands have no network either: with the owner's
   logins on the machine a request can merge or post. The engine's own web tools
   read the web.
6. **Running includes sub-agents**: a conversation is busy while an agent it
   started in the background is.
7. **Both side columns can be dragged**, by mouse and by keyboard; the width is
   kept in the browser, one for looking at things and one for reading.
   A double click puts it back.
8. **Skills are listed among the plugins**: the built-in one under 内置, those
   the owner or a Bot wrote in a section of their own, those of a plugin on its
   page. `#/skills` opens the plugin page; the left column has 插件 only.
9. **`start_worker` takes the only project**, else that of the Workers this
   conversation started before.

## Plan

- [x] Mark answers; results from them
- [x] Thread: one line of work for a round
- [x] Busy while sub-agents work
- [x] `start_worker` project; what Bots are told about tasks
- [x] Read-only noeta in the sandbox
- [x] Column widths
- [x] Skills among the plugins
- [x] Look at every page again; `CONTEXT.md`

## Acceptance criteria

- The two real tasks, shown by the new code, have their answer in the thread, in
  the overview and in the lists; the second counts as running until its
  sub-agents reported.
- With a noeta from 1.2.7 on, a read-only noeta Worker runs the 57 refused
  commands without a refusal, except what needs the network or the owner's
  services, and cannot create a file in its folder, the repository or the home
  directory. The pin moves when that noeta is released.
- Both columns can be dragged, and keep their width after a reload.
- `scripts/check.sh` is green.

## Risks

- A remark longer than 400 characters stays visible. That costs a little room;
  a hidden answer costs the result.
- The sandbox needs `bwrap` (Linux) or Seatbelt (macOS).

## Progress log

- 2026-12-24: found in the owner's own tasks; baseline `check` run first.
- 2026-12-24: the read-only run needs a change in noeta (its sandbox always left
  the working folder open to writes); both sides are written, and a real trial
  with the changed noeta ran every reading command and wrote nothing.
- 2026-12-24: choosing a Worker's report like a task's result was dropped: the
  engine itself says which text is its final one.
- 2026-12-24: friction: the demo world can only be recorded when it is afternoon
  in its time zone, or half of its day is yesterday. Recorded on a shifted clock.
- 2026-12-24: friction: a comparison of permissions left endless commands
  running, filled the disk and broke one write of the owner's instance.
- 2026-12-24: review: revise. What a Bot said after a notice belonged to no
  task (older than this change, and the second real task's very case); a short
  final answer was hidden by a later wake; a stop took a message sent meanwhile
  with it. Decisions 1 and 2 rewritten, each finding has a test.
- 2026-12-24: noeta 1.2.7 is pinned, so a read-only noeta Worker runs in the sandbox.
  Merged together with `feat/bot-tools-and-feishu`, on the owner's word.

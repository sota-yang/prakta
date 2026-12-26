---
status: done
created: 2026-12-25
owner: sota-yang
branch: context-and-trace
---

# The trace of a task

## Goal

执行过程 answers two questions about a task: what happened, in what order, how long each part took and what failed; and what a Bot had in front of it when it decided something. The first page did neither: 41 steps with up to 180 tool lines each, no duration, no failure, no thought, no token count, and nothing about the context.

## Non-goals

- Main chats, group chats and automations get no entry to the page. The route takes any conversation, so adding one later is a menu entry.
- The context of a Worker's model calls: it is the engine's own, and the engines do not report it.
- Sending a past call again, editing a context, comparing two calls.
- Exporting traces to another tool.

## Context

- noeta records every model call, its token counts, every tool call and every note it put into the conversation. It rebuilds the next request of a task (`Runtime.preview`); a past one is the same fold, stopped at that call.
- What a call was sent has three parts: the system prompt, the tools and the messages. The messages come from the log. The system prompt and the tools come from the Bot as it is now.
- A Worker's events have times, tools and, per model call, token counts.
- `ThingTrace`, its lanes and `raw_entries` have the old page as their only reader.
- `GET /api/sessions/{id}/context` has no reader, and gives no window for a relay model whose reply names another model.

## Decisions

The owner asked for what was recommended, so these are recommendations taken as given.

- 2026-12-25: the unit is the model call. A call's row has its number, its size, its length and what it said; under it are the tools it called. A Worker stands under the call that started it, with steps of its own.
- 2026-12-25: what people, Bots and Workers said, questions, hand-overs and stops are rows between the calls, taken from the conversation's own entries, so both views word them alike.
- 2026-12-25: rows are folded. A row says how many of its tools failed; 只看失败 leaves the failed steps and what they are part of. Full input and output are fetched when a row is opened.
- 2026-12-25: a call has 上下文 as its first fold, then 思考和回复, then its tools. 上下文 says how large the call was by the provider's own count, and what filled it by kind (instructions, tools, memory, skills, messages, the Bot's replies, tool results, summary, notes), each with its text. The shares are estimates and are called so.
- 2026-12-25: the page says that the messages are those of the time and the system prompt and tools those of now. Checking noeta's `request_hash` instead was rejected: the hooks that finish a request can call a model.
- 2026-12-25: above the rows stands one bar per call, as high as its context, with the cached part set apart. Growth, a summary and a lost cache are seen there; a bar leads to its call.
- 2026-12-25: for a model noeta does not know, the page gives the size noeta assumes and calls it the default. A size its source reports is not passed on to noeta yet, so it is not the one summaries go by.
- 2026-12-25: the trace is read again every few seconds while the task is not done or a step runs, not pushed: it is open rarely and by one person.
- 2026-12-25: in 只看失败 the way to a failed step is open and shows nothing else; the failed steps themselves are folded, so that thirty of them are a list.
- 2026-12-25: noeta's sub-agents get no steps of their own: Bots cannot start them any more. One old task has four; its totals count them.
- 2026-12-25: the old lanes, `GET /api/things/{id}/trace`, `raw_entries` and `GET /api/sessions/{id}/context` are removed. Who a thing passed through (`chain`) stays.

## Plan

- [x] `noeta_host.context_at(task_id, seq)`: the parts of a past call
- [x] `sessions/trace.py`: steps of a conversation or a Worker, and one step in full
- [x] Routes and `schemas/api.yaml`; the old trace and `/context` removed
- [x] The page, its styles and tests
- [x] Mock world recorded again
- [x] `CONTEXT.md` and the README's picture of the trace
- [x] Tried on a copy of real data, desktop and phone widths, light and dark

## Acceptance criteria

- For a task whose Bot called tools, failed one and started a Worker, the trace lists each model call with duration and tokens, each tool under its call, the failed one marked, and the Worker with its own steps under the call that started it.
- A tool's row opened shows its whole input and output.
- A call's context opened on a past call lists the messages up to that call and none after it; its parts add up to its estimated size; memory, skills and `USER.md` are parts of their own.
- After a summary, a later call shows the summary in place of what it replaced; an earlier call still shows what was replaced.
- A task handed over or continued shows all of its segments.
- Totals include the Workers.
- `scripts/check.sh` is green.

## Risks

- A long task has hundreds of calls. The list carries one line per step; texts and contexts are fetched one at a time.
- noeta's fold is internal to it: `context_at` lives in one file with tests against real noeta, so an upgrade that changes it fails there.

## Progress log

- 2026-12-25: spec written. The live data has 1298 model calls and 51 summaries; the model's window is unknown to its relay, so 128k is assumed.
- 2026-12-25: tried on a copy of the live data. The longest task (358 calls, 545 tools, 1081 steps) is read in 0.17 s, a context in under 0.25 s. The estimate of a context is 15 to 30 % below the provider's count. The page shows at once the 28 refused commands of a Claude Code Worker with the reason, the four summaries, and the calls that lost the cache.
- 2026-12-25: with hundreds of calls a column is thinner than a pixel, so the chart finds the call by the pointer's place, not by element.
- 2026-12-25: review in a fresh context: revise. Fixed, each with a test: a call that came back after a retry counted as failed and lost its reply (the retry is now a note under it); of several Workers at once, a later one stood inside an earlier one; the page stood still while only a Worker worked; a Worker whose process vanished showed a tool running forever. Found and fixed beside the trace: the next run of an automation cut off one whose Worker had not reported yet; a failed write kept a Claude Code Worker in `auto`.
- 2026-12-25: second review: the fixes hold; an automation's run was still cut off while it waited for an answer or a task. Every way something comes back to it now keeps it, each with a test. `scripts/check.sh` green. Mergeable.

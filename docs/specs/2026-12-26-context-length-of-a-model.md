---
status: active
created: 2026-12-26
owner: sota-yang
branch: bot-fixes
---

# The context length of a model

## Goal

A Bot uses the whole context its model has. noeta takes 128,000 tokens for every model its own list does not have, and summarizes at about 98,000; a length a source reports reaches neither noeta nor a noeta Worker, and where none is reported the owner cannot say it.

## Non-goals

- The context of Claude Code and Codex Workers: the engine's own.
- noeta Workers on a Claude model noeta does not list: the file cannot say how it thinks, and noeta would ask for it as for the oldest ones.
- Changing the length of a model noeta lists.
- Asking a model for its length by trying.

## Context

- noeta adds a model to its list once per process and neither changes nor removes it (`register_models`). The row object stays the caller's.
- A row also decides whether pictures are sent, how thinking is asked for and which output limit is sent, so a row that says only the length must leave these as they are for a model without one.
- A noeta Worker is a process of its own. It reads further models from the file `NOETA_MODELS_FILE` names.

## Decisions

- 2026-12-26: noeta's list goes first, then what the owner entered, then what the source reports; otherwise the length is unknown and noeta's assumption holds.
- 2026-12-26: the owner enters it per model in Settings → Models, in tokens, from 10,000 to 10,000,000; an empty box is back to what is known without them. A model in noeta's list shows its length and cannot be changed.
- 2026-12-26: `prakta.models` keeps the rows it added and changes their length in place, so a change applies from the next model call. A new noeta release with a call for it was rejected: a release needs its own sign-off.
- 2026-12-26: a length can be typed as 256000, 256K, 1M or 100 万.
- 2026-12-26: the trace says 默认 only while the length is unknown, and leads to the settings from there.

## Plan

- [x] `prakta.models`: the length of a model, where it comes from, noeta told of it; migration
- [x] Route and `schemas/api.yaml`; the trace asks `prakta.models`
- [x] noeta Workers: `ConnectedModel.context_window`, `NOETA_MODELS_FILE`
- [x] Settings page, trace, mock world
- [x] `CONTEXT.md`

## Acceptance criteria

- With 1,000,000 entered for a model noeta does not list, its next call is planned for 1,000,000 tokens, without a restart and after one; emptied, for 128,000 again.
- A length reported by a source is used without the owner doing anything; one the owner entered goes before it.
- Pictures, thinking and the output limit are asked for as before the length was known.
- A noeta Worker on such a model summarizes by the same length.

## Risks

- A length larger than the real one: calls fail once a conversation outgrows it. The page says so where it is entered.

## Progress log

- 2026-12-26: a row with the model's real id changes how noeta asks a Claude or GPT model it does not list to think; the rows name no vendor, and a test compares the requests with and without one.


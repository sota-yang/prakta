---
status: active
created: 2026-12-26
owner: sota-yang
branch: bot-fixes
---

# The context length of a model

## Goal

A Bot uses the whole context its model has. noeta takes 128,000 tokens for every model its own list does not have, and summarizes at about 98,000; a length a source reports does not reach the Bots, and where none is reported the owner cannot say it.

## Non-goals

- The context of Claude Code and Codex Workers: the engine's own.
- A length the owner entered on a noeta Worker whose model noeta does not list but knows the vendor of: every Claude model, and a GPT one over another format than Chat Completions. The file cannot say how such a model thinks, and noeta would ask for it as for the oldest ones.
- The output limit of a noeta Worker whose model's length the owner entered: it is what noeta assumes, also for a summary's second attempt and where the endpoint's own list gives a higher one.
- Changing the length of a model noeta lists.
- Asking a model for its length by trying.

## Context

- noeta adds a model to its list once per process and neither changes nor removes it (`register_models`). The row object stays the caller's.
- A row also decides whether pictures are sent, how thinking is asked for and which output limit is sent, so a row that says only the length must leave these as they are for a model without one.
- A noeta Worker is a process of its own. It reads its endpoint's list of models by itself, with lengths and output limits; a row in the file `NOETA_MODELS_FILE` names goes before that list and has to give an output limit too.

## Decisions

- 2026-12-26: noeta's list goes first, then what the owner entered, then what the source reports; otherwise the length is unknown and noeta's assumption holds. noeta's list is asked by the source's own name of a model, also where Prakta calls it `<source>/<name>`.
- 2026-12-26: a reported length under 10,000 counts as none: some lists give thousands.
- 2026-12-26: a noeta Worker is told only what the owner entered, with the output limit noeta assumes.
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
- Pictures, thinking and the output limit are asked for as before the length was known, by a Bot over every format; by a noeta Worker the owner's length is told to, but for what Non-goals says of its output limit.
- A noeta Worker is told the length the owner entered, but for the models named under Non-goals.

## Risks

- A length larger than the real one: calls fail once a conversation outgrows it. The page says so where it is entered.

## Progress log

- 2026-12-26: a row with the model's real id changes how noeta asks a Claude or GPT model it does not list to think; the rows name no vendor, and a test compares the requests with and without one.
- 2026-12-26: a first review found the noeta Worker's file wrong for OpenAI's reasoning models and in the way of its endpoint's own list, a listed model of a second source not recognized, and a summary's second attempt without more room; all changed, each with a test.
- 2026-12-26: a second review found that a row has to fit two sources with a model of one name; it says nothing of OpenAI's reasoning models any more, `_Chat` names their output limit itself.


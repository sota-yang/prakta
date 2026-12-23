---
status: done
created: 2026-12-23
owner: initxy
branch: simple-and-pro-ui
---

# Simple and pro modes, a flat sidebar, real model choice

## Goal

The web shell costs too much to use: two trees to read, tabs to manage, a right pane that opens on its own, plugin pages that look like settings dumps, and a model picker that is disabled or offers three efforts. Rebuild the shell around "say it, watch it, answer it", with a pro mode for people who want branches, commands and terminals, and let every engine offer the models and efforts it really has.

The owner approved a clickable demo of this design; its look and flow are the reference.

## Non-goals

- Changing what Bots and workers can do, or the approval rules.
- A model override per Bot conversation: a Bot's model stays one setting of that Bot.
- One plugin per service: `telegram` / `telegram_own` stay two plugins and only share a tile.
- New market entries; the page shows what the market has.
- Enforcing a plugin's stated limits: the trust warning stays the truth about third-party code.

## Context

- Engines know their models: Claude Code answers the stream-json `initialize` control request, Codex answers `model/list`. Neither costs a model call.
- Both engine processes exit when a turn ends and are resumed for the next message, so a new model can be passed at that point.
- Our own effort lists stop at low / medium / high in four places and drop what engines report.

## Decisions

- **Mode** is `simple` (default) or `pro`, saved with the appearance setting so it follows the owner across devices. It only changes what is shown; every feature stays reachable in pro.
- **Centre tabs** exist in pro only. In simple mode there is one view at a time and Back goes back; views with unsaved edits stay open underneath.
- **Models come from the engine.** `Worker.check` reports them with name, description, efforts and default effort; the workers block keeps the last report of each machine and refreshes it when a machine connects. `Worker.models()` is the fallback before the first check.
- **Efforts are one ordered list** (`minimal … ultra`) in the SDK. A model names the ones it supports; the server rejects others for that model.
- **Contract:** `Worker.models` (objects) replaces `model_choices` and `effort_choices`.
- **Changing model in a coding conversation** applies from the next message (`PATCH /api/sessions/{id}` → `Run.configure`). A model of another engine cannot continue the engine's session, so the next message opens a new conversation on the same branch.
- **Quick tiers** 快速 / 均衡 / 深入 are settings (worker + model + effort). Unset ones come from the default coder: the model its plugin marks for that tier, else its default model at low / medium / high.
- **自动选助手** is one call to the default model with the Bots, their descriptions and the projects as choices (`POST /api/sessions/target`). It runs after a pause in typing so the owner sees who will take it before sending; without a model, or with an unusable answer, it is the owner's assistant. It only picks; starting stays the normal path.
- **Plain explanation of each changed file** comes from the agent that made the change: its branch note asks for a closing `changes` block, which the shell lifts out of the message into the result card. No extra model call and no code sent to another provider. Without the block the card shows paths.
- **Open asks dock above the composer** instead of sitting in the timeline; answered ones stay in the timeline.
- **The right panel opens only when the owner opens it**, offers only tabs with content, and remembers its state per conversation. This replaces the width-based auto-open policy.
- **Plugin manifests** gain `examples`, `abilities`, `limits` and `service`; plugins with the same `service` share one tile and page.
- **One word, 助手,** for Bots and coding agents in the shell, and in every text the server writes for the owner. The message prefix `新建 Bot：` stays: the seed skill and existing conversations key on it.
- **Change counts are kept by the workers block.** It recounts a branch at most every 10 seconds while a run edits, and once when it ends, so the result card, the 改动 button and the sidebar need no diff.
- **The model named in a plugin's settings is always offered, as the default**, also when the engine does not list it: a relay has its own names. The shell itself never starts from a default that is missing from the list.
- **A check that gets no model list keeps the last one.** `Worker.check` reports no models when the engine did not answer. The machine list serves what was last checked and never asks an engine.
- **Simple mode names work by its title** (the owner's, else its newest conversation's) and the default branch as 主分支. A base other than the default is still named, so a stacked merge cannot be mistaken.

## Plan

- [x] SDK: ordered efforts, richer `ModelInfo`, `Run.configure`
- [x] Claude Code, Codex and noeta workers: discovery, tiers, configure
- [x] Workers block and API: remembered models, contract, effort validation, session model change
- [x] API: appearance mode, quick tiers, conversation target, manifest fields
- [x] Bundled manifests: examples, abilities, limits, service
- [x] Shell: tokens, frame, mode, sidebar
- [x] Shell: model picker, composer, home
- [x] Shell: conversation, docked ask, result card, right panel
- [x] Shell: plugins, assistants page, settings
- [x] Mock data, unit tests, e2e and e2e-real
- [x] Screenshot pass: 1440 / 1100 / 390 px, both modes, both themes

## Acceptance criteria

- Simple mode shows no branch names, no tab strip, no terminal; switching to pro shows them without a reload, and the choice survives a reload.
- The sidebar is one list grouped by needs-you / running / date; pro can regroup by project or assistant. Every conversation the old trees reached is reachable.
- On this machine the picker lists Claude's and Codex's own models with their own efforts, and a run starts with the chosen pair.
- Changing model or effort in a coding conversation is used by its next message; picking the other engine opens a new conversation on the same branch.
- Typing a coding task with 自动 shows the chosen assistant and project before sending; with no model configured it falls back to the owner's assistant.
- An open ask can be answered from home and from above the composer.
- The right panel never opens without a click, and shows only tabs with content.
- Plugin pages: broken ones first, one tile per service, a page with examples and abilities, connect with the trust warning.
- All gates green.

## Risks

- `initialize` and `model/list` are engine protocols that may change: discovery failures fall back to the built-in list and never fail a check.
- Agents may skip the `changes` block; the card must read well without it.
- The shell's tests assert old wording and structure; they are updated to the new behaviour, not deleted.

## Progress log

- 2026-12-23: Baseline gates green on main (355e15e). One pytest e2e fixture (`test_full_stack`) flakes when run beside the other gate groups; alone it passes.
- 2026-12-23: Checked both engines answer model discovery without a model call (Claude Code 2.1.354, Codex 0.167.2).
- 2026-12-23: Backend, contract and manifests done; Python suite green. Friction: `tests/spec/generate_examples.py` had drifted from the committed examples (it dropped two files and the `sha256` fields); the generator now emits them.
- 2026-12-23: Shell rebuilt against the demo. Left out of it: attaching a file (the server has no upload endpoint), the j/k/1-9 home shortcuts and the canned starting prompts. A coding conversation opens in its workspace view, which has the same layout as a chat plus the branch header.
- 2026-12-23: Found by the real-backend e2e: nothing updated a branch's change counts after a run (only a merge request, PR or commit did), so the result card never appeared. The workers block now counts them.
- 2026-12-23: Found by the mock e2e and fixed: opening a file from the right panel closed the panel; a waiting run could not be stopped from the workspace menu; uninstalling a plugin failed on the empty 204 reply.
- 2026-12-23: Merging in simple mode commits leftover changes first, because that mode has no commit step to point at.
- 2026-12-23: Friction: `prakta.service` on this machine serves `web/shell/dist` of the checkout, so builds and gates ran in a separate copy. Not updated: `web/shell/visual/compare.mjs` still scores against the prototype this design replaces.
- 2026-12-23: Not exercised: a paid run against the real Claude Code and Codex with a chosen model and effort. Discovery was checked against both; the start and resume arguments are covered by plugin tests.
- 2026-12-23: First review: revise. Fixed: coding agents shown as not installed on a real server (the machine list carried no installs, only the example did); switching to a model without efforts was refused; branch names in simple mode's titles and confirmations; no text field on home for a question without options; read-only sticking to a new branch unseen; the picker promising the next message while a turn runs; a failed discovery dropping the last model list; engines checked one after another; an effort without a model going unchecked; the panel opening by itself after an edit request.
- 2026-12-23: Second review: revise. Fixed: simple mode's branch menu listed names; a worker reloaded with new settings kept the model list of the old ones. Third review: mergeable, all criteria met. Left to do on merge: archive this spec, and one paid run per engine with a chosen model and effort.
- 2026-12-23: Owner approved the merge to main and the deployment.

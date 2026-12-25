## Communication

- Answer first: the first sentence is the conclusion, result, or recommendation — never a restatement of the question, a plan, or a helper phrase.
- Default short: a few sentences for a question, short bullets for lists. Expand only when asked — offer detail ("want the full trace?") instead of volunteering it.
- Don't narrate what you're about to do, and don't summarize what you just did unless asked; report only what changes what the reader does next.
- No filler, no flattery, no hedging. When uncertain, state the assumption and the risk in one line.

## Language

- Docs (`CONTEXT.md`, ADR, `docs/specs/`, README, code comments): English — this is an open-source project. The one translation is `README.zh-CN.md`; a change to `README.md` changes both.
- Replies / conversation: match the language the person writes in.

## Context

- Read `CONTEXT.md` before touching domain concepts, system boundaries, or stable conventions. A module with its own `AGENTS.md` keeps its concepts there.
- Read `docs/adr/` before revisiting long-term architecture calls; never rely on ADRs marked `superseded`.
- Code is the single source of truth for "what is." When docs and code disagree, trust the code and fix the docs.
- One fact, one home: never state the same fact in two docs — link instead. A change that invalidates a `CONTEXT.md` entry or ADR updates it in the same task, not in a later cleanup.
- Write docs lean: an `AGENTS.md` or `CONTEXT.md` line exists only if code can't tell an agent the same thing quickly; point at code instead of restating it. An ADR only for a decision that has shipped and is costly to reverse — never layout, wording, or flows; changing one is a new ADR. Past the budget, split by module into `<module>/AGENTS.md`. `scripts/check-docs.sh` holds the budgets and formats — trim, don't raise them. When unsure, don't write it.
- Code comments carry only constraints the code can't show — no narration, no restating the spec, never a `docs/specs/` reference (one-shot artifacts; the link breaks once archived).

## Task flow

- Before starting, run `check`. Red that isn't yours → report it before anything else.
- Vague request → shape before code: interview one question at a time, each carrying a recommended answer and its reasoning; look up what code and docs can answer, never bring those to the user. Not converged until no decision that would change the implementation path, boundary, or acceptance criteria is open. ("Just recommend" → answer straight, flagging the assumptions made.)
- Shaping red lines: no implementation code and no spec before the design converges; a finished spec doesn't slide into implementation — starting is a separate decision.
- As decisions settle, record them in the spec's `Decisions` — not yet in `CONTEXT.md` or `docs/adr/`: designs churn, and those are distilled at review wrap-up from what survived. One-off details nowhere.
- Finalize the spec per `docs/specs/TEMPLATE.md` at `docs/specs/<YYYY-MM-DD>-<slug>.md` (slug in English kebab-case): `active` if implementation starts now, `proposed` if queued; statuses per the template — a terminal one and the move into `docs/specs/archive/` are one action.
- A change with no open decision (a bug fix with clear expected behavior, a small change inside one module) needs no spec: implement directly and put the why in the commit message.
- Implement against the spec: flip status to `active` on start and set `owner` (and `branch`) in the frontmatter — contributors work in parallel, so an `active` spec someone else owns is hands-off; tick Plan tasks as they complete; log progress, decision changes, and friction (retries / confusion / slow tests) in the spec's Progress log as you go.
- done = every acceptance criterion met + all automated gates green. Both required, no exceptions.
- Before merge, review per `docs/reviewing.md`: gates first — not green → rejected; verdict is mergeable / revise / re-shape; merging archives the spec and distills long-term knowledge.
- Resume across sessions from the spec alone; write no separate handoff doc.

## Verbs

Run verbs from the repo root. A new gate goes into `scripts/check.sh`.

- dev: `scripts/dev.sh` — `prakta serve` plus the Vite dev server, which proxies `/api` to it
- test: `uv run pytest -n auto && pnpm -r test` — pytest needs `PRAKTA_TEST_DATABASE_URL`; `scripts/test-db.sh` starts a Postgres and prints one. xdist workers get private `_gwN` databases automatically; pass `-n 8` explicitly on a >8-core machine against an older test container (default `max_connections=100`). Plain `uv run pytest` stays serial for focused debugging. `scripts/check.sh` caps workers at `min(nproc, 8)` and honors `PYTEST_WORKERS` (e.g. `PYTEST_WORKERS=1`)
- lint: `uv run ruff check && uv run ruff format --check && uv run pyright && pnpm -r typecheck && pnpm -r lint`
- build: `pnpm -r build`
- e2e: `scripts/e2e.sh`
- check: `scripts/check.sh` — runs every automated gate, ending with `scripts/check-docs.sh`
- release: TODO — approval gate, see below

## Gates

- Automated gates (required for done): run `scripts/check.sh`. CI (`.github/workflows/check.yml`) runs the same script; CI-only steps: none.
- Approval gates (a human maintainer must sign off before running): release, data migration, data deletion, external publishing (including pushing tags, publishing packages, and posting on behalf of the project).

## Release

- Follow `docs/releasing.md`. Human sign-off = a maintainer pushing the version tag.

## Engineering constraints

- Feature work changes behavior; maintenance work changes structure. Never mix them in one diff.
- Prefer existing patterns; keep changes focused; no unrelated refactors.
- Prefer deep modules: a small interface hiding enough implementation.
- The interface is the test surface; don't introduce a seam without a real need to swap implementations.
- Run verification matched to the change's risk; if you can't verify, say why.
- Name things for what they do (`job_queue`, `approval_check`), never a metaphor (`hands`, `the mind`, `three doors`) — in code, doc terms, and file slugs alike.
- Never commit secrets, credentials, or personal data; the repo is public.

## Maintenance

- After a large feature merges, run a scoped gc over the changed area; periodically (weekly is a good default) run a global gc — both per `docs/gc.md`.
- When `check` prints `gc due`, finish the task first, then tell the user and offer a scoped gc.
- Every gc change leaves behavior unchanged; never mix gc into a feature diff.

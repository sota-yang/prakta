---
status: active
created: 2026-12-22
owner: prakta-36
branch: perf/parallel-pytest
---

# Parallelize the Python test gate

## Goal

Cut `scripts/check.sh` wall time so the merge/deploy gate stops taking ~12 minutes. The dominant cost is the single-process pytest run (~9–10 min of the ~12 min gate; 1115 passing tests, 135 of them on the function-scoped `world` fixture that drops/recreates the schema, re-runs 30 migrations, and starts a container plus a real uvicorn/daemon pair per test).

## Non-goals

- Reworking fixtures from function-scoped drop+migrate to module-scoped reuse / TRUNCATE. That is an isolation-model change with its own risk; revisit with a separate spec if parallelism alone is not enough.
- Parallelizing the web Playwright e2e suites (`workers: 1` is deliberate: one strict-port mock server).
- Changing what `check.sh` asserts or what CI runs; same script, same gates.

## Context

- The machine has 16 cores / 31 GiB RAM; serial pytest saturates less than one core (load ~2.5).
- Every integration fixture shares one `prakta` schema and issues `DROP SCHEMA prakta CASCADE` per test (e.g. `tests/server/api/conftest.py:185`), so two pytest processes against one database corrupt each other — the standing "never run two pytest at once" rule. `scripts/test-db.sh` already gives each checkout its own database, which isolates worktrees but not workers of one run.
- Some modules read the DSN at import time (`tests/server/db/test_migrations.py:21`: `DSN = os.environ["PRAKTA_TEST_DATABASE_URL"]`), so the per-worker URL must be rewritten before test collection.
- Ports are allocated dynamically (`tests/server/machines/harness.py:32 free_port`); the only hardcoded port (7900) appears in generated-unit-text assertions, not binds. No test opens a fixed socket path. Demo tests already create unique throwaway databases per test.

## Decisions

- Add `pytest-xdist` and run the full gate in parallel: `check.sh` uses `-n "$PYTEST_WORKERS"` with a default of `min(nproc, 8)` (measured sweet spot; see Measurements). Direct `uv run pytest` stays serial: no `-n` in `addopts`, so targeted/debug runs pay no worker overhead and keep deterministic output; the AGENTS.md `test` verb uses `-n auto` for interactive full runs.
- Each xdist worker gets its own database derived from `PRAKTA_TEST_DATABASE_URL`: `<db>_<workerid>` (e.g. `prakta_test_c9f6a7b5bb_gw0`). Root `conftest.py` provisions it (create if missing) and rewrites `PRAKTA_TEST_DATABASE_URL` in `pytest_configure`, which runs before test modules are imported. The master keeps the base URL (it only collects; import-time DSN reads stay valid).
- Worker databases are reused across runs; per-test schema drops keep them clean. No teardown.
- Worker count default follows CPU count; benchmark stability and wall time at 8 vs auto before finalizing. If `auto` destabilizes (daemon/subprocess overload), cap the default.

## Plan

- [x] Measure serial baseline: total pytest wall time + top durations (`--durations=25`).
- [x] Add `pytest-xdist` to the dev dependency group and lockfile.
- [x] Implement per-worker database provisioning + env rewrite in root `conftest.py`.
- [x] Point the `check.sh` pytest step at `-n "$PYTEST_WORKERS"` (default `min(nproc, 8)`).
- [x] Benchmark parallel run: wall time, worker count choice, full green suite.
- [x] Run the complete `scripts/check.sh` green on the branch (EXIT:0, 248s total vs ~12 min serial).
- [x] Update AGENTS.md `test` verb for the parallel command; keep docs budget.

## Acceptance criteria

- `scripts/check.sh` exits 0 end to end with parallel pytest, including both e2e stages and docs.
- Pytest wall time drops by at least 3x versus the serial baseline on this machine; report measured before/after.
- Two consecutive parallel full runs are green with no cross-worker contamination; a serial targeted run still works unchanged.
- CI configuration needs no change (it runs the same script; the default is 4 workers on GitHub runners).

## Measurements (16-core / 31 GiB box, Postgres 16 in docker)

- Serial: 1115 passed in **582.6s** (9m43s), ~68% of one core. Longest single test: `test_routes_conformance.py::test_all_routes_match_contract` 78.3s; demo world-seed setups ~11s each.
- `-n 8`: 1115 passed in **132.4s** — **4.4x**, clean. Peak ~3.4 cores.
- `-n 16`: 1112 passed + 1 failed + 3 errors, all `FATAL: sorry, too many clients already` (Postgres default `max_connections=100`; each pool allows 10). Wall time 131s — no gain over 8 (long-tail tests bound it).
- Resolution: default cap 8 in `check.sh`; `scripts/test-db.sh` now starts Postgres with `max_connections=300` (and the live container was altered/restarted) so `PYTEST_WORKERS` above 8 works.

## Risks

- A test with a shared non-DB resource (fixed port, fixed path, real docker) could collide across workers — audited as clean; the full parallel run is the verification.
- Import-time env reads on the master vs workers — handled by configure-time rewrite; master does not execute tests.
- CI Postgres role must be allowed to create databases — the service image uses the superuser `postgres` with trust auth.
- Oversubscription: each heavy worker spawns uvicorn + daemon subprocesses; cap workers if memory or flakiness shows.

## Progress log

- 2026-12-22: spec created after the UI-overhaul branch merged and deployed (final `check.sh` EXIT:0; pytest stage ~9–10 min of ~12 min total). Baseline `--durations=25` profiling started.
- 2026-12-22: baseline measured 582.6s serial. Added pytest-xdist 3.9.0; per-worker DB provisioning in root conftest; `-n 8` green in 132.4s; `-n 16` hit Postgres `too many clients` (default 100 conns) with no speed gain → cap default at 8 and raise test PG `max_connections` to 300.
- 2026-12-22: full `scripts/check.sh` green in 248s (pytest 130.9s) versus ~12 min before; serial targeted run unchanged. One ruff-format miss on conftest fixed before the green run.
- 2026-12-22: friction — first profiling run lost `PRAKTA_TEST_DATABASE_URL` because the shell variable was set but not exported; reran with export. First full check red on formatting only.
- 2026-12-22: fresh-context review verdict mergeable (4 P3). Addressed all: workers now also override ambient `PRAKTA_DATABASE_URL` (it has config precedence and could bypass isolation); `_worker_url` validates URI scheme / missing DB / 63-byte name with `ValueError` + `tests/test_worker_db_url.py`; AGENTS.md clarifies `PYTEST_WORKERS` is check.sh-only; spec numbers/wording corrected.
- 2026-12-22: post-review full `scripts/check.sh` green again — EXIT:0 in 254s, pytest 1119 passed in 133.9s (1115 + 4 helper tests), web/e2e/docs green. Spec ready to merge and archive.

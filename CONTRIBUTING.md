# Contributing

## Start with AGENTS.md

Read [`AGENTS.md`](AGENTS.md) before changing code — it holds the working
conventions: task flow, verbs, gates, and the definition of done. It is
self-contained: you (or your agent) need no particular tool or skill set to
follow it.

## Verify before submitting

`scripts/check.sh` reproduces the automated gates locally; CI runs the same
script.

## Large changes

Open an issue first for anything large or decision-changing. Once the
approach is agreed, it becomes a spec in `docs/specs/` and implementation
proceeds against it.

## AI-assisted contributions

Contributions written with or by AI agents are welcome — this repo is built
to be workable by agents. Two requirements:

- Every PR has an accountable human who understands the change and can
  answer review questions about it.
- Every PR states how it was verified.

Submissions showing no understanding of the change are closed without
detailed review.

## License

By contributing, you agree that your contributions are licensed under the
[MIT License](LICENSE).

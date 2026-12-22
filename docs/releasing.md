# Releasing

What is published (package registry, binaries, …) is decided with the tech
stack; fill in steps 2 and 5 then. Versioning: SemVer. Patch by default; minor /
major is the maintainer's explicit call.

1. Changelog: collect user-visible changes since the last release into
   `CHANGELOG.md` — archived specs in `docs/specs/archive/` are the raw
   material. Curate; don't paste commit subjects.
2. Bump the version(s): TODO (manifest path once the stack exists).
3. Run `scripts/check.sh`; all gates green.
4. Human sign-off: a maintainer pushes the tag `vX.Y.Z`.
5. Publish: TODO — a CI workflow triggered by the tag. It must refuse a
   version that has no `CHANGELOG.md` entry.
6. Verify the published artifact: install it fresh and exercise what this
   release changed.

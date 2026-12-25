# Releasing

Nothing is published to a registry: an install is a checkout, and a release is a
tag to upgrade it to. Versioning: SemVer. Patch by default; minor / major is the
maintainer's explicit call.

1. Changelog: collect user-visible changes since the last release into
   `CHANGELOG.md` — archived specs in `docs/specs/archive/` are the raw
   material. Curate; don't paste commit subjects.
2. Bump `version` in every `pyproject.toml` that has one and every
   `.noeta-plugin/plugin.json`, then `uv lock`.
3. Run `scripts/check.sh`; all gates green.
4. Human sign-off: a maintainer pushes the tag `vX.Y.Z`.
5. Make the GitHub release from the tag, with its `CHANGELOG.md` entry.
6. Verify it: `prakta upgrade --to vX.Y.Z` on an install, and exercise what this
   release changed.

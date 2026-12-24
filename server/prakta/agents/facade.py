"""The ``agents`` block: agent files, USER.md, git history and validation.

Owns the data dir (Decision 7): ``USER.md``, ``agents/<id>/{SOUL.md,
memory/MEMORY.md, skills/}``, ``skills/``, ``plugins/``, ``plugin-data/``.
``agents/`` and ``USER.md`` are a git repository; every change is
validated, then committed (serialised, author = the agent or the owner),
then published to the noeta host. History and revert come from git.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import posixpath
import re
import shutil
import tempfile
from collections import Counter
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from importlib import resources
from pathlib import Path

from noeta.toolkit.memory_index import trim_memory_index
from psycopg.types.json import Jsonb

from prakta import Facade, config
from prakta.db import Database
from prakta.noeta_host import AgentSpec, NoetaHost, TurnEnd

from . import soul
from .gitrepo import GITIGNORE, GitRepo
from .values import (
    OWNER,
    AgentExists,
    AgentInfo,
    FileCommit,
    InvalidAgentFile,
    Rejected,
    RevertConflict,
    SoulFile,
    SyncResult,
    TreeNode,
)

log = logging.getLogger("prakta.agents")

#: The owner's assistant, created at first start.
MAIN_AGENT = "main"
#: The assistant's first SOUL.md (its frontmatter carries the name and colour).
MAIN_SOUL = resources.files(__package__).joinpath("seed/main-soul.md")
#: Agents Prakta brings besides the assistant (id -> first SOUL.md): each is
#: created once per instance; one the owner deleted is not brought back.
BUILTIN_AGENTS = {"review": resources.files(__package__).joinpath("seed/review-soul.md")}
#: ``prakta.settings`` key listing the built-in agents this instance has had.
SEEDED_KEY = "agents.seeded"
#: Skills Prakta brings, kept in the shared ``skills/``: each file is written
#: when absent and refreshed when Prakta ships a new version, unless the owner
#: edited or deleted it after Prakta last wrote it.
BUILTIN_SKILLS = resources.files(__package__).joinpath("seed/skills")
#: Data-dir file with the sha256 of each seed skill file as Prakta last wrote it.
SEEDED_SKILLS_FILE = "seeded-skills.json"
#: Of a skill Prakta no longer brings: removed unless the owner edited it.
RETIRED_SKILLS = (
    "prakta-cli/SKILL.md",
    "prakta-bots/SKILL.md",
    "prakta-conversations/SKILL.md",
    "prakta-plugins/SKILL.md",
)
#: sha256 of every seed skill file version shipped before installs kept
#: :data:`SEEDED_SKILLS_FILE`; a file with no record is unedited only when it
#: matches one. Frozen: later versions are always recorded when written.
SHIPPED_SKILL_HASHES = frozenset(
    {
        # prakta-cli/SKILL.md
        "3b633d793786642d4498788a0e7641c5b088a633dfac778583da3fec8fc85b82",
        "a88d4bd0db31906248c21a0b72e37c4afd7ca44c281c894d2a1fb7fc5bff7990",
        "c9f78103385adb77451ff94a5b86fe8623f6cafe9d23e7b9579ad288a40c7f4c",
        "fcc66b2b4a7cf33ec98278659ecb2219ac7e4cc4a0892a43f2021aa5e7b091ae",
        # prakta-conversations/SKILL.md
        "7d2a52758e009e06061bff6fb34ec650af71993a93cdc39ae181a4cc373416d0",
        "3a7a4d4888f6010f82a6c8cb37249acd06c950f3daa44528782f68a8189fe5fa",
        "aa6e0cb7f7db00a9f2c4dfd13ab91f655a9babaf4b1e2cc65b30c497c4914836",
    }
)
#: sha256 of the first SOUL.md of a built-in agent in every version before this
#: one: a file that matches was never edited and follows the new text.
FORMER_SOULS = frozenset(
    {
        # review
        "89c981bd39ed9224fd3801ddfa41d048ccf9e302b188b33879aa02f5831cddc9",
        "e7beae4a70985b076d522ca45b8e52f960265ddd32152e93164c3f89e1c6b847",
        "3cc08fde9e54ba51e5653730c20456a7abfd12a1bc51e036e7dab9468a967358",
        "d6069bccf58a169bcb060341614bc6a03de3fa0ae1bfe8ab10279572bfc259fb",
    }
)

_AGENT_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_SOUL_PATH = re.compile(r"agents/([^/]+)/SOUL\.md")


def valid_agent_id(agent_id: str) -> bool:
    return _AGENT_ID.fullmatch(agent_id) is not None


class Agents(Facade):
    """CRUD/validation/history for agent definitions.

    Invariants:

    * Agent id == directory name; ``SOUL.md`` frontmatter ``name`` is the
      display name; ``model``/``color``/``mcpServers`` are read by Prakta
      (Decision 8). ``machine`` is not supported: when present it must name
      the main machine (:meth:`register_main_machine`).
    * Every write is validated (a ``SOUL.md`` must parse with noeta's reader
      and the agent set must build) *before* it is committed and before the
      noeta host swaps agents; an invalid write raises
      :class:`InvalidAgentFile` and changes nothing (Decision 9).
    * Commits are serialised by one lock; a commit's author is ``owner`` or
      the agent id and its message names the file.
    * Paths are relative to the data dir: ``USER.md`` or
      ``agents/<id>/...``.
    """

    dependencies = (Database, NoetaHost)

    def __init__(
        self, db: Database, noeta_host: NoetaHost, *, data_dir: Path | None = None
    ) -> None:
        self.db = db
        self.noeta_host = noeta_host
        self.data_dir = data_dir or config.data_dir()
        self.repo = GitRepo(self.data_dir)
        self._lock = asyncio.Lock()
        self._main_machine: Callable[[], Awaitable[Collection[str]]] | None = None
        self._paused: set[str] = set()
        self._deleted: dict[str, AgentInfo] = {}
        self._on_copy: list[Callable[[str, str], Awaitable[None]]] = []
        self._on_delete: list[Callable[[str], Awaitable[None]]] = []
        #: The Bots built with a model picking their memories.
        self._recalling: frozenset[str] = frozenset()

    # ------------------------------------------------------------ layout

    @property
    def user_md(self) -> Path:
        return self.data_dir / "USER.md"

    def agent_dir(self, agent_id: str) -> Path:
        return self.data_dir / "agents" / agent_id

    def _spec(self, agent_id: str, parsed: soul.Parsed) -> AgentSpec:
        home = self.agent_dir(agent_id)
        return AgentSpec(
            id=agent_id,
            file=parsed.file,
            memory_dir=home / "memory",
            skill_dirs=(self.data_dir / "skills", home / "skills"),
            user_md=self.user_md,
            recall=self._index_overflows(agent_id),
        )

    def _index_overflows(self, agent_id: str) -> bool:
        """Whether the runtime shows a Bot only part of its memory index."""
        try:
            text = _read(self.agent_dir(agent_id) / "memory" / "MEMORY.md")
        except (OSError, UnicodeDecodeError):
            return False
        return trim_memory_index(text) != text.strip()

    # -------------------------------------------------------------- setup

    async def initialize(self) -> None:
        """Ensure the data dir and its git repository; the first start
        creates the assistant ``main``, an empty ``USER.md`` and the first
        commit."""
        for sub in ("agents", "skills", "plugins", "plugin-data"):
            (self.data_dir / sub).mkdir(parents=True, exist_ok=True)
        self._seed_skills()
        async with self._lock:
            if not (self.data_dir / ".git").exists():
                await self.repo.init()
            if await self.repo.has_commits():
                return
            gitignore = self.data_dir / ".gitignore"
            if not gitignore.exists():
                gitignore.write_text(GITIGNORE)
            if not self.user_md.exists():
                self.user_md.write_text("")
            if not any(p.name == "SOUL.md" for p in self.data_dir.glob("agents/*/SOUL.md")):
                self._lay_out(MAIN_AGENT, MAIN_SOUL.read_text("utf-8"))
            await self.repo.commit(
                [".gitignore", "USER.md", "agents"],
                author=OWNER,
                message=f"Create USER.md and agent {MAIN_AGENT}",
            )

    async def load_records(self) -> None:
        """Read which agents are paused or deleted; before anything asks."""
        async with self.db.transaction() as conn:
            cursor = await conn.execute(
                "SELECT id, paused, deleted_at IS NOT NULL, name, color, icon"
                " FROM prakta.agent_records"
            )
            rows = await cursor.fetchall()
        self._paused = {row[0] for row in rows if row[1] and not row[2]}
        self._deleted = {
            row[0]: _former(row[0], name=row[3], color=row[4], icon=row[5])
            for row in rows
            if row[2]
        }

    async def seed_builtin(self) -> list[str]:
        """Create each built-in agent this instance never had (an agent of
        the same id already there counts as had), and give one whose SOUL.md
        the owner never edited the new text; returns the ids created."""
        async with self.db.transaction() as conn:
            cursor = await conn.execute(
                "SELECT value FROM prakta.settings WHERE key = %s", (SEEDED_KEY,)
            )
            row = await cursor.fetchone()
        seeded = list(row[0]) if row and isinstance(row[0], list) else []
        created = []
        for agent_id, source in BUILTIN_AGENTS.items():
            if agent_id in seeded:
                await self._refresh_soul(agent_id, source.read_text("utf-8"))
                continue
            if not (self.agent_dir(agent_id) / "SOUL.md").exists():
                path = f"agents/{agent_id}/SOUL.md"
                files = {path: source.read_text("utf-8"), f"agents/{agent_id}/memory/MEMORY.md": ""}
                try:
                    await self._change(
                        files,
                        author=OWNER,
                        message=f"Create agent {agent_id}: {path}",
                    )
                except InvalidAgentFile as exc:
                    log.warning("built-in agent %s is not created: %s", agent_id, exc)
                    continue
                (self.agent_dir(agent_id) / "skills").mkdir(exist_ok=True)
                created.append(agent_id)
            seeded.append(agent_id)
            async with self.db.transaction() as conn:
                await conn.execute(
                    "INSERT INTO prakta.settings (key, value) VALUES (%s, %s) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
                    (SEEDED_KEY, Jsonb(seeded)),
                )
        return created

    async def _refresh_soul(self, agent_id: str, text: str) -> None:
        path = f"agents/{agent_id}/SOUL.md"
        current = _read_bytes(self.data_dir / path)
        if current is None or _sha256(current) not in FORMER_SOULS:
            return
        try:
            await self._change({path: text}, author=OWNER, message=f"Update {path}")
        except InvalidAgentFile as exc:
            log.warning("built-in agent %s keeps its former SOUL.md: %s", agent_id, exc)

    def _retire_skills(self, record: dict[str, dict[str, str]]) -> bool:
        """Remove the files of skills Prakta stopped bringing; whether
        ``record`` changed."""
        changed = False
        for key in RETIRED_SKILLS:
            written = record.pop(key, {}).get("written")
            changed = changed or written is not None
            target = self.data_dir / "skills" / key
            current = _read_bytes(target)
            if current is None:
                continue
            on_disk = _sha256(current)
            if on_disk == written if written else on_disk in SHIPPED_SKILL_HASHES:
                target.unlink()
                if not any(target.parent.iterdir()):
                    target.parent.rmdir()
        return changed

    def _seed_skills(self) -> None:
        record_path = self.data_dir / SEEDED_SKILLS_FILE
        record = _read_record(record_path)
        changed = self._retire_skills(record)
        for skill in BUILTIN_SKILLS.iterdir():
            if not skill.is_dir():
                continue
            for item in skill.iterdir():
                if not item.is_file():
                    continue
                key = f"{skill.name}/{item.name}"
                text = item.read_text("utf-8")
                shipped = _sha256(text.encode("utf-8"))
                entry = record.get(key, {})
                written = entry.get("written")
                target = self.data_dir / "skills" / key
                current = _read_bytes(target)
                if current is None and written:
                    continue  # the owner deleted it
                if current is not None:
                    on_disk = _sha256(current)
                    if on_disk == shipped:
                        if written != shipped:
                            record[key] = {"written": shipped}
                            changed = True
                        continue
                    unedited = on_disk == written if written else on_disk in SHIPPED_SKILL_HASHES
                    if not unedited:
                        if entry.get("kept") != shipped:
                            log.warning(
                                "skills/%s was edited after Prakta wrote it; kept it instead of "
                                "the newer built-in version",
                                key,
                            )
                            record[key] = {**entry, "kept": shipped}
                            changed = True
                        continue
                _write(target, text)
                record[key] = {"written": shipped}
                changed = True
        if changed:
            _write(record_path, json.dumps(record, indent=2, sort_keys=True) + "\n")

    def _lay_out(self, agent_id: str, text: str) -> None:
        home = self.agent_dir(agent_id)
        (home / "memory").mkdir(parents=True, exist_ok=True)
        (home / "skills").mkdir(exist_ok=True)
        index = home / "memory" / "MEMORY.md"
        if not index.exists():
            index.write_text("")
        _write(home / "SOUL.md", text)

    # ------------------------------------------------------------ reading

    def _agent_ids(self) -> list[str]:
        return sorted(
            p.parent.name
            for p in self.data_dir.glob("agents/*/SOUL.md")
            if valid_agent_id(p.parent.name)
        )

    async def _parsed(self, agent_id: str) -> soul.Parsed:
        """The agent's file as on disk, or its last committed version when
        the disk copy does not parse (the last good version stays live)."""
        path = f"agents/{agent_id}/SOUL.md"
        source = str(self.data_dir / path)
        try:
            return soul.parse(_read(self.data_dir / path), agent_id, source)
        except (OSError, UnicodeDecodeError, InvalidAgentFile) as exc:
            committed = None
            if await self.repo.has_commits():
                committed = await self.repo.show("HEAD", path)
            if committed is None:
                raise KeyError(agent_id) from exc
            log.warning("%s does not parse (%s); using its last committed version", path, exc)
            return soul.parse(committed, agent_id, source)

    async def specs(self) -> list[AgentSpec]:
        """Every agent as the noeta host builds it (Decision 8: the noeta
        name is the directory id)."""
        out = []
        for agent_id in self._agent_ids():
            try:
                out.append(self._spec(agent_id, await self._parsed(agent_id)))
            except (KeyError, InvalidAgentFile) as exc:
                log.warning("agent %s is left out: %s", agent_id, exc)
        return out

    async def list_agents(self) -> list[AgentInfo]:
        """All agents, the owner's assistant first."""
        out = [await self.get_agent(a) for a in self._agent_ids()]
        return sorted(out, key=lambda a: (not a.is_owner_assistant, a.id))

    async def get_agent(self, agent_id: str) -> AgentInfo:
        """One agent; raises ``KeyError`` when absent."""
        if not valid_agent_id(agent_id) or not (self.agent_dir(agent_id) / "SOUL.md").exists():
            raise KeyError(agent_id)
        parsed = await self._parsed(agent_id)
        extra = parsed.file.extra
        skills_dir = self.agent_dir(agent_id) / "skills"
        skills = tuple(sorted(p.parent.name for p in skills_dir.glob("*/SKILL.md")))
        return AgentInfo(
            id=agent_id,
            name=parsed.display_name,
            description=parsed.file.description,
            color=_str_or_none(extra.get("color")),
            icon=_str_or_none(extra.get("icon")),
            model=parsed.file.model,
            effort=parsed.file.effort,
            machine=_str_or_none(extra.get("machine")),
            mcp_servers=soul.mcp_server_names(extra.get("mcpServers")),
            skills=skills,
            is_owner_assistant=agent_id == MAIN_AGENT,
            path=f"agents/{agent_id}",
            paused=agent_id in self._paused,
        )

    def deleted_agents(self) -> list[AgentInfo]:
        """The agents the owner deleted, for naming who spoke in the
        conversations they left."""
        return list(self._deleted.values())

    def paused(self, agent_id: str) -> bool:
        return agent_id in self._paused

    async def read_soul(self, agent_id: str) -> SoulFile:
        """The agent's ``SOUL.md`` and its parts."""
        await self.get_agent(agent_id)
        path = f"agents/{agent_id}/SOUL.md"
        raw = _read(self.data_dir / path)
        head, body = soul.split(raw)
        parsed = await self._parsed(agent_id)
        return SoulFile(
            agent_id=agent_id,
            path=path,
            raw=raw,
            frontmatter_raw=head,
            frontmatter=soul.frontmatter(parsed),
            body=body,
        )

    async def read_user_md(self) -> str:
        """The shared USER.md text (every agent reads it through the noeta
        instructions plugin's ``file=`` argument, Decision 10)."""
        return _read(self.user_md) if self.user_md.exists() else ""

    async def read_file(self, path: str) -> str:
        """A file under the data dir (``USER.md`` or ``agents/<id>/...``)."""
        target = self._target(path)
        if not target.is_file():
            raise KeyError(path)
        return _read(target)

    async def file_tree(self, agent_id: str) -> list[TreeNode]:
        """The agent's directory (``SOUL.md`` first), then ``USER.md``."""
        await self.get_agent(agent_id)
        home = self.agent_dir(agent_id)
        nodes = list(self._tree(home, f"agents/{agent_id}"))
        nodes.sort(key=lambda n: n.name != "SOUL.md")
        return [*nodes, TreeNode(name="USER.md", path="USER.md", type="file")]

    def _tree(self, directory: Path, rel: str) -> list[TreeNode]:
        out = []
        for entry in sorted(directory.iterdir(), key=lambda p: (p.is_file(), p.name)):
            if entry.is_symlink():
                continue
            path = f"{rel}/{entry.name}"
            if entry.is_dir():
                out.append(TreeNode(entry.name, path, "dir", tuple(self._tree(entry, path))))
            else:
                out.append(TreeNode(entry.name, path, "file"))
        return out

    # ------------------------------------------------------------ writing

    async def create_agent(
        self,
        agent_id: str,
        *,
        name: str,
        description: str = "",
        model: str | None = None,
        effort: str | None = None,
        color: str | None = None,
        body: str = "",
        author: str = OWNER,
    ) -> AgentInfo:
        """Create ``agents/<id>/`` with a ``SOUL.md`` (``color`` or else an
        unused palette colour), an empty ``memory/MEMORY.md`` and
        ``skills/``. Raises :class:`AgentExists` for a taken id and
        ``ValueError`` for a bad id, name or colour."""
        if not valid_agent_id(agent_id):
            raise ValueError(f"an agent id is lowercase letters, digits, - and _: {agent_id!r}")
        if not name.strip():
            raise ValueError("an agent needs a name")
        if color is not None and color not in soul.PALETTE:
            raise ValueError(f"unknown colour {color!r} ({', '.join(soul.PALETTE)})")
        if self.agent_dir(agent_id).exists() or agent_id in self._deleted:
            raise AgentExists(f"agent {agent_id!r} already exists")
        text = "---\n---\n" + body
        for key, value in (
            ("name", name.strip()),
            ("description", description.strip() or None),
            ("model", model),
            ("effort", effort),
            ("color", color or await self._unused_color()),
        ):
            text = soul.set_header(text, key, value)
        path = f"agents/{agent_id}/SOUL.md"
        await self._change(
            {path: text, f"agents/{agent_id}/memory/MEMORY.md": ""},
            author=author,
            message=f"Create agent {agent_id}: {path}",
        )
        (self.agent_dir(agent_id) / "skills").mkdir(exist_ok=True)
        return await self.get_agent(agent_id)

    def unused_id(self, name: str) -> str:
        """An id for a new agent called ``name``. One a deleted agent had is
        never given again: its conversations are named by it."""
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
        # The number out of a sentence names nobody.
        base = base if re.search("[a-z]", base) else "bot"
        agent_id, count = base, 1
        while self.agent_dir(agent_id).exists() or agent_id in self._deleted:
            count += 1
            agent_id = f"{base}-{count}"
        return agent_id

    def register_copy(self, callback: Callable[[str, str], Awaitable[None]]) -> None:
        """Call ``callback(source, target)`` before a copied agent exists.
        When the copy fails, the delete callbacks run for ``target``."""
        self._on_copy.append(callback)

    def register_delete(self, callback: Callable[[str], Awaitable[None]]) -> None:
        """Call ``callback(agent id)`` before an agent's files go. It may run
        again for the same agent, when a deletion failed half way."""
        self._on_delete.append(callback)

    async def copy_agent(self, agent_id: str, *, name: str = "") -> AgentInfo:
        """A new agent with the files of another: what it is told, its skills
        and its memories. It answers in no chat and has no schedule."""
        source = await self.get_agent(agent_id)
        name = name.strip() or self._copy_name(source.name, await self.list_agents())
        async with self._lock:
            target = self.unused_id(re.sub(r"-\d+$", "", agent_id))
            home = self.agent_dir(target)
            try:
                for callback in self._on_copy:
                    await callback(agent_id, target)
                await asyncio.to_thread(
                    shutil.copytree,
                    self.agent_dir(agent_id),
                    home,
                    ignore=lambda at, names: _symlinks(Path(at), names),
                )
                text = _read(home / "SOUL.md")
                for key, value in (("name", name), ("color", await self._unused_color())):
                    text = soul.set_header(text, key, value)
                await self._validate({f"agents/{target}/SOUL.md": text})
                _write(home / "SOUL.md", text)
                await self.repo.commit(
                    [f"agents/{target}"], author=OWNER, message=f"Create agent {target}: copy"
                )
            except BaseException:
                shutil.rmtree(home, ignore_errors=True)
                for forget in self._on_delete:
                    await forget(target)
                raise
            await self._publish()
        return await self.get_agent(target)

    @staticmethod
    def _copy_name(name: str, agents: Sequence[AgentInfo]) -> str:
        base = re.sub(r"\s+\d+$", "", name)
        taken, count = {a.name for a in agents}, 2
        while f"{base} {count}" in taken:
            count += 1
        return f"{base} {count}"

    async def set_paused(self, agent_id: str, paused: bool) -> AgentInfo:
        """A paused agent takes no new work from others, schedules or events;
        the owner still reaches it and what it is doing goes on."""
        self._not_main(await self.get_agent(agent_id))
        async with self.db.transaction() as conn:
            await conn.execute(
                "INSERT INTO prakta.agent_records (id, paused) VALUES (%s, %s)"
                " ON CONFLICT (id) DO UPDATE SET paused = excluded.paused",
                (agent_id, paused),
            )
        (self._paused.add if paused else self._paused.discard)(agent_id)
        return await self.get_agent(agent_id)

    async def delete_agent(self, agent_id: str) -> None:
        """Delete an agent's files, in a commit that history keeps. Its
        conversations stay; the registered callbacks give away the rest."""
        info = await self.get_agent(agent_id)
        self._not_main(info)
        for callback in self._on_delete:
            await callback(agent_id)
        async with self._lock:
            home = self.agent_dir(agent_id)
            await self.repo.commit([f"agents/{agent_id}"], author=OWNER, message="Save files")
            shutil.rmtree(home)
            await self.repo.commit(
                [f"agents/{agent_id}"], author=OWNER, message=f"Delete agent {agent_id}"
            )
            async with self.db.transaction() as conn:
                await conn.execute(
                    "INSERT INTO prakta.agent_records (id, deleted_at, name, color, icon)"
                    " VALUES (%s, now(), %s, %s, %s) ON CONFLICT (id) DO UPDATE SET"
                    " paused = FALSE, deleted_at = excluded.deleted_at, name = excluded.name,"
                    " color = excluded.color, icon = excluded.icon",
                    (agent_id, info.name, info.color, info.icon),
                )
            self._paused.discard(agent_id)
            self._deleted[agent_id] = _former(
                agent_id, name=info.name, color=info.color, icon=info.icon
            )
            await self._publish()

    @staticmethod
    def _not_main(info: AgentInfo) -> None:
        if info.is_owner_assistant:
            raise ValueError("the main agent can be neither paused nor deleted")

    async def _unused_color(self) -> str:
        used = Counter(a.color for a in await self.list_agents() if a.color)
        return min(soul.PALETTE, key=lambda c: (used[c], soul.PALETTE.index(c)))

    async def write_file(
        self, path: str, content: str, *, author: str = OWNER, message: str = ""
    ) -> FileCommit | None:
        """Validate, write and commit one file; ``None`` when unchanged.
        Raises :class:`InvalidAgentFile` (nothing written) when invalid."""
        self._target(path)
        verb = "Update" if (self.data_dir / path).exists() else "Create"
        return await self._change(
            {path: content}, author=author, message=message or f"{verb} {path}"
        )

    async def write_files(
        self, changes: Mapping[str, str | None], *, author: str = OWNER, message: str
    ) -> FileCommit | None:
        """Write (or, with ``None``, delete) several files in one commit;
        ``None`` when nothing changed."""
        return await self._change(changes, author=author, message=message)

    async def write_soul(
        self, agent_id: str, content: str, *, author: str = OWNER
    ) -> FileCommit | None:
        """Replace the agent's ``SOUL.md`` as a whole."""
        await self.get_agent(agent_id)
        return await self.write_file(f"agents/{agent_id}/SOUL.md", content, author=author)

    async def persona_body(self, agent_id: str, text: str) -> str:
        """The SOUL.md body a persona write sets. A copy of the whole file
        is accepted when its header is the current one; a changed header is
        refused (only the body is written), and so is an empty body."""
        head, body = soul.split(text)
        if head:
            current = await self.read_soul(agent_id)
            if head.strip() != current.frontmatter_raw.strip():
                raise InvalidAgentFile(
                    "persona is the SOUL.md body: drop the --- header and change "
                    "name/description/model/color with their own fields"
                )
        if not body.strip():
            raise InvalidAgentFile("persona must not be empty")
        return body

    async def write_soul_body(
        self, agent_id: str, body: str, *, author: str = OWNER
    ) -> FileCommit | None:
        """Replace what follows the frontmatter; the header stays as is."""
        current = await self.read_soul(agent_id)
        return await self.write_file(
            current.path, soul.replace_body(current.raw, body), author=author
        )

    async def set_header(
        self, agent_id: str, key: str, value: str | None, *, author: str = OWNER
    ) -> FileCommit | None:
        """Set one header line of ``SOUL.md`` (``name``, ``description``,
        ``model``, ``effort``, ``machine``, ``color`` or ``icon``; ``None``
        removes it).
        Only that line changes; every other byte of the file stays."""
        if key not in soul.HEADER_KEYS:
            raise ValueError(f"{key!r} is not an editable header ({', '.join(soul.HEADER_KEYS)})")
        if key == "color" and value is not None and value not in soul.PALETTE:
            raise ValueError(f"unknown colour {value!r} ({', '.join(soul.PALETTE)})")
        current = await self.read_soul(agent_id)
        text = soul.set_header(current.raw, key, value)
        parsed = soul.parse(text, agent_id, current.path)
        if soul.header_value(parsed, key) != value:
            raise InvalidAgentFile(f"{key}: {value!r} does not read back from SOUL.md")
        return await self.write_file(
            current.path, text, author=author, message=f"Set {key} in {current.path}"
        )

    async def write_user_md(self, content: str, *, author: str = OWNER) -> FileCommit | None:
        """Commit USER.md."""
        return await self.write_file("USER.md", content, author=author)

    async def _change(
        self, changes: Mapping[str, str | None], *, author: str, message: str
    ) -> FileCommit | None:
        """Validate, write and commit ``changes`` (path -> text, ``None``
        deletes) under the lock, then publish agent changes."""
        self._check_author(author)
        targets = {path: self._target(path) for path in changes}
        async with self._lock:
            souls = await self._validate(changes)
            previous = {p: _read_bytes(t) for p, t in targets.items()}
            try:
                for path, content in changes.items():
                    if content is None:
                        targets[path].unlink(missing_ok=True)
                    else:
                        _write(targets[path], content)
                commit = await self.repo.commit(list(changes), author=author, message=message)
            except BaseException:
                for path, data in previous.items():
                    _put_back(targets[path], data)
                raise
            if commit is not None and (souls or self._recall_changed()):
                await self._publish()
            return commit

    async def _validate(self, changes: Mapping[str, str | None]) -> bool:
        """Raise :class:`InvalidAgentFile` unless every change keeps the
        agents usable; ``True`` when a ``SOUL.md`` is among them."""
        updated: dict[str, soul.Parsed] = {}
        for path, content in changes.items():
            match = _SOUL_PATH.fullmatch(path)
            if match is None:
                continue
            agent_id = match.group(1)
            if content is None:
                raise InvalidAgentFile(f"{path}: an agent's SOUL.md cannot be removed")
            updated[agent_id] = soul.parse(content, agent_id, str(self.data_dir / path))
        if updated:
            await self._check_build(updated)
        return bool(updated)

    def register_main_machine(self, names: Callable[[], Awaitable[Collection[str]]] | None) -> None:
        """Install how to learn the main machine's names (its id and display
        name): an agent's own tools run only there, so a ``SOUL.md`` whose
        ``machine`` names any other machine fails validation. Unset, the
        field is not checked."""
        self._main_machine = names

    async def _check_machines(self, updated: Mapping[str, soul.Parsed]) -> None:
        named = {
            agent_id: str(machine)
            for agent_id, parsed in updated.items()
            if (machine := parsed.file.extra.get("machine")) not in (None, "")
        }
        if not named or self._main_machine is None:
            return
        main = set(await self._main_machine())
        for agent_id, machine in named.items():
            if machine not in main:
                raise InvalidAgentFile(
                    f"agents/{agent_id}/SOUL.md 中的 machine: {machine} 不是主机器。"
                    "Bot 只在主机器上执行命令和读写文件；使用其他机器请在该机器上"  # noqa: RUF001
                    "启动 Worker，或通过 ssh。请删除这一行或改为主机器。"  # noqa: RUF001
                )

    async def _check_build(self, updated: Mapping[str, soul.Parsed]) -> None:
        await self._check_machines(updated)
        specs = {spec.id: spec for spec in await self.specs()}
        specs.update({a: self._spec(a, parsed) for a, parsed in updated.items()})
        try:
            self.noeta_host.check_agents(list(specs.values()))
        except ValueError as exc:
            raise InvalidAgentFile(str(exc)) from None

    async def _publish(self) -> None:
        specs = await self.specs()
        self._recalling = frozenset(spec.id for spec in specs if spec.recall)
        await self.noeta_host.replace_agents(specs)

    def _recall_changed(self) -> bool:
        now = {a for a in self._agent_ids() if self._index_overflows(a)}
        return now != self._recalling

    async def reload(self) -> None:
        """Hand the noeta host the agent set as on disk."""
        async with self._lock:
            await self._publish()

    # ------------------------------------------------------------ history

    async def history(self, path: str, limit: int = 50) -> list[FileCommit]:
        """Commits that changed ``path``, newest first."""
        self._target(path)
        return await self.repo.log(path, limit=limit)

    async def diff(self, commit: str, path: str) -> str:
        """Unified diff of the change ``commit`` made to ``path``."""
        self._target(path)
        return await self.repo.diff(await self._commit_id(commit), path)

    async def revert(self, path: str, commit: str, *, author: str = OWNER) -> FileCommit | None:
        """Undo the change ``commit`` made to ``path`` and commit that. Raises
        :class:`~prakta.agents.values.RevertConflict` when the file has
        moved on in a way the change no longer applies to, and
        :class:`InvalidAgentFile` when the result is not a valid file."""
        self._target(path)
        sha = await self._commit_id(commit)
        content = await self.repo.reverted(sha, path)
        return await self._change(
            {path: content}, author=author, message=f"Revert {sha[:12]} on {path}"
        )

    async def bot_history(self, agent_id: str, limit: int = 50) -> list[FileCommit]:
        """Commits that changed any file of the agent, newest first."""
        await self.get_agent(agent_id)
        return await self.repo.log(f"agents/{agent_id}", limit=limit)

    async def bot_diff(self, agent_id: str, commit: str) -> str:
        """Everything ``commit`` changed in the agent's files."""
        await self.get_agent(agent_id)
        return await self.repo.diff(await self._commit_id(commit), f"agents/{agent_id}")

    async def undo(self, agent_id: str, commit: str, *, author: str = OWNER) -> None:
        """:meth:`revert` for all files of the agent ``commit`` changed, as
        one commit."""
        await self.get_agent(agent_id)
        home = f"agents/{agent_id}"
        sha = await self._commit_id(commit)
        changes = {p: await self.repo.reverted(sha, p) for p in await self.repo.files(sha, home)}
        if not changes:
            raise KeyError(commit)
        if changes.get(f"{home}/SOUL.md", "") is None:
            raise RevertConflict(f"commit {sha[:12]} made the agent; delete the agent instead")
        await self._change(changes, author=author, message=f"Revert {sha[:12]} on {home}")

    async def _commit_id(self, commit: str) -> str:
        if not re.fullmatch(r"[0-9a-fA-F]{4,64}", commit):
            raise KeyError(commit)
        try:
            return await self.repo.resolve(commit)
        except RuntimeError as exc:
            raise KeyError(commit) from exc

    # --------------------------------------------------------------- sync

    async def sync(self, author: str) -> SyncResult:
        """Commit what agents changed on disk with their own tools, as
        ``author``. A ``SOUL.md`` that no longer parses or builds (or was
        removed) is put back to its last committed version (a new one is
        removed) and reported in ``rejected``; the rest is committed."""
        self._check_author(author)
        async with self._lock:
            changed = await self.repo.changed(["USER.md", "agents"])
            rejected: list[Rejected] = []
            souls = {}
            for path in changed:
                match = _SOUL_PATH.fullmatch(path)
                if match is None or not valid_agent_id(match.group(1)):
                    continue
                target = self.data_dir / path
                try:
                    if not target.exists():
                        raise InvalidAgentFile(f"{path}: an agent's SOUL.md cannot be removed")
                    souls[match.group(1)] = soul.parse(_read(target), match.group(1), str(target))
                except (InvalidAgentFile, UnicodeDecodeError) as exc:
                    rejected.append(Rejected(path, str(exc)))
            if souls:
                try:
                    await self._check_build(souls)
                except InvalidAgentFile as exc:
                    rejected.extend(Rejected(f"agents/{a}/SOUL.md", str(exc)) for a in souls)
                    souls = {}
            for item in rejected:
                if not await self.repo.restore(item.path):
                    (self.data_dir / item.path).unlink(missing_ok=True)
                log.warning("rejected %s by %s: %s", item.path, author, item.error)
            paths = [p for p in changed if p not in {r.path for r in rejected}]
            commit = None
            if paths:
                commit = await self.repo.commit(paths, author=author, message=_sync_message(paths))
            if commit is not None and (souls or self._recall_changed()):
                await self._publish()
            return SyncResult(commit=commit, rejected=tuple(rejected))

    async def on_turn_end(self, turn: TurnEnd) -> None:
        """The noeta host's end-of-turn hook: commit the agent's own edits."""
        if valid_agent_id(turn.agent_id):
            await self.sync(turn.agent_id)

    # -------------------------------------------------------------- misc

    def register_file_change_requester(
        self,
        requester: Callable[..., Awaitable[str]] | None,
    ) -> None:
        """Install the cycle-breaking sink that turns a protected file edit
        into an ask (the asks block registers it from the composition root,
        since asks -> routing -> agents would otherwise be a cycle)."""
        self._file_change_requester = requester
        self._file_change_session = None

    def protected_file_change(self, path: str, agent_id: str) -> str | None:
        """The data-dir-relative path when ``path`` names USER.md or another
        agent's SOUL.md that ``agent_id`` may not edit directly in an outsider
        conversation; ``None`` for every other path (its own files included).
        ``path`` is data-dir-relative or absolute, as a file tool names it."""
        if os.path.isabs(path):
            real, root = os.path.realpath(path), os.path.realpath(self.data_dir)
            if not real.startswith(root + os.sep):
                return None
            path = Path(os.path.relpath(real, root)).as_posix()
        try:
            self._target(path)
        except ValueError:
            return None
        rel = path
        if rel == "USER.md":
            return rel
        match = _SOUL_PATH.fullmatch(rel)
        if match is not None and match.group(1) != agent_id:
            return rel
        return None

    async def request_agent_file_change(
        self,
        agent_id: str,
        path: str,
        content: str,
        *,
        requested_by: str,
        task_id: str = "",
        session_id: str = "",
    ) -> str:
        """Stage an outsider conversation's edit to another agent's SOUL.md or
        USER.md as an ask; returns the ask id. The ask is
        created by the registered sink so this block needs no dependency on
        asks; raises :class:`RuntimeError` when no sink is installed."""
        rel = self.protected_file_change(path, agent_id)
        if rel is None:
            raise ValueError(f"{path!r} is not a protected agent file for {agent_id!r}")
        requester = getattr(self, "_file_change_requester", None)
        if requester is None:
            raise RuntimeError("no agent-file-change requester is registered")
        return await requester(
            agent_id=agent_id,
            path=rel,
            content=content,
            requested_by=requested_by,
            task_id=task_id,
            session_id=session_id,
        )

    def _check_author(self, author: str) -> None:
        if author != OWNER and not valid_agent_id(author):
            raise ValueError(f"an author is {OWNER!r} or an agent id, not {author!r}")

    def _target(self, path: str) -> Path:
        """``path`` checked to be ``USER.md`` or a file under
        ``agents/<id>/``; the absolute path."""
        norm = posixpath.normpath(path) if path else ""
        parts = norm.split("/")
        ok = norm == path and (
            norm == "USER.md"
            or (
                len(parts) >= 3
                and parts[0] == "agents"
                and valid_agent_id(parts[1])
                and not any(p in ("", ".", "..", ".git") for p in parts)
            )
        )
        if not ok:
            raise ValueError(f"not an agent file path: {path!r}")
        target = self.data_dir / norm
        real_root = os.path.realpath(self.data_dir)
        if not os.path.realpath(target).startswith(real_root + os.sep):
            raise ValueError(f"not an agent file path: {path!r}")
        return target


def _sync_message(paths: Sequence[str]) -> str:
    if len(paths) == 1:
        return f"Sync {paths[0]}"
    shown = ", ".join(paths[:5]) + (f" and {len(paths) - 5} more" if len(paths) > 5 else "")
    return f"Sync {len(paths)} files: {shown}"


def _symlinks(directory: Path, names: Sequence[str]) -> list[str]:
    return [name for name in names if (directory / name).is_symlink()]


def _former(agent_id: str, *, name: str, color: str | None, icon: str | None) -> AgentInfo:
    return AgentInfo(
        id=agent_id,
        name=name or agent_id,
        description="",
        color=color,
        icon=icon,
        model=None,
        effort=None,
        machine=None,
        mcp_servers=(),
        skills=(),
        is_owner_assistant=False,
        path="",
        deleted=True,
    )


def _str_or_none(value: object) -> str | None:
    return str(value) if value is not None and value != "" else None


def _read(path: Path) -> str:
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def _read_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_record(path: Path) -> dict[str, dict[str, str]]:
    """The seed-skill record; unreadable means none (only known shipped
    versions are then refreshed, never an owner's edit)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        key: {k: v for k, v in entry.items() if isinstance(v, str)}
        for key, entry in data.items()
        if isinstance(key, str) and isinstance(entry, dict)
    }


def _write(path: Path, content: str) -> None:
    """Write atomically: readers (a running agent) never see half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _put_back(path: Path, data: bytes | None) -> None:
    if data is None:
        path.unlink(missing_ok=True)
    else:
        path.write_bytes(data)

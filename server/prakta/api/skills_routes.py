"""Skills of the owner, the Bots and the plugins, and which Bots use them."""

from __future__ import annotations

import posixpath
import re
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

import yaml
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute

from prakta.agents import BUILTIN_SKILLS, AgentInfo

from .http import ApiError, body, created, no_content, not_found, ok, owner_only, path, route, text

if TYPE_CHECKING:
    from .facade import Api

SHARED = "shared"
PLUGIN = "plugin"
#: What a skill's first file is called.
MAIN = "SKILL.md"


class Skill(NamedTuple):
    #: ``shared``, ``plugin`` or ``agent``.
    kind: str
    #: The plugin or Bot it belongs to; empty for a shared one.
    owner: str
    name: str
    folder: Path

    @property
    def id(self) -> str:
        if self.kind == PLUGIN:
            return f"{PLUGIN}:{self.owner}:{self.name}"
        return f"{self.owner or SHARED}:{self.name}"

    @property
    def used_as(self) -> str:
        """Its name in a Bot's list of skills."""
        return f"{self.owner}:{self.name}" if self.kind == PLUGIN else self.name


def _folders(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return [
        child
        for child in sorted(directory.iterdir())
        if child.is_dir() and not child.name.startswith(".") and (child / MAIN).is_file()
    ]


def _all(api: Api, agents: list[AgentInfo]) -> list[Skill]:
    """The shared ones, each Bot's own, then the enabled plugins'."""
    data = api.agents.data_dir
    out = [Skill(SHARED, "", folder.name, folder) for folder in _folders(data / "skills")]
    for info in agents:
        home = data / "agents" / info.id / "skills"
        out += [Skill("agent", info.id, folder.name, folder) for folder in _folders(home)]
    by_id: dict[str, Skill] = {}
    for directory, plugin in sorted(api.plugins.plugin_skill_dirs().items()):
        for folder in _folders(Path(directory)):
            found = Skill(PLUGIN, plugin, folder.name, folder)
            by_id.setdefault(found.id, found)
    return [*out, *by_id.values()]


async def _find(api: Api, skill_id: str) -> tuple[Skill, list[AgentInfo]]:
    agents = await api.agents.list_agents()
    found = next((s for s in _all(api, agents) if s.id == skill_id), None)
    if found is None:
        raise not_found(f"skill {skill_id!r}")
    return found, agents


def _about(folder: Path) -> tuple[str | None, str]:
    """Its description, and its title: the first heading, else its name."""
    try:
        content = (folder / MAIN).read_text("utf-8")
    except (OSError, UnicodeDecodeError):
        return None, folder.name
    header: Any = None
    if content.startswith("---"):
        parts = content.split("---", 2)
        if len(parts) == 3:
            content = parts[2]
            try:
                header = yaml.safe_load(parts[1])
            except yaml.YAMLError:
                header = None
    said = header.get("description") if isinstance(header, dict) else None
    heading = re.search(r"^# +(.+?) *$", content, re.MULTILINE)
    return (str(said).strip() or None) if said else None, heading[1] if heading else folder.name


def _files(folder: Path) -> list[str]:
    return [
        file.relative_to(folder).as_posix()
        for file in sorted(folder.rglob("*"))
        if not file.is_symlink() and file.is_file()
    ]


def _author(skill: Skill) -> str:
    if skill.kind == PLUGIN:
        return "plugin"
    if skill.kind == "agent":
        return "bot"
    return "prakta" if BUILTIN_SKILLS.joinpath(skill.name).is_dir() else "owner"


def _view(api: Api, skill: Skill, agents: list[AgentInfo]) -> dict[str, Any]:
    grants = api.plugins.grants
    reach = {
        info.id: (skill.kind != PLUGIN or grants.uses(info.id, skill.owner))
        and (skill.kind != "agent" or info.id == skill.owner)
        for info in agents
    }
    description, title = _about(skill.folder)
    return {
        "id": skill.id,
        "name": skill.name,
        "title": title,
        "description": description,
        "author": _author(skill),
        "owner_agent_id": skill.owner if skill.kind == "agent" else None,
        "plugin_id": skill.owner if skill.kind == PLUGIN else None,
        "read_only": skill.kind == PLUGIN,
        "available_to": [agent for agent, can in reach.items() if can],
        "used_by": [
            agent
            for agent, can in reach.items()
            if can and skill.used_as not in grants.skills_off(agent)
        ],
        "path": f"{skill.name}/{MAIN}"
        if skill.kind == PLUGIN
        else (skill.folder / MAIN).relative_to(api.agents.data_dir).as_posix(),
        "files": [{"path": p, "language": None} for p in _files(skill.folder)],
    }


def _within(folder: Path, relative: str) -> Path:
    """``relative`` checked to stay under ``folder``."""
    if not relative or posixpath.normpath(relative) != relative or relative.startswith("/"):
        raise not_found(f"skill file {relative!r}")
    target = (folder / relative).resolve()
    if not target.is_relative_to(folder.resolve()):
        raise not_found(f"skill file {relative!r}")
    return target


def _file_view(skill: Skill, relative: str) -> dict[str, Any]:
    try:
        content = _within(skill.folder, relative).read_text("utf-8")
    except (OSError, UnicodeDecodeError):
        raise not_found(f"skill file {relative!r}") from None
    return {
        "path": relative,
        "content": content,
        "size": len(content.encode("utf-8")),
        "editable": skill.kind != PLUGIN,
    }


def _refuse_plugins(skill: Skill) -> None:
    if skill.kind == PLUGIN:
        raise ApiError(409, "conflict", f"skill {skill.id} is read-only: it comes with a plugin")


def _unused_name(directory: Path, title: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40].strip("-") or "skill"
    name, count = base, 1
    while (directory / name).exists():
        count += 1
        name = f"{base}-{count}"
    return name


def routes(api: Api) -> list[BaseRoute]:
    async def list_skills(request: Request) -> Response:
        agents = await api.agents.list_agents()
        return ok({"items": [_view(api, skill, agents) for skill in _all(api, agents)]})

    async def get_skill(request: Request) -> Response:
        skill, agents = await _find(api, path(request, "skillId"))
        return ok(_view(api, skill, agents))

    async def create_skill(request: Request) -> Response:
        data = await body(request)
        title = (text(data, "title", required=True) or "").strip()
        when = " ".join((text(data, "description", required=True) or "").split())
        steps = (text(data, "text") or "").strip()
        directory = api.agents.data_dir / "skills"
        name = _unused_name(directory, title)
        header = yaml.safe_dump(
            {"name": name, "description": when}, allow_unicode=True, sort_keys=False, width=10_000
        )
        folder = directory / name
        folder.mkdir(parents=True)
        (folder / MAIN).write_text(f"---\n{header}---\n# {title}\n\n{steps}\n", encoding="utf-8")
        return created(_view(api, Skill(SHARED, "", name, folder), await api.agents.list_agents()))

    async def delete_skill(request: Request) -> Response:
        skill, _ = await _find(api, path(request, "skillId"))
        _refuse_plugins(skill)
        if skill.kind == "agent":
            home = f"agents/{skill.owner}/skills/{skill.name}"
            gone = {f"{home}/{relative}": None for relative in _files(skill.folder)}
            await api.agents.write_files(gone, message=f"Delete {home}")
        shutil.rmtree(skill.folder, ignore_errors=True)
        return no_content()

    async def get_skill_file(request: Request) -> Response:
        skill, _ = await _find(api, path(request, "skillId"))
        return ok(_file_view(skill, path(request, "path")))

    async def update_skill_file(request: Request) -> Response:
        skill, _ = await _find(api, path(request, "skillId"))
        _refuse_plugins(skill)
        relative = path(request, "path")
        target = _within(skill.folder, relative)
        content = text(await body(request), "content", required=True) or ""
        if skill.kind == "agent":
            await api.agents.write_file(
                f"agents/{skill.owner}/skills/{skill.name}/{relative}", content
            )
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        return ok(_file_view(skill, relative))

    async def update_agent_skill(request: Request) -> Response:
        owner_only(request)
        agent_id = path(request, "agentId")
        skill, agents = await _find(api, path(request, "skillId"))
        await api.agents.get_agent(agent_id)
        on = (await body(request)).get("on")
        if not isinstance(on, bool):
            raise ApiError(422, "invalid", "on must be true or false")
        if skill.kind == "agent" and skill.owner != agent_id:
            raise ApiError(422, "invalid", f"skill {skill.id} is {skill.owner}'s own")
        await api.plugins.set_bot_skill(agent_id, skill.used_as, on)
        return ok(_view(api, skill, agents))

    return [
        route("/api/skills", list_skills, "GET"),
        route("/api/skills", create_skill, "POST"),
        route("/api/skills/{skillId}", get_skill, "GET"),
        route("/api/skills/{skillId}", delete_skill, "DELETE"),
        route("/api/skills/{skillId}/files/{path:path}", get_skill_file, "GET"),
        route("/api/skills/{skillId}/files/{path:path}", update_skill_file, "PUT"),
        route("/api/agents/{agentId}/skills/{skillId}", update_agent_skill, "PATCH"),
    ]

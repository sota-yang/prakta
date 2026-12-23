"""Agents, their files and history, the owner profile and agent skills."""

from __future__ import annotations

import json
import logging
import posixpath
import re
from collections.abc import Awaitable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute

from prakta.agents import AgentInfo, TreeNode

from . import trials, views
from .http import ApiError, body, created, no_content, not_found, ok, path, route, text

if TYPE_CHECKING:
    from .facade import Api

log = logging.getLogger("prakta.api")

USER_MD = "USER.md"
#: Short file ids the shell may use besides data-dir paths.
ALIASES = {
    "agent": "SOUL.md",
    "soul": "SOUL.md",
    "index": "memory/MEMORY.md",
    "memory_index": "memory/MEMORY.md",
}
HEADERS = (
    ("name", "name"),
    ("description", "description"),
    ("color", "color"),
    ("icon", "icon"),
    ("model", "model"),
    ("effort", "effort"),
)


def file_kind(file_path: str, agent_id: str) -> str:
    if file_path == USER_MD:
        return "user"
    home = f"agents/{agent_id}/"
    rest = file_path.removeprefix(home)
    if rest == "SOUL.md":
        return "soul"
    if rest == "memory/MEMORY.md":
        return "memory_index"
    if rest.startswith("memory/"):
        return "memory"
    if rest.startswith("skills/"):
        return "skill"
    return "other"


def resolve_file(agent_id: str, file_id: str) -> str:
    """The data-dir path a file id names; 404 outside the agent and USER.md."""
    if file_id in ("user", "owner", USER_MD):
        return USER_MD
    relative = ALIASES.get(file_id, file_id)
    file_path = relative if relative.startswith("agents/") else f"agents/{agent_id}/{relative}"
    if posixpath.normpath(file_path) != file_path or not file_path.startswith(
        f"agents/{agent_id}/"
    ):
        raise not_found(f"file {file_id!r} of agent {agent_id!r}")
    return file_path


#: Header keys as the history names them.
HEADER_NAMES = {
    "name": "名字",
    "description": "说明",
    "model": "模型",
    "effort": "思考强度",
    "machine": "机器",
    "color": "颜色",
    "icon": "图标",
}
#: The subjects the agents block commits with, newest pattern first.
_SUBJECTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Create USER\.md and agent (\S+)$"), "建了 USER.md 和 {0}"),
    (re.compile(r"^Create agent (\S+): .+$"), "建了 {0}"),
    (re.compile(r"^Remember (.+)$"), "记下了 {0}"),
    (re.compile(r"^Forget (.+)$"), "忘掉了 {0}"),
    (re.compile(r"^Set (\w+) in (.+)$"), "改了{key}"),
    (re.compile(r"^Revert ([0-9a-f]{7})[0-9a-f]* on (.+)$"), "退回了 {0} 的改动"),
    (re.compile(r"^Apply approved change (.+)$"), "按你批准的改了 {file}"),
    (re.compile(r"^Sync (\d+) files: .+$"), "同步了磁盘上 {0} 个文件的改动"),
    (re.compile(r"^Sync (.+)$"), "同步了磁盘上的改动"),
    (re.compile(r"^Update (.+)$"), "改了 {file}"),
    (re.compile(r"^Create (.+)$"), "新建了 {file}"),
)


def commit_summary(message: str) -> str | None:
    """What a commit Prakta made did, in the shell's words; ``None`` for a
    message someone wrote (an agent's own commit)."""
    for pattern, template in _SUBJECTS:
        match = pattern.match(message.strip())
        if match is None:
            continue
        groups = match.groups()
        key = HEADER_NAMES.get(groups[0], groups[0]) if template == "改了{key}" else ""
        return template.format(*groups, key=key, file=posixpath.basename(groups[-1]))
    return None


def history_view(commit: Any, infos: Any, diff: str | None = None) -> dict[str, Any]:
    view = views.commit_view(commit, infos)
    summary = commit_summary(commit.message)
    if summary:
        view["summary"] = summary
    if diff is not None:
        view["diff"] = diff
    return view


def tree_view(node: TreeNode) -> dict[str, Any]:
    view: dict[str, Any] = {"name": node.name, "path": node.path, "type": node.type}
    if node.type == "dir":
        view["children"] = [tree_view(child) for child in node.children]
    return view


def flat_files(nodes: list[TreeNode]) -> list[TreeNode]:
    out = []
    for node in nodes:
        if node.type == "dir":
            out += flat_files(list(node.children))
        else:
            out.append(node)
    return out


def _string_map(values: dict[str, Any]) -> dict[str, str]:
    return {
        key: value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        for key, value in values.items()
        if value is not None
    }


async def agent_rows(api: Api) -> list[dict[str, Any]]:
    """Agents with their DM session and live counts (the tree's agent rows)."""
    tree = await api.sessions.tree()
    model, effort = await views.default_model(api), api.models.default_effort
    out = []
    for row in tree["agents"]:
        agent = dict(row["agent"])
        agent["model_picked"] = bool(agent.get("model") or agent.get("effort"))
        agent["model"] = agent.get("model") or model
        agent["effort"] = agent.get("effort") or effort
        out.append(agent)
    return out


async def agent_view(api: Api, agent_id: str) -> dict[str, Any]:
    await api.agents.get_agent(agent_id)
    row = next((a for a in await agent_rows(api) if a["id"] == agent_id), None)
    if row is None:
        raise not_found(f"agent {agent_id!r}")
    memory = [
        n
        for n in flat_files(await api.agents.file_tree(agent_id))
        if file_kind(n.path, agent_id) == "memory"
    ]
    return {
        **row,
        "soul": await soul_view(api, agent_id),
        "memory": {"total_count": len(memory)},
    }


async def soul_view(api: Api, agent_id: str) -> dict[str, Any]:
    soul = await api.agents.read_soul(agent_id)
    return {
        "id": soul.path,
        "path": soul.path,
        "kind": "soul",
        "frontmatter": _string_map(soul.frontmatter),
        "frontmatter_raw": soul.frontmatter_raw,
        "body_md": soul.body,
        "content": soul.raw,
        "read_only": False,
    }


async def file_view(api: Api, agent_id: str, file_path: str) -> dict[str, Any]:
    kind = file_kind(file_path, agent_id)
    if kind == "soul":
        return await soul_view(api, agent_id)
    try:
        content = await api.agents.read_file(file_path)
    except ValueError:
        raise not_found(f"file {file_path!r}") from None
    return {
        "id": file_path,
        "path": file_path,
        "kind": kind,
        "body_md": content,
        "content": content,
        "read_only": False,
    }


async def check_base(api: Api, file_path: str, base_commit: str | None) -> None:
    """Refuse a write made on top of an older version of the file."""
    if not base_commit:
        return
    history = await api.agents.history(file_path, limit=1)
    if history and not history[0].id.startswith(base_commit):
        raise ApiError(409, "conflict", f"{file_path} changed since {base_commit}")


async def write_file(api: Api, agent_id: str, file_path: str, content: str) -> None:
    kind = file_kind(file_path, agent_id)
    if kind == "soul":
        if content.startswith("---\n"):
            await api.agents.write_soul(agent_id, content)
        else:
            await api.agents.write_soul_body(agent_id, content)
    elif kind == "user":
        await api.agents.write_user_md(content)
    else:
        await api.agents.write_file(file_path, content)


async def things_view(api: Api, agent_id: str) -> dict[str, Any]:
    await api.agents.get_agent(agent_id)
    sessions = await api.sessions.list_sessions(agent_id=agent_id, include_old=True)
    ids = {s["id"] for s in sessions}
    asks = [
        a
        for a in await api.asks.list_open()
        if a["session_id"] in ids or ids & set(a.get("also_shown_in") or [])
    ]
    overview = await api.sessions.overview()
    done = [
        d
        for d in [*overview["done_today"], *(overview.get("done_yesterday") or [])]
        if d.get("session_id") in ids
    ]
    infos = await views.agent_infos(api)
    schedules = [
        await views.schedule_view(s, infos)
        for s in await api.schedules.list_schedules(agent_id=agent_id)
    ]
    return {
        "asks": asks,
        "running": [s for s in sessions if s["status"] in ("running", "waiting")],
        "done": done,
        "schedules": schedules,
    }


SHARED_SKILLS = "shared"
PLUGIN_SKILLS = "plugin"
#: Scope label shown in the settings → 技能 tree (prototype wording).
SHARED_LABEL = "所有 Bot"


def skill_id(agent_id: str, name: str) -> str:
    return f"{agent_id}:{name}"


def parse_skill(value: str) -> tuple[str, str]:
    agent_id, sep, name = value.partition(":")
    if not sep or not agent_id or not name or "/" in name:
        raise not_found(f"skill {value!r}")
    return agent_id, name


def _skill_description(folder: Path) -> str | None:
    """``description:`` from a SKILL.md frontmatter, without parsing YAML."""
    try:
        text = (folder / "SKILL.md").read_text("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if not text.startswith("---"):
        return None
    for line in text.split("---", 2)[1].splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() == "description":
            return value.strip().strip('"').strip("'") or None
    return None


def _skill_files(folder: Path) -> list[str]:
    return [
        path.relative_to(folder).as_posix()
        for path in sorted(folder.rglob("*"))
        if not path.is_symlink() and path.is_file()
    ]


def _within(folder: Path, relative: str) -> Path:
    """``relative`` checked to stay under ``folder``."""
    if not relative or posixpath.normpath(relative) != relative or relative.startswith("/"):
        raise not_found(f"skill file {relative!r}")
    root = folder.resolve()
    target = (folder / relative).resolve()
    if not target.is_relative_to(root):
        raise not_found(f"skill file {relative!r}")
    return target


def _read_skill_file(folder: Path, relative: str, *, editable: bool) -> dict[str, Any]:
    target = _within(folder, relative)
    try:
        content = target.read_text("utf-8")
    except (OSError, UnicodeDecodeError):
        raise not_found(f"skill file {relative!r}") from None
    return {
        "path": relative,
        "content": content,
        "size": len(content.encode("utf-8")),
        "editable": editable,
    }


def _skill_folders(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return [
        child
        for child in sorted(directory.iterdir())
        if child.is_dir() and not child.name.startswith(".") and (child / "SKILL.md").is_file()
    ]


def _plugin_skills(api: Api) -> list[tuple[str, str, Path]]:
    """(plugin id, skill name, folder) for every enabled plugin's skills."""
    out = []
    for directory, plugin_id in sorted(api.plugins.plugin_skill_dirs().items()):
        for folder in _skill_folders(Path(directory)):
            out.append((plugin_id, folder.name, folder))
    return out


def _file_list(folder: Path) -> list[dict[str, Any]]:
    return [{"path": p, "language": None} for p in _skill_files(folder)]


async def skill_view(api: Api, info: AgentInfo, name: str) -> dict[str, Any]:
    home = f"agents/{info.id}/skills/{name}"
    folder = api.agents.data_dir / home
    nodes = await api.agents.file_tree(info.id)
    files = [n for n in flat_files(nodes) if n.path.startswith(home + "/")]
    if not files:
        raise not_found(f"skill {skill_id(info.id, name)!r}")
    return {
        "id": skill_id(info.id, name),
        "name": name,
        "description": _skill_description(folder),
        "dir": f"agents/{info.id}/skills/",
        "scope": "agent",
        "scope_label": info.name,
        "owner_agent_id": info.id,
        "plugin_id": None,
        "read_only": False,
        "files": _file_list(folder),
    }


async def skill_file_view(api: Api, agent_id: str, name: str, relative: str) -> dict[str, Any]:
    file_path = f"agents/{agent_id}/skills/{name}/{relative}"
    if posixpath.normpath(file_path) != file_path:
        raise not_found(f"skill file {relative!r}")
    try:
        content = await api.agents.read_file(file_path)
    except ValueError:
        raise not_found(f"skill file {relative!r}") from None
    return {
        "path": relative,
        "content": content,
        "size": len(content.encode("utf-8")),
        "editable": True,
    }


def shared_skill_view(api: Api, name: str) -> dict[str, Any]:
    folder = api.agents.data_dir / "skills" / name
    if not (folder / "SKILL.md").is_file():
        raise not_found(f"skill {name!r}")
    return {
        "id": skill_id(SHARED_SKILLS, name),
        "name": name,
        "description": _skill_description(folder),
        "dir": "skills/",
        "scope": "all",
        "scope_label": SHARED_LABEL,
        "owner_agent_id": None,
        "plugin_id": None,
        "read_only": False,
        "files": _file_list(folder),
    }


def shared_skill_file(api: Api, name: str, relative: str) -> dict[str, Any]:
    folder = api.agents.data_dir / "skills" / name
    if not (folder / "SKILL.md").is_file():
        raise not_found(f"skill {name!r}")
    return _read_skill_file(folder, relative, editable=True)


def write_shared_skill_file(api: Api, name: str, relative: str, content: str) -> dict[str, Any]:
    folder = api.agents.data_dir / "skills" / name
    if not (folder / "SKILL.md").is_file():
        raise not_found(f"skill {name!r}")
    target = _within(folder, relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return shared_skill_file(api, name, relative)


def plugin_skill_view(api: Api, plugin_id: str, name: str, title: str) -> dict[str, Any]:
    for pid, skill, folder in _plugin_skills(api):
        if pid == plugin_id and skill == name:
            return {
                "id": f"{PLUGIN_SKILLS}:{plugin_id}:{name}",
                "name": name,
                "description": _skill_description(folder),
                "dir": f"plugins/{plugin_id}/skills/",
                "scope": "plugin",
                "scope_label": f"{title}带的",
                "owner_agent_id": None,
                "plugin_id": plugin_id,
                "read_only": True,
                "files": _file_list(folder),
            }
    raise not_found(f"skill {plugin_id}:{name!r}")


def plugin_skill_file(api: Api, plugin_id: str, name: str, relative: str) -> dict[str, Any]:
    for pid, skill, folder in _plugin_skills(api):
        if pid == plugin_id and skill == name:
            return _read_skill_file(folder, relative, editable=False)
    raise not_found(f"skill {plugin_id}:{name!r}")


def _plugin_titles(plugins: list[dict[str, Any]]) -> dict[str, str]:
    return {str(p["id"]): str(p.get("name") or p["id"]) for p in plugins}


async def all_skills(api: Api) -> list[dict[str, Any]]:
    """Every skill the settings page lists: shared ``skills/``, each agent's
    ``skills/``, and enabled plugins' ``skills/``."""
    shared = _skill_folders(api.agents.data_dir / "skills")
    items: list[dict[str, Any]] = [shared_skill_view(api, folder.name) for folder in shared]
    for info in await api.agents.list_agents():
        for name in info.skills:
            items.append(await skill_view(api, info, name))
    titles = _plugin_titles(await api.plugins.list_installed())
    seen: set[tuple[str, str]] = set()
    for plugin_id, name, _folder in _plugin_skills(api):
        if (plugin_id, name) in seen:
            continue
        seen.add((plugin_id, name))
        items.append(plugin_skill_view(api, plugin_id, name, titles.get(plugin_id, plugin_id)))
    return items


async def _asked(answer: Awaitable[str]) -> str:
    """A model's answer, or the reason there is none as a refusal."""
    try:
        return await answer
    except LookupError as exc:
        reason = str(exc.args[0]) if exc.args else str(exc)
        raise ApiError(422, "no_model", reason) from None
    except Exception as exc:  # noqa: BLE001 -- whatever the provider raised is told to the owner
        log.warning("asking a model for the owner failed: %s: %s", type(exc).__name__, exc)
        raise ApiError(422, "model_failed", str(exc) or type(exc).__name__) from None


def routes(api: Api) -> list[BaseRoute]:
    async def list_agents(request: Request) -> Response:
        return ok({"items": await agent_rows(api)})

    async def get_agent(request: Request) -> Response:
        return ok(await agent_view(api, path(request, "agentId")))

    async def create_agent(request: Request) -> Response:
        data = await body(request)
        name = text(data, "name", required=True) or ""
        info = await api.agents.create_agent(
            text(data, "id") or api.agents.unused_id(name),
            name=name,
            description=text(data, "description") or "",
            model=text(data, "model") or None,
            color=text(data, "color") or None,
            body=text(data, "persona") or "",
        )
        return created(await agent_view(api, info.id))

    async def update_agent(request: Request) -> Response:
        agent_id = path(request, "agentId")
        data = await body(request)
        await api.agents.get_agent(agent_id)
        persona = None
        if "persona" in data:
            persona = await api.agents.persona_body(agent_id, text(data, "persona") or "")
        for field, header in HEADERS:
            if field in data:
                await api.agents.set_header(agent_id, header, text(data, field) or None)
        if persona is not None:
            await api.agents.write_soul_body(agent_id, persona)
        if "paused" in data:
            if not isinstance(data["paused"], bool):
                raise ApiError(422, "invalid", "paused must be true or false")
            await api.agents.set_paused(agent_id, data["paused"])
        return ok(await agent_view(api, agent_id))

    async def copy_agent(request: Request) -> Response:
        data = await body(request)
        info = await api.agents.copy_agent(path(request, "agentId"), name=text(data, "name") or "")
        return created(await agent_view(api, info.id))

    async def delete_agent(request: Request) -> Response:
        await api.agents.delete_agent(path(request, "agentId"))
        return no_content()

    async def try_agent(request: Request) -> Response:
        agent_id = path(request, "agentId")
        await api.agents.get_agent(agent_id)
        data = await body(request)
        given = data.get("said")
        said: list[trials.Said] = []
        for one in given if isinstance(given, list) else ():
            words = text(one, "text") if isinstance(one, dict) else None
            if not words or not words.strip():
                raise ApiError(422, "invalid", "said lists who said what")
            said.append(("assistant" if one.get("by") == "bot" else "user", words))
        if not said or said[-1][0] != "user":
            raise ApiError(422, "invalid", "said ends with what the owner says")
        answer = await _asked(trials.answer(api, agent_id, said, body=text(data, "persona")))
        return ok({"text": answer})

    async def reword_agent(request: Request) -> Response:
        agent_id = path(request, "agentId")
        await api.agents.get_agent(agent_id)
        data = await body(request)
        wish = text(data, "wish", required=True) or ""
        if not wish.strip():
            raise ApiError(422, "invalid", "wish says what should change")
        persona = await _asked(trials.reword(api, agent_id, wish, body=text(data, "persona")))
        return ok({"persona": persona})

    async def agent_things(request: Request) -> Response:
        return ok(await things_view(api, path(request, "agentId")))

    async def list_files(request: Request) -> Response:
        agent_id = path(request, "agentId")
        nodes = await api.agents.file_tree(agent_id)
        files = [
            {"id": n.path, "path": n.path, "kind": file_kind(n.path, agent_id)}
            for n in flat_files(nodes)
        ]
        return ok({"tree": [tree_view(n) for n in nodes], "files": files})

    async def get_file(request: Request) -> Response:
        agent_id = path(request, "agentId")
        await api.agents.get_agent(agent_id)
        return ok(await file_view(api, agent_id, resolve_file(agent_id, path(request, "fileId"))))

    async def update_file(request: Request) -> Response:
        agent_id = path(request, "agentId")
        await api.agents.get_agent(agent_id)
        file_path = resolve_file(agent_id, path(request, "fileId"))
        data = await body(request)
        content = text(data, "content", required=True) or ""
        await check_base(api, file_path, text(data, "base_commit"))
        await write_file(api, agent_id, file_path, content)
        return ok(await file_view(api, agent_id, file_path))

    async def file_history(request: Request) -> Response:
        agent_id = path(request, "agentId")
        await api.agents.get_agent(agent_id)
        file_path = resolve_file(agent_id, path(request, "fileId"))
        infos = await views.agent_infos(api)
        commits = await api.agents.history(file_path)
        return ok({"items": [history_view(c, infos) for c in commits]})

    async def file_commit(request: Request) -> Response:
        agent_id = path(request, "agentId")
        await api.agents.get_agent(agent_id)
        file_path = resolve_file(agent_id, path(request, "fileId"))
        commit_id = path(request, "commitId")
        commits = await api.agents.history(file_path, limit=500)
        commit = next((c for c in commits if c.id.startswith(commit_id)), None)
        if commit is None or len(commit_id) < 4:
            raise not_found(f"commit {commit_id!r} of {file_path}")
        diff = await api.agents.diff(commit.id, file_path)
        return ok(history_view(commit, await views.agent_infos(api), diff))

    async def revert_file(request: Request) -> Response:
        agent_id = path(request, "agentId")
        await api.agents.get_agent(agent_id)
        file_path = resolve_file(agent_id, path(request, "fileId"))
        await api.agents.revert(file_path, path(request, "commitId"))
        return ok(await file_view(api, agent_id, file_path))

    async def get_profile(request: Request) -> Response:
        return ok({"path": USER_MD, "body_md": await api.agents.read_user_md()})

    async def update_profile(request: Request) -> Response:
        data = await body(request)
        await check_base(api, USER_MD, text(data, "base_commit"))
        await api.agents.write_user_md(text(data, "content", required=True) or "")
        return ok({"path": USER_MD, "body_md": await api.agents.read_user_md()})

    async def list_skills(request: Request) -> Response:
        items = await all_skills(api)
        groups: dict[str, list[dict[str, Any]]] = {}
        labels: dict[str, str] = {}
        for item in items:
            groups.setdefault(item["dir"], []).append(item)
            labels.setdefault(item["dir"], item["scope_label"])
        tree = [
            {
                "name": directory,
                "path": directory,
                "note": labels[directory],
                "type": "dir",
                "children": [
                    {
                        "name": s["name"],
                        "path": f"{s['id']}/",
                        "type": "dir",
                        "children": [
                            {"name": f["path"], "path": f"{s['id']}/{f['path']}", "type": "file"}
                            for f in s["files"]
                        ],
                    }
                    for s in skills
                ],
            }
            for directory, skills in groups.items()
        ]
        return ok({"items": items, "tree": tree})

    def resolve_skill(value: str) -> tuple[str, str, str]:
        if value.startswith(f"{PLUGIN_SKILLS}:"):
            rest = value[len(PLUGIN_SKILLS) + 1 :]
            plugin_id, sep, name = rest.partition(":")
            if not sep or not plugin_id or not name or "/" in name:
                raise not_found(f"skill {value!r}")
            return PLUGIN_SKILLS, plugin_id, name
        if value.startswith(f"{SHARED_SKILLS}:"):
            name = value[len(SHARED_SKILLS) + 1 :]
            if not name or "/" in name:
                raise not_found(f"skill {value!r}")
            return SHARED_SKILLS, "", name
        agent_id, name = parse_skill(value)
        return "agent", agent_id, name

    async def get_skill(request: Request) -> Response:
        kind, owner, name = resolve_skill(path(request, "skillId"))
        if kind == PLUGIN_SKILLS:
            titles = _plugin_titles(await api.plugins.list_installed())
            return ok(plugin_skill_view(api, owner, name, titles.get(owner, owner)))
        if kind == SHARED_SKILLS:
            return ok(shared_skill_view(api, name))
        return ok(await skill_view(api, await api.agents.get_agent(owner), name))

    async def get_skill_file(request: Request) -> Response:
        kind, owner, name = resolve_skill(path(request, "skillId"))
        relative = path(request, "path")
        if kind == PLUGIN_SKILLS:
            return ok(plugin_skill_file(api, owner, name, relative))
        if kind == SHARED_SKILLS:
            return ok(shared_skill_file(api, name, relative))
        await skill_view(api, await api.agents.get_agent(owner), name)
        return ok(await skill_file_view(api, owner, name, relative))

    async def update_skill_file(request: Request) -> Response:
        kind, owner, name = resolve_skill(path(request, "skillId"))
        if kind == PLUGIN_SKILLS:
            raise ApiError(
                409, "conflict", f"skill {owner}:{name} is read-only: it comes with a plugin"
            )
        relative = path(request, "path")
        data = await body(request)
        content = text(data, "content", required=True) or ""
        if kind == SHARED_SKILLS:
            return ok(write_shared_skill_file(api, name, relative, content))
        await skill_view(api, await api.agents.get_agent(owner), name)
        file_path = f"agents/{owner}/skills/{name}/{relative}"
        if posixpath.normpath(file_path) != file_path:
            raise not_found(f"skill file {relative!r}")
        await api.agents.write_file(file_path, content)
        return ok(await skill_file_view(api, owner, name, relative))

    files = "/api/agents/{agentId}/files"
    return [
        route("/api/agents", list_agents, "GET"),
        route("/api/agents", create_agent, "POST"),
        route("/api/agents/{agentId}", get_agent, "GET"),
        route("/api/agents/{agentId}", update_agent, "PATCH"),
        route("/api/agents/{agentId}", delete_agent, "DELETE"),
        route("/api/agents/{agentId}/copy", copy_agent, "POST"),
        route("/api/agents/{agentId}/trial", try_agent, "POST"),
        route("/api/agents/{agentId}/reworded", reword_agent, "POST"),
        route("/api/agents/{agentId}/things", agent_things, "GET"),
        route(files, list_files, "GET"),
        route(files + "/{fileId:lazy}/history/{commitId}/revert", revert_file, "POST"),
        route(files + "/{fileId:lazy}/history", file_history, "GET"),
        route(files + "/{fileId:lazy}/history/{commitId}", file_commit, "GET"),
        route(files + "/{fileId:path}", get_file, "GET"),
        route(files + "/{fileId:path}", update_file, "PUT"),
        route("/api/owner/profile", get_profile, "GET"),
        route("/api/owner/profile", update_profile, "PUT"),
        route("/api/skills", list_skills, "GET"),
        route("/api/skills/{skillId}", get_skill, "GET"),
        route("/api/skills/{skillId}/files/{path:path}", get_skill_file, "GET"),
        route("/api/skills/{skillId}/files/{path:path}", update_skill_file, "PUT"),
    ]

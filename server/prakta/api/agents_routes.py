"""Agents, their files and history, and the owner profile."""

from __future__ import annotations

import json
import logging
import posixpath
import re
from collections.abc import Awaitable
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute

from prakta.agents import TreeNode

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
    "description": "介绍",
    "model": "模型",
    "effort": "思考强度",
    "machine": "机器",
    "color": "颜色",
    "icon": "图标",
}
#: Files as the history names them.
FILE_NAMES = {"SOUL.md": "说明", "USER.md": "「关于你」", "MEMORY.md": "记忆的目录"}
#: The subjects the agents block commits with, newest pattern first.
_SUBJECTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Create USER\.md and agent (\S+)$"), "建了这个 Bot"),
    (re.compile(r"^Create agent (\S+): .+$"), "建了这个 Bot"),
    (re.compile(r"^Remember (.+)$"), "记下了{0}"),
    (re.compile(r"^Forget (.+)$"), "忘掉了{0}"),
    (re.compile(r"^Set (\w+) in (.+)$"), "改了{key}"),
    (re.compile(r"^Revert [0-9a-f]+ on (.+)$"), "退回了一次改动"),
    (re.compile(r"^Apply approved change (.+)$"), "按你批准的改了{file}"),
    (re.compile(r"^Sync (\d+) files: .+$"), "改了{0} 个文件"),
    (re.compile(r"^Sync (.+)$"), "改了{file}"),
    (re.compile(r"^Update (.+)$"), "改了{file}"),
    (re.compile(r"^Create (.+)$"), "新建了{file}"),
    (re.compile(r"^Delete (.+)$"), "删掉了{file}"),
)


def _spaced(words: str) -> str:
    """Set off from the Chinese words before it when it starts in Latin."""
    return f" {words}" if words[:1].isascii() else words


def commit_summary(message: str) -> str | None:
    """What a commit Prakta made did, in the shell's words; ``None`` for a
    message someone wrote (an agent's own commit)."""
    for pattern, template in _SUBJECTS:
        match = pattern.match(message.strip())
        if match is None:
            continue
        groups = match.groups()
        return template.format(
            *(_spaced(g) for g in groups),
            key=HEADER_NAMES.get(groups[0], _spaced(groups[0])),
            file=_file_name(groups[-1]),
        )
    return None


def _file_name(file_path: str) -> str:
    """A file of a Bot as the owner knows it, not by its path."""
    folder, name = posixpath.split(file_path)
    if name in FILE_NAMES:
        return FILE_NAMES[name]
    skill = re.search(r"(?:^|/)skills/([^/]+)", folder)
    if skill:
        inside = "" if name == "SKILL.md" else f"里的 {name}"
        return f"技能「{skill[1]}」{inside}"
    if re.search(r"(?:^|/)memory(?:/|$)", folder):
        return f"记忆「{name.removesuffix('.md')}」"
    return _spaced(name)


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

    async def agent_history(request: Request) -> Response:
        commits = await api.agents.bot_history(path(request, "agentId"))
        infos = await views.agent_infos(api)
        return ok({"items": [history_view(c, infos) for c in commits]})

    async def agent_commit(request: Request) -> Response:
        agent_id, commit_id = path(request, "agentId"), path(request, "commitId")
        diff = await api.agents.bot_diff(agent_id, commit_id)
        commits = await api.agents.bot_history(agent_id, limit=500)
        commit = next((c for c in commits if c.id.startswith(commit_id)), None)
        if commit is None:
            raise not_found(f"commit {commit_id!r} of agent {agent_id!r}")
        return ok(history_view(commit, await views.agent_infos(api), diff))

    async def undo_commit(request: Request) -> Response:
        agent_id = path(request, "agentId")
        await api.agents.undo(agent_id, path(request, "commitId"))
        return ok(await agent_view(api, agent_id))

    async def get_profile(request: Request) -> Response:
        return ok({"path": USER_MD, "body_md": await api.agents.read_user_md()})

    async def update_profile(request: Request) -> Response:
        data = await body(request)
        await check_base(api, USER_MD, text(data, "base_commit"))
        await api.agents.write_user_md(text(data, "content", required=True) or "")
        return ok({"path": USER_MD, "body_md": await api.agents.read_user_md()})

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
        route("/api/agents/{agentId}/history", agent_history, "GET"),
        route("/api/agents/{agentId}/history/{commitId}", agent_commit, "GET"),
        route("/api/agents/{agentId}/history/{commitId}/undo", undo_commit, "POST"),
        route(files, list_files, "GET"),
        route(files + "/{fileId:lazy}/history/{commitId}/revert", revert_file, "POST"),
        route(files + "/{fileId:lazy}/history", file_history, "GET"),
        route(files + "/{fileId:lazy}/history/{commitId}", file_commit, "GET"),
        route(files + "/{fileId:path}", get_file, "GET"),
        route(files + "/{fileId:path}", update_file, "PUT"),
        route("/api/owner/profile", get_profile, "GET"),
        route("/api/owner/profile", update_profile, "PUT"),
    ]

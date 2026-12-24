# ruff: noqa: RUF001
"""What can be set up: how a Bot, a plugin or a skill is right now, how one
part of it is put back, and what the main Bot is told about it.

A state is ``{key: part}``; a part has the ``value`` undo writes back, and
``title`` and ``shown`` for the owner. Where one side of a comparison lacks the
part, ``absent`` says what that means. No secret is ever in a state, only a
digest that tells whether it is still the same."""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Protocol

from prakta.agents import Agents
from prakta.plugins import Plugins
from prakta.routing import Routing
from prakta.schedules import Schedules

State = dict[str, dict[str, Any]]

MODES = {"allow": "自动执行", "ask": "需确认", "off": "禁用"}
EFFORTS = {
    "minimal": "最低",
    "low": "低",
    "medium": "中",
    "high": "高",
    "xhigh": "极高",
    "max": "最高",
    "ultra": "超强",
}
#: Larger files are no text somebody compares.
FILE_BYTES = 400_000
MAIN = "SKILL.md"


def part(
    title: str,
    value: Any,
    shown: str = "",
    *,
    absent: str = "",
    long: bool = False,
    others: bool = False,
) -> Any:
    """``others``: it belongs to another Bot. It counts only where this one
    takes it over or gives it away."""
    return {
        "title": title,
        "value": value,
        "shown": shown or ("" if value is None else str(value)),
        "absent": absent,
        "long": long,
        "others": others,
    }


class Subject(Protocol):
    """One kind of thing. Every method raises :class:`KeyError` when there is
    no such thing."""

    async def name(self, subject_id: str) -> str: ...

    async def state(self, subject_id: str) -> State: ...

    async def put(self, subject_id: str, key: str, value: Any) -> None:
        """Make one part as it was; ``None`` when it was not there. What
        cannot come back, there being no copy, stays as it is."""
        ...

    def tidy(self, subject_id: str, keys: Iterable[str]) -> None:
        """Once every part of an undo is done: ``keys`` are no longer there."""
        ...

    async def about(self, subject_id: str) -> str: ...


def _files(folder: Path) -> dict[str, dict[str, Any]]:
    """What is in a skill's folder. Of a file that is no text there is only a
    digest: that it changed is known, not what it said. A link is not followed."""
    out: dict[str, dict[str, Any]] = {}
    for file in sorted(folder.rglob("*")) if folder.is_dir() else ():
        # A cloned skill's history is not the skill.
        name = file.relative_to(folder)
        if ".git" in name.parts:
            continue
        if file.is_symlink():
            out[name.as_posix()] = {"link": os.readlink(file)}
            continue
        if not file.is_file():
            continue
        try:
            data, mode = file.read_bytes(), file.stat().st_mode
        except OSError:
            continue
        text = None
        if len(data) <= FILE_BYTES and b"\0" not in data:
            with contextlib.suppress(UnicodeDecodeError):
                text = data.decode("utf-8")
        if text is None:
            out[name.as_posix()] = {"digest": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
        else:
            out[name.as_posix()] = {"text": text, "executable": bool(mode & 0o100)}
    return out


def _file_part(title: str, value: Mapping[str, Any]) -> Any:
    if "text" in value:
        return part(title, value, value["text"] or "（空）", long=True)
    if "link" in value:
        return part(title, value, f"指向 {value['link']} 的链接")
    return part(title, value, f"{value['bytes']} 字节的文件")


def _make_way(base: Path, path: str) -> None:
    """Before ``path`` below ``base`` is put or taken away. Nothing is done
    through a link that came in between, it may lead to the owner's own files;
    and only an empty folder is no loss."""
    file = base / path
    for folder in file.parents:
        if folder == base:
            break
        name = folder.relative_to(base)
        if folder.is_symlink():
            raise ValueError(f"{name} 现在是一个链接")
        if folder.exists() and not folder.is_dir():
            raise ValueError(f"{name} 现在是一个文件")
    if file.is_dir() and not file.is_symlink():
        if any(not entry.is_dir() or entry.is_symlink() for entry in file.rglob("*")):
            raise ValueError(f"{path} 现在是一个非空文件夹")
        shutil.rmtree(file)


def _put_file(file: Path, value: Mapping[str, Any] | None) -> None:
    if value is None or "link" in value or file.is_symlink():
        file.unlink(missing_ok=True)
    if value is None:
        return
    file.parent.mkdir(parents=True, exist_ok=True)
    if "link" in value:
        file.symlink_to(value["link"])
    else:
        file.write_bytes(value["text"].encode())
        _set_mode(file, value)


def _set_mode(file: Path, value: Mapping[str, Any]) -> None:
    mode = file.stat().st_mode & 0o777
    file.chmod(mode | 0o111 if value["executable"] else mode & ~0o111)


def _tidy(base: Path, paths: Iterable[str]) -> None:
    """No folder that ``paths`` below ``base`` were in stays with nothing in it.
    The history of a cloned skill goes with its last file, not with the first."""
    for path in paths:
        above = [folder for folder in (base / path).parents if base in folder.parents]
        if any(folder.is_symlink() for folder in above):
            continue
        for folder in above:
            if not folder.is_dir():
                continue
            if any(entry.name != ".git" for entry in folder.iterdir()):
                break
            shutil.rmtree(folder)


def _listed(state: State) -> list[str]:
    """The parts as the Bot reads them, the long texts last."""
    state = {key: p for key, p in state.items() if not p["others"]}
    lines = [f"- {p['title']}: {p['shown']}" for p in state.values() if not p["long"]]
    for p in state.values():
        if p["long"]:
            lines += ["", f"{p['title']}:", "<<<", p["shown"].strip(), ">>>"]
    return lines


async def _put_bot_file(
    agents: Agents, bot: str, path: str, value: Mapping[str, Any] | None
) -> None:
    """``path`` is below the Bot's ``skills/``, and :func:`_make_way` was called."""
    if value is not None and "digest" in value:
        return
    skills = agents.agent_dir(bot) / "skills"
    file = skills / path
    above = [folder for folder in file.parents if skills in folder.parents]
    # What is in a repository of its own, or behind a link, cannot be committed
    # to the agents'.
    elsewhere = any(folder.is_symlink() or (folder / ".git").exists() for folder in above)
    if elsewhere or file.is_symlink() or (value is not None and "link" in value):
        _put_file(file, value)
        return
    full = f"agents/{bot}/skills/{path}"
    text = value["text"] if value is not None else None
    await agents.write_files({full: text}, message=f"Restore {full}")
    if value is not None:
        _set_mode(file, value)


class BotSubject:
    def __init__(
        self, agents: Agents, plugins: Plugins, schedules: Schedules, routing: Routing
    ) -> None:
        self.agents = agents
        self.plugins = plugins
        self.schedules = schedules
        self.routing = routing

    async def name(self, subject_id: str) -> str:
        return (await self.agents.get_agent(subject_id)).name

    async def state(self, subject_id: str) -> State:
        info = await self.agents.get_agent(subject_id)
        soul = await self.agents.read_soul(subject_id)
        out: State = {"persona": part("指令", soul.body, long=True)}
        for key, title, value, shown, absent in (
            ("name", "名称", info.name, "", ""),
            ("description", "简介", info.description or None, "", ""),
            ("model", "模型", info.model, "", "默认模型"),
            ("effort", "推理强度", info.effort, EFFORTS.get(info.effort or "", ""), "默认"),
            ("color", "颜色", info.color, "", ""),
            ("icon", "图标", info.icon, "", ""),
            ("paused", "状态", info.paused or None, "已停用", "已启用"),
        ):
            if value is not None:
                out[key] = part(title, value, shown, absent=absent)
            elif absent:
                out[key] = part(title, None, absent, absent=absent)
        out |= self._granted(subject_id)
        for name in sorted(self.plugins.grants.skills_off(subject_id)):
            out[f"skill/{name}"] = part(f"技能「{name}」", True, "停用", absent="启用")
        for path, value in _files(self.agents.agent_dir(subject_id) / "skills").items():
            title = path.removesuffix(f"/{MAIN}")
            out[f"file/{path}"] = _file_part(f"技能「{title}」", value)
        # Another Bot's automations and chats are here too: this Bot may take
        # them over, and undoing that is to give them back.
        names = {a.id: a.name for a in await self.agents.list_agents()}
        for row in await self.schedules.list_schedules():
            title, spec = f"自动化「{row['title']}」", _schedule_spec(row)
            if others := (bot := row["agent_id"]) != subject_id:
                shown, long = f"由「{names.get(bot, bot)}」执行", False
            else:
                when = f"{row['when'] or '未设置时间'}{'' if row['enabled'] else '（停用）'}"
                shown, long = f"{when}\n{row['message'] or ''}".strip(), True
            out[f"automation/{row['id']}"] = part(title, spec, shown, long=long, others=others)
        for row in await self.routing.list_bindings():
            spec = {k: row[k] for k in _BINDING if row[k] is not None}
            if others := (bot := row["agent_id"]) != subject_id:
                said = [f"由「{names.get(bot, bot)}」回复"]
            else:
                wake = {"mention": "仅回复 @ 消息", "every_message": "回复所有消息"}
                said = [wake.get(row["wake_mode"] or "", "回复")]
                said += [] if row["enabled"] else ["停用"]
                said += [row["group_note"]] if row["group_note"] else []
            title = f"渠道「{row['match']}」"
            out[f"chat/{_chat(row)}"] = part(
                title, spec, "，".join(said), absent="不回复", others=others
            )
        return out

    def _granted(self, bot: str) -> State:
        out: State = {}
        grants = self.plugins.grants
        for row in self.plugins.bot_plugins(bot):
            plugin, name = row["plugin_id"], row["name"]
            if not row["on"]:
                out[f"plugin/{plugin}"] = part(f"插件「{name}」", "off", "禁用", absent="启用")
            for action in row["actions"]:
                key = action["id"].split(".", 1)[1]
                picked = grants.picked(bot, plugin, key)
                shown = MODES[action["mode"]]
                out[f"action/{action['id']}"] = part(
                    f"{name}：{action['title']}", picked, shown, absent="默认"
                )
            own = grants.values(bot, plugin)
            for field in row["fields"]:
                value = own.get(field["key"])
                out[f"value/{plugin}/{field['key']}"] = part(
                    f"{name}：{field['title']}", value, _shown(field, value), absent="默认"
                )
        # Of a plugin that is off as well, or turning it on would look as if
        # all this had been chosen then.
        for row in self.plugins.bot_choices(bot):
            plugin, name = row["plugin_id"], row["name"]
            if not row["on"]:
                out.setdefault(
                    f"plugin/{plugin}", part(f"插件「{name}」", "off", "禁用", absent="启用")
                )
            titles = self.plugins.bot_actions(plugin)
            for key, mode in row["actions"].items():
                title = f"{name}：{titles[key]}"
                out.setdefault(
                    f"action/{plugin}.{key}", part(title, mode, MODES[mode], absent="默认")
                )
            for key, value in row["values"].items():
                title = f"{name}：{key}"
                out.setdefault(f"value/{plugin}/{key}", part(title, value, absent="默认"))
        return out

    async def put(self, subject_id: str, key: str, value: Any) -> None:
        kind, _, rest = key.partition("/")
        if key == "persona":
            await self.agents.write_soul_body(subject_id, value)
        elif key == "paused":
            await self.agents.set_paused(subject_id, bool(value))
        elif not rest:
            await self.agents.set_header(subject_id, key, value)
        elif kind == "plugin":
            await self.plugins.set_bot_plugin(subject_id, rest, on=value != "off")
        elif kind == "action":
            plugin, action = rest.split(".", 1)
            await self.plugins.set_bot_plugin(subject_id, plugin, actions={action: value})
        elif kind == "value":
            plugin, name = rest.split("/", 1)
            await self.plugins.set_bot_plugin(subject_id, plugin, values={name: value})
        elif kind == "skill":
            await self.plugins.set_bot_skill(subject_id, rest, on=not value)
        elif kind == "file":
            _make_way(self.agents.agent_dir(subject_id), f"skills/{rest}")
            await _put_bot_file(self.agents, subject_id, rest, value)
        elif kind == "automation":
            await self._put_schedule(rest, value)
        elif kind == "chat":
            await self._put_binding(rest, value)

    def tidy(self, subject_id: str, keys: Iterable[str]) -> None:
        skills = self.agents.agent_dir(subject_id) / "skills"
        _tidy(skills, [key[5:] for key in keys if key.startswith("file/")])

    async def _put_schedule(self, schedule_id: str, spec: Mapping[str, Any] | None) -> None:
        there = {row["id"] for row in await self.schedules.list_schedules()}
        if spec is None:
            await self.schedules.delete(schedule_id)
        elif schedule_id not in there:
            given = {k: v for k, v in spec.items() if v != ""}
            await self.schedules.create(given, schedule_id=schedule_id)
        else:
            fixed = ("plugin_id", "job", "event")
            changes = {k: v for k, v in spec.items() if k not in fixed}
            await self.schedules.update(schedule_id, changes)

    async def _put_binding(self, chat: str, spec: Mapping[str, Any] | None) -> None:
        # Not by id: one made again has a new one.
        there = {_chat(row): row["id"] for row in await self.routing.list_bindings()}
        if spec is None:
            await self.routing.delete_binding(there[chat])
        elif chat in there:
            await self.routing.update_binding(there[chat], dict(spec))
        else:
            await self.routing.create_binding(dict(spec))

    async def about(self, subject_id: str) -> str:
        name = await self.name(subject_id)
        lines = [f'This is about the Bot "{name}" (id `{subject_id}`). As it is now:']
        return "\n".join([*lines, *_listed(await self.state(subject_id))])


_BINDING = (
    "agent_id", "channel", "chat_id", "chat_title", "match", "match_type", "wake_mode",
    "group_note", "allowlist", "enabled",
)  # fmt: skip


def _chat(row: Mapping[str, Any]) -> str:
    return "/".join((row["channel"], row["match_type"], row["chat_id"] or row["match"]))


def _schedule_spec(row: Mapping[str, Any]) -> dict[str, Any]:
    keys = ("title", "agent_id", "cron", "timezone", "message", "event", "job")
    spec = {k: row[k] for k in keys if row[k]} | {"enabled": row["enabled"]}
    # Said even when there is none: left out, an update keeps what it is.
    spec["session_id"] = row["session_id"] or ""
    if row["kind"] == "job":
        spec["plugin_id"] = row["plugin_id"]
    return spec


def _shown(field: Mapping[str, Any], value: Any) -> str:
    if value in (None, "", []):
        return "默认" if field.get("scope") == "bot" else "未填写"
    if isinstance(value, bool):
        return "开" if value else "关"
    if isinstance(value, list):
        return "、".join(str(v) for v in value)
    for option in field.get("options") or ():
        if option.get("value") == value:
            return str(option.get("label") or value)
    return str(value)


class PluginSubject:
    def __init__(self, agents: Agents, plugins: Plugins) -> None:
        self.agents = agents
        self.plugins = plugins

    async def name(self, subject_id: str) -> str:
        return str((await self.plugins.get(subject_id))["name"])

    async def state(self, subject_id: str) -> State:
        plugin = await self.plugins.get(subject_id)
        settings = await self.plugins.settings(subject_id)
        out: State = {}
        for field in settings["fields"]:
            value = settings["values"].get(field["key"])
            out[f"setting/{field['key']}"] = part(
                field["title"],
                value,
                _shown(field, value),
                absent="未填写",
                long=field["type"] == "text" and bool(value),
            )
        grants = self.plugins.grants
        for info in await self.agents.list_agents():
            if not grants.uses(info.id, subject_id):
                out[f"bot/{info.id}"] = part(f"Bot「{info.name}」", "off", "禁用", absent="启用")
            for action, title in self.plugins.bot_actions(subject_id).items():
                if picked := grants.picked(info.id, subject_id, action):
                    out[f"action/{info.id}/{action}"] = part(
                        f"{info.name}：{title}", picked, MODES[picked], absent="默认"
                    )
        # Last, so that what it needs is back before it is turned on again.
        on = bool(plugin["enabled"])
        out["enabled"] = part("状态", on, "已启用" if on else "未启用", absent="未安装")
        # After that: a secret that is taken out again does not come back when
        # something else refuses to.
        digests = await self.plugins.secret_digests(subject_id)
        for field in settings["secret_fields"]:
            digest = digests.get(field["key"])
            shown = "已填写" if digest else "未填写"
            out[f"secret/{field['key']}"] = part(field["title"], digest, shown, absent="未填写")
        return out

    async def put(self, subject_id: str, key: str, value: Any) -> None:
        kind, _, rest = key.partition("/")
        if key == "enabled":
            await (self.plugins.enable if value else self.plugins.disable)(subject_id)
        elif kind == "setting":
            await self.plugins.update_settings(subject_id, {rest: value})
        elif kind == "secret" and value is None:
            await self.plugins.update_settings(subject_id, {rest: ""})
        elif kind == "bot":
            await self.plugins.set_bot_plugin(rest, subject_id, on=value != "off")
        elif kind == "action":
            bot, action = rest.split("/", 1)
            await self.plugins.set_bot_plugin(bot, subject_id, actions={action: value})

    def tidy(self, subject_id: str, keys: Iterable[str]) -> None:
        pass

    async def about(self, subject_id: str) -> str:
        plugin = await self.plugins.get(subject_id)
        settings = await self.plugins.settings(subject_id)
        there = set(settings["secrets_configured"])
        lines = [
            f'This is about the plugin "{plugin["name"]}" (id `{subject_id}`), which is '
            f"{'on' if plugin['enabled'] else 'off'}. {plugin['desc']}",
        ]
        if plugin["problems"]:
            lines += ["What is wrong with it: " + "; ".join(plugin["problems"])]
        if settings["fields"]:
            lines += ["Settings (key, title, value now):"]
        for field in settings["fields"]:
            said = [f"{field['key']} ({field['title']}): {settings['values'].get(field['key'])!r}"]
            said += ["required"] if field.get("required") else []
            options = [str(o.get("value")) for o in field.get("options") or ()]
            said += [f"one of {', '.join(options)}"] if options else []
            said += [str(field["description"])] if field.get("description") else []
            lines += ["- " + " — ".join(said)]
        if settings["secret_fields"]:
            lines += ["Secrets (key, title):"]
        for field in settings["secret_fields"]:
            said = [f"{field['key']} ({field['title']}): "]
            said[0] += "set" if field["key"] in there else "not set"
            said += ["required"] if field.get("required") else []
            said += [str(field["description"])] if field.get("description") else []
            lines += ["- " + " — ".join(said)]
        if guide := self.plugins.guide(subject_id):
            lines += ["", "How to set it up, by its author:", "<<<", guide.strip(), ">>>"]
        return "\n".join(lines)


class SkillSubject:
    """``shared:<name>`` or ``<bot>:<name>``. A plugin's own (``plugin:…``) can
    be talked about, but is changed with its plugin only."""

    def __init__(self, agents: Agents, plugins: Plugins) -> None:
        self.agents = agents
        self.plugins = plugins

    def _skills(self, owner: str) -> Path:
        home = self.agents.data_dir if owner == "shared" else self.agents.agent_dir(owner)
        return home / "skills"

    def _folder(self, subject_id: str) -> tuple[str, str, Path]:
        owner, _, name = subject_id.partition(":")
        if owner == "plugin":
            owner, _, name = name.partition(":")
            dirs = self.plugins.plugin_skill_dirs()
            base = next((Path(d) for d, plugin in dirs.items() if plugin == owner), None)
            owner = f"plugin:{owner}"
        else:
            base = self._skills(owner)
        # A name is one folder, never a way out of ``base``.
        if base is None or not name or "/" in name or name.startswith("."):
            raise KeyError(f"no skill {subject_id!r}")
        if not (base / name).is_dir():
            raise KeyError(f"no skill {subject_id!r}")
        return owner, name, base / name

    async def name(self, subject_id: str) -> str:
        return self._folder(subject_id)[1]

    async def state(self, subject_id: str) -> State:
        owner, name, folder = self._folder(subject_id)
        if owner.startswith("plugin:"):
            return {}
        # What is behind a link is the skill as well. But when a turn puts one in
        # the folder's place, or higher up, the files seen after it are not what
        # it changed.
        root, there = self.agents.data_dir, Path(os.path.realpath(folder))
        at_home = there == Path(os.path.realpath(root)) / folder.relative_to(root)
        link = None if at_home else str(there)
        shown = f"指向 {link} 的链接" if link else "普通文件夹"
        out = {"link": part("文件夹", link, shown)}
        out |= {
            f"file/{path}": _file_part("步骤" if path == MAIN else path, value)
            for path, value in _files(folder).items()
        }
        for info in await self.agents.list_agents():
            if name in self.plugins.grants.skills_off(info.id):
                out[f"bot/{info.id}"] = part(f"Bot「{info.name}」", True, "停用", absent="启用")
        return out

    async def put(self, subject_id: str, key: str, value: Any) -> None:
        owner, _, name = subject_id.partition(":")
        kind, _, rest = key.partition("/")
        if kind == "bot":
            await self.plugins.set_bot_skill(rest, name, on=not value)
            return
        if kind == "link":
            raise ValueError("文件夹和链接之间的替换需要手动恢复")
        # Not ``_folder``: a turn may have deleted all of it.
        folder = self._skills(owner) / name
        _make_way(folder, rest)
        if owner != "shared":
            await _put_bot_file(self.agents, owner, f"{name}/{rest}", value)
        elif value is None or "digest" not in value:
            _put_file(folder / rest, value)

    def tidy(self, subject_id: str, keys: Iterable[str]) -> None:
        owner, _, name = subject_id.partition(":")
        paths = [key[5:] for key in keys if key.startswith("file/")]
        folder = self._skills(owner) / name
        if folder.is_symlink():
            _tidy(folder, paths)
        else:
            _tidy(folder.parent, [f"{name}/{path}" for path in paths])

    async def about(self, subject_id: str) -> str:
        owner, name, folder = self._folder(subject_id)
        lines = [f"This is about the skill `{name}`; its files are in {folder}."]
        if owner.startswith("plugin:"):
            lines += ["It comes with a plugin and is read-only: explain it, don't change it."]
        for path, value in _files(folder).items():
            if "text" in value:
                lines += ["", f"{path}:", "<<<", value["text"].strip(), ">>>"]
            elif "link" in value:
                lines += ["", f"{path}: a link to {value['link']}"]
            else:
                lines += ["", f"{path}: {value['bytes']} bytes"]
        return "\n".join(lines)

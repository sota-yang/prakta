"""``bot``, ``skill`` and ``model``: who works, with what."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .table import Command, CommandError, Here, Noun, Param, Reply
from .text import lines, part

#: What a Bot's model can be asked for; a Worker's engine knows more.
EFFORTS = ("low", "medium", "high", "xhigh", "max")
COLORS = ("olive", "teal", "cyan", "blue", "indigo", "violet", "magenta", "pink")

BOT = Param("id", "The Bot.", required=True, bare=True, shown="BOT")
PROFILE = (
    Param("description", "One line saying what it is for."),
    Param("model", "A model's id (`prakta model list`); an empty one is the owner's default."),
    Param("effort", f"{', '.join(EFFORTS)}; an empty one is the default."),
    Param("color", f"{', '.join(COLORS)}."),
    Param(
        "instructions",
        "The whole text of its instructions, Markdown; what it has now is replaced.",
        from_file=True,
    ),
)


async def list_(here: Here) -> Reply:
    items = (await here.api.get("/api/agents"))["items"]
    return Reply(lines(map(_line, items), none="no Bots"), items)


async def show(here: Here, id: str) -> Reply:
    bot = await here.api.get(f"/api/agents/{part(id)}")
    soul = bot.get("soul") or {}
    said = [
        _line(bot),
        f"model: {bot.get('model') or 'the default'}, effort: {bot.get('effort') or 'the default'}",
        "",
        "instructions:",
        soul.get("body_md") or soul.get("content") or "(none)",
    ]
    return Reply("\n".join(said), bot)


async def create(here: Here, id: str, name: str, **profile: str) -> Reply:
    bot = await here.api.post("/api/agents", {"id": id, "name": name, **_profile(profile)})
    return Reply(f"created {_line(bot)}", bot)


async def update(here: Here, id: str, name: str | None = None, **changes: Any) -> Reply:
    body = _profile(changes)
    if name is not None:
        body["name"] = name
    if not body:
        raise CommandError("say what to change")
    if not body.get("persona", "x").strip():
        raise CommandError("the instructions are empty")
    bot = await here.api.patch(f"/api/agents/{part(id)}", body)
    return Reply(f"updated {_line(bot)}", bot)


def _profile(given: Mapping[str, Any]) -> dict[str, Any]:
    body = dict(given)
    if "instructions" in body:
        body["persona"] = body.pop("instructions")
    return body


async def delete(here: Here, id: str) -> Reply:
    await here.api.delete(f"/api/agents/{part(id)}")
    return Reply(f"deleted {id}")


def _line(bot: Mapping[str, Any]) -> str:
    about = f"  {bot['description']}" if bot.get("description") else ""
    return f"{bot['id']}  {bot['name']}{about}"


# -- skill ---------------------------------------------------------------------------


async def list_skills(here: Here, bot: str = "") -> Reply:
    items = (await here.api.get("/api/skills"))["items"]
    if bot:
        items = [s for s in items if bot in s["used_by"]]
    shown = [f"{s['id']}  {s['title']}\n  {s['folder']}" for s in items]
    return Reply(lines(shown, none="no skills"), items)


async def allow_skill(here: Here, id: str, bot: str, enabled: bool) -> Reply:
    skill = await here.api.patch(f"/api/agents/{part(bot)}/skills/{part(id)}", {"on": enabled})
    return Reply(f"{bot}  {id}  {'on' if enabled else 'off'}", skill)


# -- model ---------------------------------------------------------------------------


async def list_models(here: Here) -> Reply:
    config = await here.api.get("/api/models")
    shown = [
        f"{m['id']}  {m['title']}{'  (default)' if m['id'] == config['default_model'] else ''}"
        for m in config["models"]
    ]
    return Reply(lines(shown, none="no models; the owner connects one under settings"), config)


BOTS = Noun(
    "bot",
    "who works for the owner",
    (
        Command("bot", "list", "every Bot", list_),
        Command("bot", "show", "its instructions, model and effort", show, (BOT,)),
        Command(
            "bot",
            "create",
            "make a new Bot",
            create,
            (
                Param(
                    "id",
                    "Small letters, digits, - and _; it cannot change later.",
                    required=True,
                    bare=True,
                    shown="BOT",
                ),
                Param("name", "What the owner calls it.", required=True),
                *PROFILE,
            ),
        ),
        Command(
            "bot",
            "update",
            "change what it is and works with",
            update,
            (BOT, Param("name", "What the owner calls it."), *PROFILE),
        ),
        Command("bot", "delete", "delete a Bot the owner named for it", delete, (BOT,)),
    ),
)

SKILLS = Noun(
    "skill",
    "a folder with a SKILL.md; its files are changed as files",
    (
        Command(
            "skill",
            "list",
            "every skill and its folder",
            list_skills,
            (Param("bot", "Only those this Bot uses."),),
        ),
        Command(
            "skill",
            "allow",
            "give a Bot a skill or take it away",
            allow_skill,
            (
                Param("id", "The skill.", required=True, bare=True, shown="SKILL"),
                Param("bot", "The Bot.", required=True),
                Param("enabled", "Whether it has it.", bool, required=True, on_off=True),
            ),
        ),
    ),
)

MODELS = Noun(
    "model",
    "what Bots think with",
    (Command("model", "list", "every model there is", list_models),),
)

"""``automation`` and ``channel``: what sets a Bot to work, and where it answers."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .table import Command, CommandError, Here, Noun, Param, Reply
from .text import lines, part

WAKES = ("mention", "every_message")

AUTOMATION = Param("id", "The automation.", required=True, bare=True, shown="AUTOMATION")
TITLE = Param("title", "What the owner calls it.")
MESSAGE = Param("message", "What the Bot is told each time, complete on its own.", from_file=True)
TIME = (
    Param("when", 'In words, such as "每天 9:00".'),
    Param("cron", "Five fields.", shown="FIELDS"),
    Param("timezone", "Without it, the owner's."),
)
CONVERSATION = Param(
    "conversation",
    "Where it goes, such as dm-<bot> for a main chat; without it, a conversation of its own, "
    "where each run starts afresh.",
)
ENABLED = Param("enabled", "Whether it works.", bool, on_off=True)


async def list_(here: Here, bot: str = "") -> Reply:
    items = (await here.api.get("/api/schedules", agent_id=bot))["items"]
    return Reply(lines(map(_line, items), none="no automations"), items)


async def events(here: Here) -> Reply:
    items = (await here.api.get("/api/events"))["items"]
    shown = (f"{e['id']}  {e['plugin_name']}: {e['title']}" for e in items)
    return Reply(lines(shown, none="no plugin that is on reports anything"), items)


async def create(
    here: Here,
    bot: str,
    message: str = "",
    plugin: str = "",
    job: str = "",
    conversation: str = "",
    enabled: bool = True,
    **given: str,
) -> Reply:
    if sum(key in given for key in ("when", "cron", "event")) != 1:
        raise CommandError("give one of --when, --cron and --event")
    if bool(plugin) != bool(job) or bool(message) == bool(job):
        raise CommandError("give --message, or --plugin with --job")
    body = {"agent_id": bot, "enabled": enabled, **given}
    body |= {"message": message} if message else {"plugin_id": plugin, "job": job}
    if conversation:
        body["session_id"] = conversation
    made = await here.api.post("/api/schedules", body)
    return Reply(f"created {_line(made)}", made)


async def update(here: Here, id: str, conversation: str | None = None, **changes: Any) -> Reply:
    if conversation is not None:
        changes["session_id"] = conversation
    if not changes:
        raise CommandError("say what to change")
    made = await here.api.patch(f"/api/schedules/{part(id)}", changes)
    return Reply(f"updated {_line(made)}", made)


async def delete(here: Here, id: str) -> Reply:
    await here.api.delete(f"/api/schedules/{part(id)}")
    return Reply(f"deleted {id}")


def _line(made: Mapping[str, Any]) -> str:
    state = "on" if made.get("enabled") else "off"
    at = made.get("when") or made.get("cron") or ""
    title = made.get("title") or made.get("message") or made.get("job") or ""
    to = f"  -> {made['session_id']}" if made.get("session_id") else ""
    return f"{made['id']}  {state}  {made['agent_id']}  {at}  {title}{to}"


# -- channel -------------------------------------------------------------------------


async def list_channels(here: Here, bot: str = "") -> Reply:
    bound = (await here.api.get("/api/bindings", agent_id=bot))["items"]
    free = [] if bot else (await here.api.get("/api/bindings/unbound"))["items"]
    shown = [_channel_line(b) for b in bound]
    shown += [_free_line(chat) for chat in free]
    return Reply(lines(shown, none="no chats yet"), {"bound": bound, "without_bot": free})


async def update_channel(
    here: Here,
    id: str,
    bot: str = "",
    wake: str = "",
    note: str | None = None,
    enabled: bool | None = None,
) -> Reply:
    given = {"agent_id": bot or None, "wake_mode": wake or None, "group_note": note}
    changes = {k: v for k, v in (given | {"enabled": enabled}).items() if v is not None}
    if not changes:
        raise CommandError("say what to change")
    bound = (await here.api.get("/api/bindings"))["items"]
    channel, _, chat = id.partition("/")
    known = [
        b
        for b in bound
        if b["id"] == id or (chat and (b["channel"], b.get("chat_id")) == (channel, chat))
    ]
    if known:
        view = await here.api.patch(f"/api/bindings/{part(known[0]['id'])}", changes)
        return Reply(_channel_line(view), view)
    free = (await here.api.get("/api/bindings/unbound"))["items"]
    found = next((c for c in free if (c["channel"], c["chat_id"]) == (channel, chat)), None)
    if found is None:
        raise CommandError(f"no chat {id!r}; `prakta channel list` shows them")
    if not bot:
        raise CommandError("no Bot answers there yet; say which with --bot")
    title = found["chat_title"]
    made = await here.api.post(
        "/api/bindings",
        {
            "channel": channel,
            "chat_id": chat,
            "chat_title": title,
            "match": title or chat,
            "match_type": "group",
            **changes,
        },
    )
    return Reply(_channel_line(made), made)


async def delete_channel(here: Here, id: str) -> Reply:
    await here.api.delete(f"/api/bindings/{part(id)}")
    return Reply(f"no Bot answers {id} now")


def _channel_line(bound: Mapping[str, Any]) -> str:
    wake = f"  wakes on {bound['wake_mode']}" if bound.get("wake_mode") else ""
    off = "" if bound.get("enabled", True) else "  off"
    return f"{bound['id']}  {bound['agent_id']}  {bound['channel']}  {bound['match']}{wake}{off}"


def _free_line(chat: Mapping[str, Any]) -> str:
    sender = f"{chat.get('last_sender_name') or '?'} ({chat.get('last_sender_id') or '?'})"
    return f"{chat['channel']}/{chat['chat_id']}  no Bot  {chat['chat_title']}  last from {sender}"


AUTOMATIONS = Noun(
    "automation",
    "sets a Bot to work at a time, or when a plugin reports something",
    (
        Command(
            "automation",
            "list",
            "when each runs and for which Bot",
            list_,
            (Param("bot", "Only this Bot's."),),
        ),
        Command("automation", "events", "what plugins can report", events),
        Command(
            "automation",
            "create",
            "set one up, by --when, --cron or --event",
            create,
            (
                Param("bot", "The Bot it sets to work.", required=True),
                TITLE,
                MESSAGE,
                *TIME,
                Param(
                    "event",
                    "Each time a plugin reports it, in a task of its own.",
                    shown="PLUGIN.EVENT",
                ),
                CONVERSATION,
                Param("plugin", "Run a plugin's job instead of a message."),
                Param("job", "Which."),
                ENABLED,
            ),
        ),
        Command(
            "automation",
            "update",
            "change it, or switch it on or off",
            update,
            (AUTOMATION, TITLE, MESSAGE, *TIME, CONVERSATION, ENABLED),
        ),
        Command("automation", "delete", "delete it", delete, (AUTOMATION,)),
    ),
)

CHANNEL = Param(
    "id",
    "Its id, or <channel>/<chat id> for a chat no Bot answers yet.",
    required=True,
    bare=True,
    shown="CHAT",
)
CHANNELS = Noun(
    "channel",
    "a chat outside Prakta and the Bot that answers there",
    (
        Command(
            "channel",
            "list",
            "every chat and who answers, and those nobody answers",
            list_channels,
            (Param("bot", "Only this Bot's."),),
        ),
        Command(
            "channel",
            "update",
            "say which Bot answers a chat, and how",
            update_channel,
            (
                CHANNEL,
                Param("bot", "The Bot that answers."),
                Param("wake", "What wakes it in a group.", choices=WAKES),
                Param("note", "What the Bot is told about this chat.", from_file=True),
                ENABLED,
            ),
        ),
        Command(
            "channel",
            "delete",
            "no Bot answers it any more",
            delete_channel,
            (Param("id", "The chat's id.", required=True, bare=True, shown="CHAT"),),
        ),
    ),
)

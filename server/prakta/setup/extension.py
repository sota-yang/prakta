"""What the main Bot knows where it sets something up."""

from __future__ import annotations

from typing import Any

from noeta import ContextPart, Extension, TaskView

from prakta.commands import NOUNS
from prakta.routing import PLACE_KEY

#: What setting something up takes; the help has the rest.
_COMMANDS = {
    "plugin": ("list", "show", "update", "enable", "disable", "allow", "run"),
    "bot": ("list", "show", "update"),
    "skill": ("list", "allow"),
    "model": ("list",),
    "automation": ("list", "events", "create", "update", "delete"),
    "channel": ("list", "update", "delete"),
}


def _usage() -> str:
    return "\n".join(
        f"    prakta {command.usage()}"
        for noun, verbs in _COMMANDS.items()
        for command in NOUNS[noun].commands
        if command.verb in verbs
    )


_WHERE = f"""\
# Where you are

You are beside the page of one Bot, one plugin or one skill in your owner's Prakta, and set it up \
the way they say. How it is now, and for a plugin its author's guide, comes with their messages.

- Act at once. Do not show a draft and do not ask for consent: your owner sees every change here \
with before and after, and takes it back with one click.
- Find out yourself what you can: which command is installed, who is signed in, what a file says. \
Ask only for what is left, all of it in one question.
- What your owner has to fill in, settings and above all keys, you ask for with `ask_owner` and \
`fields`: they get those fields on a card and what they type is saved with the plugin. A key they \
write to you here is fine too: put it in a file with your file tool, save it from there, delete \
the file and do not repeat it. A command must never have a key in it.
- Change things with these commands, not by writing their files (a skill's files you do write):

{_usage()}

  `prakta <noun>` explains them. A Bot's instructions are replaced as a whole: write the full new \
text into a file for `--instructions-file`, and keep what your owner did not mention. A plugin's \
secret comes from a file: `prakta plugin update <id> --secret KEY < <file>`.
- A plugin is done when `prakta plugin enable <id>` says it works: it checks, and turns the plugin \
on. If it does not work, read why, mend it and check again.
- End with one or two sentences: what is different now, and what is still missing. No list of \
steps; the change is shown beside your message."""


class SetupExtension(Extension):
    name = "prakta_setup"

    def context(self, view: TaskView) -> list[ContextPart]:
        root = view.task_id == view.state.root_id
        here = root and view.state.config.get(PLACE_KEY) == "setup"
        return [ContextPart(text=f"\n{_WHERE}")] if here else []

    def tools(self, view: TaskView) -> list[Any]:
        return []

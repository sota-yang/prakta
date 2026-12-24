"""What the main Bot knows where it sets something up."""

from __future__ import annotations

from typing import Any

from noeta import ContextPart, Extension, TaskView

from prakta.routing import PLACE_KEY

_WHERE = """\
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

    P="${PRAKTA_CLI:-prakta}"
    "$P" plugin list | show <id> | set <id> key=value … | connect <id> | disable <id>
    "$P" plugin set <id> --secret KEY < <file with the value>        (--clear KEY removes it)
    "$P" plugin run <id> -- <command>        (its secrets are in the command's environment)
    "$P" plugin allow <id> --bot <bot id> [--action <name>=allow|ask|off] [--off]
    "$P" agent show <id>
    "$P" agent update <id> --name … --description … --model … --effort … --persona-file <file>
    "$P" schedule list | create | update | delete        "$P" binding list | set

  `--persona-file` replaces the whole text below the header: write the full new text, and keep \
what your owner did not mention. The skill `prakta-cli` has the rest.
- A plugin is done when `plugin connect <id>` says it works: it checks, and turns the plugin on. \
If it does not work, read why, mend it and check again.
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

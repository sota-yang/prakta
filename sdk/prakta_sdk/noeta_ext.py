"""The ready-to-use noeta ``Extension`` base for outbound channels.

:class:`prakta_sdk.channels.OutboundExtension` is the noeta-free cursor
helper; this module binds it to the public ``noeta.Extension`` interface so a
channel plugin can subclass :class:`OutboundChannelExtension` and implement
:meth:`send_message` / :meth:`messages_for`.

Importing this module requires noeta (already present in every Prakta
runtime); the rest of ``prakta_sdk`` stays dependency-free.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from noeta import Extension

from .channels import OutboundExtension, OutboundMessage

if TYPE_CHECKING:
    from noeta.core.events import Recorded
    from noeta.core.extension import TaskView


class OutboundChannelExtension(OutboundExtension, Extension):
    """A noeta Extension that forwards task events to a channel.

    The delivered-through cursor is recorded under ``self.name`` via
    ``view.record``, so noeta redelivers events after a crash and the cursor
    is read back from folded extension state (Decision 28).
    """

    async def send_message(self, message: OutboundMessage) -> str:
        """Post one message to the platform; return its message id."""
        raise NotImplementedError

    async def on_event(self, view: TaskView, recorded: Recorded) -> None:
        await self.handle_event(view, recorded, send=self.send_message)

    def delivered_through(self, view: TaskView) -> int | None:
        return self.delivered_through_cursor(view)

"""The owner's own Telegram account as a channel plugin."""

from .channel import TelegramOwnChannel
from .check import check

__all__ = ["TelegramOwnChannel", "check"]

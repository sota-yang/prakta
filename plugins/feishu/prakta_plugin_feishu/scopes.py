"""What the bot's app is asked to be allowed, and what for."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Need:
    what_for: str
    scope: str
    #: Broader or older scopes that do as well.
    or_else: tuple[str, ...] = ()

    def met(self, granted: Iterable[str]) -> bool:
        return not {self.scope, *self.or_else}.isdisjoint(granted)


NEEDS = (
    Need("接收私聊消息", "im:message.p2p_msg:readonly", ("im:message.p2p_msg",)),
    Need("接收 @ 机器人的群消息", "im:message.group_at_msg:readonly", ("im:message.group_at_msg",)),
    Need("发送消息", "im:message:send_as_bot", ("im:message", "im:message:send")),
    Need("读取历史消息、图片和文件", "im:message:readonly", ("im:message",)),
    Need("读取群名称", "im:chat:readonly", ("im:chat", "im:chat:read")),
    Need("读取成员姓名", "contact:user.base:readonly"),
    Need("添加表情回应", "im:message.reactions:write_only", ("im:message",)),
)
#: Sensitive: an admin of the company has to approve it.
ALL_MESSAGES = Need("接收群里的所有消息", "im:message.group_msg")


def needs(*, all_messages: bool) -> tuple[Need, ...]:
    return (*NEEDS, ALL_MESSAGES) if all_messages else NEEDS

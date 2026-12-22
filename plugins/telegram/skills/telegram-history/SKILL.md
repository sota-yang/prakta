---
name: telegram-history
description: 读取、搜索 Prakta 机器人能到达的 Telegram 聊天里更早的消息。需要这段对话之前在 Telegram 里说过什么，或要搜某个聊天时用。
---

# Telegram history through the bot

The Telegram bot cannot read a chat's earlier messages or search it: Telegram
only gives a bot the messages that arrive while it runs. Do not try the Bot
API for this; it has no history or search method.

What you can use instead:

1. **This conversation.** In a group bound with "@ it", messages between
   mentions arrive as background with the next mention; read them there.
2. **The owner's own account.** If the `telegram` skill (from the Telegram
   own-account plugin) is available, use its `prakta-telegram-history`
   command: it reads and searches any chat the owner is in.
3. **Ask.** If neither is available, tell the person you can only see
   messages sent since you joined, and ask them to paste or forward what you
   need. The owner can install the Telegram own-account plugin for history.

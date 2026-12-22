# Telegram bot

Connects a Telegram bot to Prakta: DMs to the bot and the groups it is in reach
the agents they are bound to, and the agents answer through the bot.

## Set up

1. Create a bot with [@BotFather](https://t.me/BotFather) (`/newbot`) and paste
   its token as the **Bot token** secret.
2. Fill in **Your Telegram user id** (a numeric id; bots such as @userinfobot
   tell you yours). Your messages count as the owner's; everyone else is a
   person in the chat.
3. Turn the bot's privacy mode **off** in @BotFather (`/setprivacy` →
   *Disable*), then remove the bot from each group and add it back — Telegram
   applies the change only to groups the bot joins afterwards.

With privacy mode on, a bot in a group only receives messages that @-mention
it, reply to it, or are commands. That breaks two things:

- groups bound with **every message**: the agent never sees the rest;
- groups bound with **@ it**: the agent loses the conversation around the
  mention, which Prakta keeps as background for the next time it is called.

## How it behaves

- Receives through long polling (`getUpdates`); nothing to expose to the
  internet. A webhook set on the same bot elsewhere blocks polling.
- Forum topics are kept apart: replies go back into the topic they came from.
- Photos, files, stickers and voice messages reach the agent as a short
  placeholder such as `[photo]`, plus the caption.
- Only the poll position and the few messages Prakta could not take yet are
  stored, under the plugin's data folder; chat history is never kept.

## Reading earlier messages

A bot cannot read a chat's history or search it: Telegram only hands bots the
messages that arrive while they run. For history and search, use the
**Telegram own account** plugin (`telegram_own`), which runs as your own
account.

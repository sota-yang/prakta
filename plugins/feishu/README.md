# Feishu / Lark bot

Connects a Feishu (or Lark) app bot to Prakta: DMs to the bot and the groups it
is in reach the agents they are bound to, and the agents answer as the bot.

## Set up

The main Bot does it from the plugin's page, following [SETUP.md](SETUP.md).

### All group messages need admin approval

Without `im:message.group_msg` the bot only receives group messages that
@-mention it. That breaks two things:

- groups bound with **every message**: the agent never sees the rest;
- groups bound with **@ it**: the agent loses the conversation around the
  mention, which Prakta keeps as background for the next time it is called.

`im:message.group_msg` is a sensitive permission: your tenant's admin must
approve it when you publish the app version.

## How it behaves

- Topics and threads are kept apart: answers go back into the thread the
  message came from.
- Images, files, cards and the like reach the agent as a placeholder such as
  `[image]`; rich-text posts arrive as their text.
- Answers are plain text; people the agent mentions are @-mentioned.
- Names come from the contact API; without `contact:user.base:readonly`
  people show as their `open_id`.

## Reading earlier messages and search

Agents use the official `lark-cli` (the `feishu-history` skill teaches the
commands). When `lark-cli` is installed on the machine running Prakta, the
plugin adds a lark-cli profile named `prakta-feishu` with this app's
credentials, without switching your active profile. To pick up a changed
App Secret, run `lark-cli profile remove prakta-feishu` and restart the
plugin. Reading group history as the bot needs `im:message.group_msg` too.

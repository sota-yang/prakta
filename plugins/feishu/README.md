# Feishu / Lark bot

Connects a Feishu (or Lark) app bot to Prakta: DMs to the bot and the groups it
is in reach the agents they are bound to, and the agents answer as the bot.

## Set up

1. In the developer console (open.feishu.cn/app, or open.larksuite.com/app for
   Lark) create a custom app and turn on its **Bot** capability.
2. Paste the app's **App ID** and **App Secret** as secrets, pick the
   **Platform**, and fill in **Your Feishu id** (your `open_id` under this app,
   `ou_…`; your `user_id` or `union_id` work too).
3. Permissions (*Permissions & Scopes*):
   - receive DMs to the bot: `im:message.p2p_msg:readonly`
   - receive messages that @-mention the bot in groups: `im:message.group_at_msg:readonly`
   - receive **all** group messages: `im:message.group_msg` — see below
   - send as the bot: `im:message:send_as_bot`
   - read a replied-to message, chat names and people's names:
     `im:message:readonly`, `im:chat:readonly`, `contact:user.base:readonly`
4. Events (*Events & Callbacks*): choose **receive events through a persistent
   connection** (long connection) and add `im.message.receive_v1`. Enable the
   plugin first: the console only saves this mode while a connection is open.
   Nothing needs to be reachable from the internet.
5. Publish a version of the app and have it approved, then add the bot to the
   groups you want.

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

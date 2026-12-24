# Feishu / Lark

Two accounts, either of which is enough:

- **A bot** of your own (a Feishu app): people write to it, or @-mention it in
  groups, and your Bots answer as the bot.
- **Your account**: your Bots look up and work with your messages, documents,
  calendar and tasks as you, through the official `lark-cli`.

You sign in to each on the plugin's page by opening a link and confirming. There
is nothing to copy and nothing to set up in the developer console.

## What the bot is allowed

The page Feishu opens lists every permission before you confirm:

| Permission | What for |
|---|---|
| `im:message.p2p_msg:readonly` | messages people write to the bot |
| `im:message.group_at_msg:readonly` | group messages that @-mention it |
| `im:message:send_as_bot` | answering |
| `im:message:readonly` | earlier messages, pictures and files |
| `im:chat:readonly` | the names of groups |
| `contact:user.base:readonly` | the names of people |
| `im:message.reactions:write_only` | the reaction that says a Bot is at work |
| `im:message.group_msg` | every message of a group; only with **接收群里的所有消息** on, and an admin of your company has to approve it |

What is missing is named on the plugin's page; signing in to the bot once more
adds it.

Without the last one, a Bot that is called in a group does not know what was said
there before. It cannot look it up either: in a chat with other people a Bot has
no access to `lark-cli` or any login. You can ask for a summary of a group in your
own conversation with a Bot, which then reads it as you.

## How it behaves

- Topics and threads are kept apart: answers go back into the thread the message
  came from.
- Pictures and files sent to the bot, or quoted when calling it, are saved on the
  machine for the Bot to open.
- Answers are shown with their formatting; tables become lists. Questions with
  choices are cards with buttons.

## Calling a Bot with /ai

This was the separate plugin `feishu_own` once. If you used it: turn this on, set
the same advanced settings here, and uninstall the old entry, which no longer runs.

Off at first. With **在聊天中用 /ai 调用 Bot** on, you write `/ai` and a question in
any chat of yours, and the answer comes from your account, signed `Prakta 代发`.
Feishu may restrict personal accounts that send messages automatically.

Feishu has no event stream for a person's own account, so your most recently
active chats are checked every 20 seconds (20 chats by default; both are advanced
settings). A chat that just became active is noticed after about six checks, and
replies inside threads of ordinary groups are not seen. Only the position in each
chat is stored, not the messages.

## Where the credentials are

The bot's App ID and App Secret are in Prakta's secrets file, and `lark-cli` gets
them as the profile `prakta-feishu`. Your own login stays in `lark-cli`, which
refreshes it; Prakta never sees it.

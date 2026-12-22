# Feishu / Lark own account

Runs as **your own Feishu (or Lark) account**, not a bot: agents see the chats
you are in and can answer from your account when you call them with `/ai`.

## Limitation: polling, not real time

Feishu delivers events only to apps (bots); there is no event stream for a
person's own account. This plugin therefore checks your most recently active
chats for new messages every **Check every** seconds (20 by default). Expect:

- a delay of up to that interval (plus a few seconds) before an agent sees a
  message;
- a chat that just became active (a first DM, a new group) to be picked up
  at the next refresh of the chat list, about every six checks;
- only the **Chats checked** most recently active chats (20 by default) to be
  watched; messages in quieter chats are seen once those chats become active
  again;
- replies inside threads of ordinary groups are not seen (only messages in
  the chat itself);
- every check to cost Open API calls on your behalf. When Feishu answers that
  the rate limit is hit, the plugin waits a minute or more before the next
  check. Raise the interval if you see that often.

Messages that arrived while Prakta was down are picked up when it starts again.

## Set up

Everything goes through the official `lark-cli`, which keeps your login and
refreshes it; Prakta never stores your tokens.

1. Install `lark-cli` on the machine running Prakta and set it up with an app
   of your tenant (`lark-cli config init`).
2. Log in as yourself: `lark-cli auth login --domain im,contact`. The app needs
   the user scopes to read your chats and messages (`im:chat:readonly`,
   `im:message:readonly`), read names (`contact:user.base:readonly`) and send
   as you (`im:message.send_as_user`).
3. If that login lives in a non-default lark-cli profile, put its name in
   **lark-cli profile**. If the Prakta service cannot find `lark-cli` on its
   PATH, give the full path in **lark-cli command**.

## How it behaves

- In a chat you have not bound, nothing happens unless **you** write `/ai` in
  a message: that message (without `/ai`) goes to the agent. In bound chats,
  other people's messages follow the binding; yours stay context unless they
  contain `/ai`.
- Everything Prakta sends from your account ends with the line `Prakta 代发`.
- Only per-chat positions (the time of the newest message seen) are stored,
  under the plugin's data folder; messages are not.

## Reading earlier messages and search

Agents use `lark-cli` as you (`--as user`); the `feishu-own-history` skill
teaches the commands.

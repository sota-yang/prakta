# Telegram own account

Runs as **your own Telegram account** (not a bot), through Telethon (MTProto).
It sees every chat you are in, so agents can answer people who message you,
read a chat's earlier messages and search them.

## Risk: automating a user account

Telegram's terms allow third-party clients, but accounts that behave like
bots — mass messaging, fast automated replies to strangers, spam reports —
get limited or banned, and Telegram does not tell you why. Keep it to chats
you would answer yourself, bind few chats, and prefer the **Telegram bot**
plugin for groups where a bot is welcome. Use an account you can afford to
lose for anything heavier.

## Set up

1. Create an app at [my.telegram.org](https://my.telegram.org) → *API
   development tools* and paste **api_id** and **api_hash** as secrets.
2. Log in once on the machine running Prakta:

   ```sh
   TELEGRAM_API_ID=… TELEGRAM_API_HASH=… prakta-telegram-login
   ```

   It asks for your phone number, the login code and your 2FA password, and
   saves the session to `plugin-data/telegram_own/account.session` (only you
   can read it). `prakta-telegram-login --string` prints a session string to
   paste as the **Session string** secret instead.

The session is your account: whoever holds it can read and send as you.

## How it behaves

- Every message in every chat reaches Prakta, yours included. In a chat you
  have not bound, nothing happens unless **you** write `/ai` in a message:
  that message (without `/ai`) goes to the agent. In bound chats, other
  people's messages follow the binding; yours stay context unless they
  contain `/ai`.
- Everything Prakta sends from your account ends with the line `Prakta 代发`,
  so people can tell.
- Messages that arrive while Prakta is down are fetched when it reconnects.
- Photos, files and stickers reach the agent as a placeholder such as
  `[photo]`, plus the caption.

## History and search

Agents use the `prakta-telegram-history` command (the `telegram` skill
teaches it):

```sh
prakta-telegram-history --chats                       # recent chats and their ids
prakta-telegram-history <chat> --limit 50             # latest messages, oldest first
prakta-telegram-history <chat> --search "502"         # messages containing "502"
```

`<chat>` is an id, an `@username`, a `t.me` link or a chat title. The command
asks the running channel over a Unix socket in the plugin's data folder; it
works only while the plugin runs and is logged in.

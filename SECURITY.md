# Security

Prakta runs agents that execute commands and change files on your machines.
Please report what breaks its boundaries, and do it privately.

## Reporting

Use [Report a vulnerability](https://github.com/sota-yang/prakta/security/advisories/new)
on the repository's Security tab, not a public issue. Name the commit, the steps
and the impact you see. Fixes land on `main`; there are no older versions to patch.

## What is defended

A way around one of these is a vulnerability.

- **One owner.** The API and the web UI need the owner's token or a session made
  with it. Two things have a key of their own: a file a Bot handed over opens by
  a signed link that expires within two hours, and a machine connects with its
  own token.
- **Chats with other people.** There a Bot cannot use Prakta's command line or
  start tasks and coding agents; it asks you. Its shell is sandboxed:
  besides the system's directories, such as `/etc` and `/opt`, it sees only the
  Bot's own folder, memory and skills, and what was sent to that chat.
- **Pages an agent made.** They are shown in a sandbox and reach neither the
  session nor the API.
- **Read-only coding agents.** Codex, noeta from 1.2.7 where bubblewrap is
  installed, and Claude Code where bubblewrap and socat are, run commands in a
  sandbox without network and without writes outside a temporary folder. The web
  tools of noeta and Claude Code still reach the internet. Codex may ask to run a
  command outside the sandbox; the Bot that started it, or you, decides. Where
  Claude Code's sandbox does not start, only commands it knows to read are run,
  and those your own or the project's Claude settings allow.

## What is not

- **Bots working for you**, and coding agents that may write, run commands as
  your user, without a sandbox of Prakta's. What they read, such as a web page or
  a pull request, can mislead them. Anthropic checks each command of a Claude Code
  that may write; behind an API relay mostly nothing does, and Prakta then lets it
  run its commands unchecked.
- **What a Bot knows.** In a chat with others it still has its memory and your
  profile, reaches the internet, can message you and your other Bots, and may use
  plugin tools marked for everyone. Keep secrets out of memory and profile.
- **Plugins** run in the server process with your rights. Granting one to a Bot
  limits what the Bot may start, not what the plugin's code can do. Install only
  what you trust.
- **The network.** Prakta speaks plain HTTP and listens on `127.0.0.1` unless
  told otherwise. To reach it from elsewhere, put TLS in front of it.

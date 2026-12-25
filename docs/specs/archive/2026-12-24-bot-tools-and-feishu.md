---
status: done
created: 2026-12-24
owner: initxy
branch: feat/bot-tools-and-feishu
---

# Fewer tools for Bots, and one Feishu plugin that signs itself in

## Goal

A Bot is offered the tools it has a use for and no two for the same thing. The
owner connects Feishu by opening a link and confirming, once for the bot and
once for their own account, and never copies an id or a key. A plugin's page
says first what it is good for.

## Non-goals

- noeta's own tool list: it follows Claude Code on purpose (its ADR 003).
  Prakta takes from it what a Bot needs.
- The Telegram plugins: Feishu first; they can follow the same shape.
- New plugins.

## Context

- A Bot in a task is offered 17 tools and four more by name. Three of them, noeta's
  sub-agents, `AskUserQuestion` and `ask_owner`, are 43 % of the text. The
  second is rewritten into the third.
- Work can be handed out in three ways: a task, a Worker, a sub-agent. Only the
  last cannot be seen, stopped or talked to by the owner, and a task whose
  sub-agents were at work was shown as done.
- `ToolSearch` and a placeholder are there to load four tools, two of which no
  Bot needs.
- The first line of every Bot's prompt says it is "noeta, an open-source coding
  agent".
- A coding engine started for one run is offered schedules, wake-ups and
  messages to other sessions of the machine.
- Feishu is two plugins, one of which wants an App ID, an App Secret and an
  open_id. The guide has the Bot start a program with `nohup` and read its
  output from a file. The other polls the owner's chats, and is the only one
  that uses the owner's login.
- The platform's page that creates an app takes the permissions, events and
  callbacks along, and the same page adds permissions to an app that exists.
  `lark-cli` carries its own guides (`lark-cli skills read`), for documents,
  tables, calendar, tasks and mail as well as for messages.
- In a conversation with other people the shell may read the whole home folder but
  Prakta's secrets: `lark-cli`'s login too.

## Decisions

1. **A Bot's tools**: the shell and `TaskStop`, `Read`, `Edit`, `Write`, `Skill`,
   the web, `ask_owner`, and Prakta's own. Not: sub-agents, `AskUserQuestion`,
   `NotebookEdit`, `Monitor`. They are offered plainly; `ToolSearch` only while an
   MCP server is there to be searched. `post_to_chat` only where a channel runs.
2. **Workers are the one way to share out work in a task.** What went to a
   sub-agent and is about no project, the Bot does itself.
3. **A Bot's first line** says it is a Bot in Prakta.
4. **A Worker's engine** is not offered what outlives its run or reaches past it:
   schedules, wake-ups, worktrees, workflows, messages to other sessions. Its
   sub-agents stay: they are how the engine reads widely.
5. **The command table and the built-in skill stay.** Each command has a page or a
   Bot's need behind it, and none costs anything before it is used.
6. **With other people present the home folder does not exist**: the shell and
   `Read` see the working folder, the Bot's memory, its skills and the system. A
   command cannot change the memory; `Write` and `Edit` can.
7. **A plugin declares its accounts** (`accounts` in the manifest): who it is
   signed in as (`check`) and how to sign in (`sign_in`), which shows a link and
   returns what to save. The page has a button for each, and
   `prakta plugin login` is the same thing for a Bot. The plugin turns itself on
   once it works.
8. **One Feishu plugin** with two accounts, either of which is enough:
   - *the bot*, an app the platform's page creates with the permissions it needs.
     Signing in again adds to the same app what is missing;
   - *the owner*, signed in with `lark-cli`, which is the tool Bots use for
     everything else in Feishu. A login the machine already has is used as it is.
9. **`lark-cli` is not a plugin** and is named to the owner only in the advanced
   settings and where it is not installed: it is to Feishu what `gh` is to GitHub. One skill says whose
   account to use and what needs asking, and leaves the rest to its own guides.
10. **Every message of a group** is a switch, because an administrator has to
    approve that permission. Everything else needs nobody's approval.
11. **Calling a Bot with `/ai` from the owner's account** is a switch in the same
    plugin, off by default.
12. **Answers in Feishu are Markdown**, and pictures and files sent to the bot
    reach the Bot as files.
13. **A plugin's page**: what it is good for, accounts, examples, then who may use
    it, and settings last. What it cannot do stands apart from what it can.

## Plan

- [x] Bots' tools, first line, what they are told
- [x] Engines' tools
- [x] Home hidden from conversations with others
- [x] Accounts: manifest, server, command, page
- [x] Feishu: one plugin, sign-in, permissions, skill
- [x] Feishu: Markdown out, pictures and files in
- [x] Plugin page, and the texts of every plugin
- [x] Demo world, docs, review

## Acceptance criteria

- The tools offered in each kind of conversation are exactly those of decision 1;
  a conversation that used a sub-agent before goes on.
- On a machine with `lark-cli` and without any Feishu login the bot works after
  one confirmation and the owner's account after two, with nothing typed.
- A command in a conversation with others cannot read a file of the home folder,
  shown with a real sandbox; nor does noeta read one for it.
- Feishu's page shows no id, key or program's name before the owner opens the
  advanced settings, unless the program is not installed.
- `scripts/check.sh` is green.

## Risks

- The two confirmations happen in Feishu and can only be tried by the owner.
  What is before and after them is tested; the link is fetched for real.
- Work a Bot gave to several sub-agents at once takes longer when it is about no
  project.

## Progress log

- 2026-12-24: measured what each conversation is offered; read the platform's
  page for creating an app and `lark-cli`'s own guides.
- 2026-12-24: Bots' and engines' tools cut; the main chat has 12 tools and a task
  13, their definitions 15,000 to 16,000 characters instead of 24,000. Claude Code
  has 13 instead of 22.
- 2026-12-24: before this change a conversation with others could read the home
  folder, `lark-cli`'s login among it. Shown closed with a real sandbox.
- 2026-12-24: accounts built. A check of a plugin that is off shares the code that
  is loaded for it, since a page asks for all accounts at once.
- 2026-12-24: Feishu merged. The formats of posts and cards come from
  `lark-cli`'s own documentation; nothing was sent for real.
- 2026-12-24: page built. On a machine without any login both buttons showed the
  platform's real address in about two seconds; nothing was confirmed there.
- 2026-12-24: friction: ending a sign-in inside the query that follows it asked
  again without end, which a test showed by hanging. The demo world can only be
  recorded in the afternoon of its time zone; a shifted clock did it at night.
- 2026-12-24: reviewed by two readers, both "revise". The worst finding: noeta
  itself follows a link that a command left in the working folder or the memory,
  and showed the file behind it to a conversation with others. Every file is now
  checked once it is open, and commands no longer write the memory.
- 2026-12-24: also from the review: code that nobody has let run is not run by
  looking at its page; a sign-in can be given up, and open pages hear of its steps;
  what the owner confirmed is saved even if the page or the service goes; a message
  is stored before its files are fetched; a channel is known before it runs;
  `/ai` never works as the bot; the entry of the plugin that was merged goes away
  unless it was used.
- 2026-12-24: the fixes reviewed by a third reader, "revise" again. Checking a path
  before writing was not enough: a folder swapped for a link in between let a chat
  with others write skills for every Bot. noeta now enters the folder step by step
  without following links, and may write only the working folder, the memory and
  the conversation's own long outputs. The programs it starts itself, `git` among
  them, run in the sandbox too, and each conversation has its own `$TMPDIR`. All of
  the reader's attacks were run again and fail.
- 2026-12-24: from the same review: a message is stored before it waits for another
  one's files; giving up a sign-in ends the program behind npm's wrapper, works
  before there is an address, and comes with turning the plugin off; settings
  saved at the same moment are all kept.
- 2026-12-24: the third reader's second look: mergeable. Without a working sandbox a
  chat with others had lost its skills, since listing them went through it; that
  listing now runs directly. Where the Bot's working folder is a repository, such a
  chat starts about a second later, as `git` is started in the sandbox each time.
- 2026-12-24: left as they are: a group is offered `ToolSearch` when its Bot has an
  MCP server that only the owner's conversations may use (one idle tool); a merged
  plugin that was in use is not carried over by itself (its README says how).
- 2026-12-24: a conversation that had used a sub-agent before was continued by hand
  from the old version to this one, with the sub-agent ended and still running.
- 2026-12-24: merged on the owner's word. Not tried yet, since only the owner can:
  creating the real app, and sending in Feishu.

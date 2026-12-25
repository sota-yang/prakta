---
status: done
created: 2026-12-25
owner: initxy
branch: feat/screenshots-logo-mobile
---

# Pictures in messages, a logo, and the shell on an iPhone

## Goal

A screenshot is pasted into any box that talks to a Bot or a Worker, and is seen
in the conversation afterwards. Prakta has a mark of its own. On an iPhone or iPad
the shell can be put on the home screen and used like an app: nothing under the
notch or the home indicator, no zooming when a box is tapped, the box to type in
stays above the keyboard.

## Non-goals

- Files other than pictures, and pictures sent out into a chat with others.
- A native app, push notifications, working offline (they need HTTPS or a store).
- Android beyond what comes for free.

## Context

- The box had no paste handling and the API no way to take a file in. Pictures sent
  to a Bot in Feishu already arrive: a copy in `received/<conversation>/` and a line
  of the message that names it (`routing/received.py`), which the Bot opens.
- On a phone every page fits, but iOS zooms into any field below 16 px, lays the page
  under the keyboard, and does not know `field-sizing` before Safari 26.
- What shows on hover (folding a group of the left column) cannot be reached by touch.

## Decisions

1. **A pasted picture goes the way of one from a chat**: uploaded when pasted, kept in
   `received/`, named in the message by the same line. So tasks, answers, setup and
   Workers take pictures without a change to their routes.
2. **A conversation's pictures lie in its own folder**, which is what a Bot in a chat
   with others may see; those pasted before there is a conversation lie in `web`.
3. **The timeline carries `pictures`** (name, address) and leaves the line out of the
   text; pictures that came through a channel show the same way.
4. **PNG, JPEG, GIF and WebP, 20 MB each, judged by their bytes**, never by name; only
   these are ever served, so nothing received can run on the shell's origin.
5. **A Worker on another machine is refused**: the file would not be there.
6. **Paste, drop, or pick from the menu of the box.** On a phone, either way up, Return
   is a new line and the button sends. The answer field of a question takes a paste.
7. **The logo is a branch that leaves the trunk and comes back, which is a P**, with the
   dot of "your turn" in it. Its colours do not follow the theme.
8. **The left column stays a drawer on a phone**, with a scrim that closes it. No tab
   bar: it would stand where the box to type in is.
9. **The height of the page follows the visual viewport**, which iOS shrinks for the
   keyboard while `dvh` stays.
10. **A pasted picture is never dropped**, unlike the oldest files of a chat: nobody else
    has it. Its file name says which it is, as both lie in the conversation's folder.
11. **Workers may read all of `received/` unasked**, not only what was sent to them: a Bot
    hands a picture on by its path. The rule names the folder with its links followed too,
    as the engines compare the resolved path.

## Plan

- [x] Pictures: upload, serving, timeline, engines may read them
- [x] Pictures: the box and the conversation
- [x] Logo: mark, favicon, touch icon
- [x] iPhone: home screen, safe areas, keyboard, touch
- [x] Docs, review

## Acceptance criteria

- A picture pasted into a new task, a conversation, a setup box and an answer reaches
  the Bot as a file it can open, and shows as a thumbnail after a reload.
- An HTML or SVG file named `.png` is refused on upload and never served.
- At 390 px and on touch: no field below 16 px, no control below 36 px in the bars,
  the drawer closes by tapping beside it; checked in WebKit, not only in Chromium.
- `scripts/check.sh` is green.

## Risks

- The keyboard and the home screen of a real iPhone can only be tried by the owner.
- Safari may not offer to paste a picture into the one-line answer field; the owner has to
  try. The box of a conversation has a menu entry for it.
- `prakta backup` leaves `received/` out, as before; after a restore old pictures show as
  their names.

## Progress log

- 2026-12-25: baseline green.
- 2026-12-25: pictures, logo and iPhone done; gates green. Nine scenes at iPhone size and
  `e2e/phone.spec.ts` also run in WebKit. It found what Chromium did not: the hit area of
  the cross on a small picture lay over its middle.
- 2026-12-25: review in two halves, both "revise". Fixed: a conversation with pictures
  opened away from its end; the read rule had no effect where the home directory is a
  link; an upload was forgotten when its box was left; the answer field, the trace and
  `conversation show` knew no pictures; one long message could hold the server for
  seconds; phones on their side. Checked again with the real Claude Code CLI on a linked
  home.
- 2026-12-25: second review, both "revise" again. Files of a chat pushed pasted pictures
  out of the folder they share; with several pictures a late scroll event was taken for
  reading up; the rule for a phone on its side also changed the upright one. All fixed:
  80 of 80 openings with three slow pictures end at the end, in Chromium and WebKit. Full
  screen of the right column now fills an iPad, which it did not before this change either.
- 2026-12-25: third review, both halves "mergeable". Its one finding is fixed: what is
  unfolded with "展开全部" at the end stays where it is.
- Left as it is: a Worker's own question shows an answered picture by its name; a search
  for `received` finds every task that began with a picture.

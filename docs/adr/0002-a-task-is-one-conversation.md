# ADR-0002: A task is one conversation

- Status: accepted
- Date: 2026-12-23

## Context

Work used to be traced to the message that caused it, so a follow-up that
started a Worker became a second piece of work, and one matter was spread over
several places.

## Decision

A piece of work is a conversation of its own, whose id is the task's. Everything
rooted in it (follow-ups, Workers, questions, outputs) belongs to it. Each Bot
has one permanent main chat besides; work asked for there opens a task at once,
and a Worker cannot be started from it.

## Consequences

- One matter is followed in one place, whatever is said in it later.
- Whether a message is work or a question is the model's judgement; refusing
  Workers in the main chat catches the costly miss.
- The result is told where it was asked for, which needs a report back to
  another conversation (`prakta.tasks`).

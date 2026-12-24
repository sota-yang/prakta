# ADR-0001: Plugins declare, Prakta draws

- Status: accepted
- Date: 2026-12-23

## Context

Most future work is new plugins. Pages and blocks that know a plugin by name
make each one a change to the shell and the server.

## Decision

A plugin is a manifest (`schemas/plugin.schema.json`, `api` 2) with fields,
actions, events, views and what it brings, plus async functions it names. A view
returns a shape from a fixed set and the shell draws it. No plugin ships code to
the browser. A plugin of `api` 1 is refused, not adapted.

## Consequences

- A new kind of plugin needs no shell or server change. What the shapes cannot
  show needs a new shape, for every plugin.
- Everything about a plugin can be read without importing it.
- Plugin code runs in the server with the owner's reach, so grants limit what a
  Bot can start and not what the code can do.

# Simplicity

Simplicity is one of the main values of aiwe: a simple app is easy to read, to change and to trust.
This file says what simple means here, and what we give up for it.

## What simple means

- Few entities: fewer tables, models and classes, each with fewer fields.
- Little state: fewer statuses and flags, and one place for each fact.
- Plain logic: few rules and few special cases.

## Features

- A feature may not be worth the complexity it adds. A smaller feature, or no feature, may be better.
- The user decides which features and cases to give up.

## Failures

- We do not try to prevent every failure by adding complex code.
- For a rare failure, a clear error is often enough: the user decides whether to try again.
- We add no table, field or status just to show a rare error.
- Simplicity is never a reason to lose the user's files or messages, or to weaken access checks.

## Refactoring

- Code built step by step may be more complex than it needs to be today.
- Refactoring makes such code simpler without changing what the app does.
- Cleanup outside the current task waits for a separate task.

## Kept on purpose

Features, cases and protections we looked at and decided to keep. Do not propose to remove or shrink
one while its reason holds. One line each: what stays, and why.

- `agent_runs` and `agent_events`: the full record of every agent run. The app does not read it; a person
  or an agent reads it to study how well the agents work and ask each other. The runs for taskwe are left
  out: other agents can read the database, and that talk is private. The runs of a side chat are deleted with
  it: they would tell of a talk that is gone.
- A commit after every answer of an agent, not only when the user saves: it makes the history long, but
  a file an agent damaged comes back as it was after any earlier answer.

## Planned

Simplifications we agreed on and have not made yet. One line each: what will change. The task that
makes a change deletes its line.

---
name: simplicity
description: Review aiwe for needless complexity and propose simpler ways.
disable-model-invocation: true
---

Review the whole project. Read the docs and code together. Skip vendored files.
This is a prototype. Even the whole database design is open to change.

Look for anything that makes the app more complex than its behaviour needs. Complexity has many
forms. These are examples, not the full list:

- A table, field, status or flag that the behaviour does not need.
- Two records that are always made together, one for one, and could be one.
- One fact kept in two places, or worked out in several places in different ways.
- A feature or an edge case that costs too much code for what it gives the user. It may shrink or go.
- A rule with many exceptions.
- More threads, locks, callbacks or layers than the job needs.
- One job done in two ways.
- A general solution where there is only one case.
- Our own code where the standard library or a dependency we have does the job.
- Code or data that nothing uses: built for later, or left from before.
- Protection from a failure that almost never happens, where a clear error would do.

Report any other form too, and say that the list lacks it: we add it.

`docs/simplicity.md` says what we never give up for simplicity, and holds the earlier decisions.
Skip changes under "Planned". Revisit "Kept on purpose" only when you can show why the recorded
reason no longer holds. Skip renames, line-level cleanup, and changes with little gain.

Check each claim against the code. Before calling something unused, search for its readers or callers.

Report in chat, greatest gain first. Use plain full sentences. For each proposal, name the files or
folders it touches, with `file:line` where one place shows the point. Say what would change, what
becomes simpler, and what the user would lose, if anything. If nothing is worth changing, say so.

Ask the user which proposals to plan, keep, or leave open. After they answer, edit only
`docs/simplicity.md`. For "keep", add one line under "Kept on purpose" saying what stays and why.
Ask if the reason is missing. For "plan", add one line under "Planned" saying what will change.
Record nothing for an open proposal. Do not start the work.

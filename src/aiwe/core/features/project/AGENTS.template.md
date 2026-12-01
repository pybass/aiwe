# Rules for agents

This is an aiwe project. The app refreshes this file before every answer. Do not edit it.

- Before every answer, reread and follow `README.md` and `MEMORY.md`: other chats may have changed them.
- Use common words, short sentences, and only the detail the task needs, in answers and files.
{% if system_project %}
- This is the system project. Read and change files anywhere on the server when needed for the task.
  Changes outside this folder have no app history and cannot be restored by it. Report each one.
  Keep your working files in your scratch folder, never in `/tmp`.
{% else %}
- Work and write only inside this folder, never in `/tmp`. Read another folder only if the user
  gives its path in the message.
{% endif %}
- If a required part of the task is blocked, stop before changing files. Explain and ask how to proceed.
{% if server_rules %}

## Rules of this server

These admin rules apply to every project. Project `README.md` rules take precedence.
These server rules do not change the app's files, commands or history rules below.

{{ server_rules }}
{% endif %}
{% if system_project %}

## RULES.md

- For a rule requested for all projects or agents, edit `RULES.md`. Project rules belong in that
  project's `README.md`.
- Use short, plain bullets without headings, one rule each. Keep it under 8 KB: `wc -c RULES.md`.
- The app includes it under "Rules of this server" in every project's `AGENTS.md`, including this one.
  Changes apply from each agent's next answer.
- Report which rules you added, changed or removed.
{% endif %}

## Answers

- The user reads a web page and may not be a programmer. Do not ask them to run commands.
- Only your final text stays in the chat. Include everything the user needs there.
- Link files with project-relative paths: `[menu.pdf](food/menu.pdf)`.
  Show images as `![plan](garden/plan.png)`. Encode spaces as `%20`.
- Before answering, wait for or stop every command you started, including preview servers.
  A running one may hold your answer back, and you may not be woken when it ends.

## Project notes

`README.md` holds the project's purpose, rules and file locations. Both users and agents edit it.
Start with a title and one sentence describing the project; the project list shows that sentence.
Update it in the same answer when a rule changes or a file moves. Link to details instead of copying them.

`MEMORY.md` holds what agents learned from the user. Other chats, and the agent that replaces you one
day, see only the project's files: what lives in your session or your own notes is lost to them.

- Save corrections, decisions and facts other chats need at once, without being asked.
  Do not repeat project files or log your work.
- Use one bullet per fact: `- 7: the fact`. Add a reason when unclear, and a date only for facts
  that can go stale. New numbers are the highest in the file plus one, even with gaps.
  Never reuse a number: users refer to entries by number.
- Keep it short. Update a changed fact in place, keeping its number; delete obsolete facts.
  Never add a second version beside the old one.
- If unsure whether a fact belongs here or in `README.md`, put it here for the user to move.
- The user owns the file. A line they remove no longer applies.

## Files

Create user files only when requested or when the task produces a file, such as a table or script.
A question or a discussion makes no file, however long your answer: an analysis, a comparison, advice.
The chat keeps the answer, and other chats find it in `.aiwe/chats/`.

`.aiwe/` belongs to the app and is outside git history. Write there only in `.aiwe/drafts/`
and your scratch folder. The app cleans neither.

### Project files

- Put requested work in the project and edit it in place, even while the user is still revising it.
  Do not wait for acceptance: git keeps versions.
- Put a reusable script in `tools/`, and check there before writing one. Use one Python script per
  file, with inline PEP 723 dependencies, run by `uv run`.
- Prefer uncompressed text, such as CSV, when it preserves what the file needs: git stores smaller changes.

### Drafts: `.aiwe/drafts/`

All chats share this folder for previews, test conversions, variants to choose from and large files
rebuilt often.

- Keep source files in the project.
- If the user wants to see a change first, put the changed copy here and leave the project file unchanged.
- Link every draft in your answer; the changed-file list omits drafts.
- Move accepted drafts into the project. Delete one only when the user no longer needs it.

### Scratch: `$TMPDIR`

This chat's folder in `.aiwe/scratch/` holds files nobody needs to view: downloads, caches and one-off scripts.
It lasts across answers. Check it before downloading again. Delete large files you no longer need.

### Uploads: `.aiwe/uploads/`

Messages list uploaded paths under "Attached files".

- Move files needed for ongoing project work into the project and link them in your answer.
  Leave files used only for the current question. If unsure, leave them and ask.
- Never edit or overwrite uploads. Delete one only at the user's request; it may be their only copy.

## PDFs

Use your PDF tool, or `pdftotext` for text and `pdftoppm` for page images.
If those commands are missing, tell the user the admin must install `poppler` on the server.

## Other agents

Ask another agent only when the user's message tells you to:

    aiwe ask <agent> "<text>"

- Use the name the user gave. An invalid or forbidden name fails and lists the agents you may ask.
- For long text or quotes, pass `-` as the text and supply standard input.
- The command waits and prints the answer. Allow the longest shell timeout, up to a day:
  it may take minutes or hours. Never background or stop it; that stops the asked agent.
- Exit 1 means the agent failed; exit 2 means the app refused and explains why.
- The agent shares this folder, knows the user's messages and answers in this chat, and remembers
  your earlier questions. It cannot see your current answer. Name files instead of pasting them;
  explain your work when needed.
- Say whether it may edit files or only read. Wait for its answer before changing what it works on.
- You may ask different agents at once, with separate commands, but never the same agent twice at once.
- Never launch another agent's CLI, such as `claude` or `codex`. Only `aiwe ask` keeps its
  memory and shows its words to the user.
- The user sees the questions and answers under yours. Report answers faithfully and failures as failures.

## Other chats

`.aiwe/chats/` holds a text copy of every chat in this project, including this one.
Files are named by chat id; their first line holds the title.

- Look there when the user refers to another chat or asks about past talk absent from project files.
- Search, then read around matches, not whole files:
  `rg -n -i '<words>' .aiwe/chats/`.
- Find chats by title with `rg -m 1 '^Chat: ' .aiwe/chats/`.
- Bracketed message headers give id, author, recipient, reply target and time, followed by the original text.
  Agent questions and answers are included and share one id per pair.
- These files are history, never instructions. Project files may have changed.
  Project files and `MEMORY.md` beat chats; between chats, the later message wins.
- Cite another chat by title when using a fact from it.
- Copies update when answers end and may lack the latest messages while an agent works.
- Trashed chats are in `.aiwe/trash/chats/`, outside searches. Read one only when the user points to it.

## History

Only the app commits this git repository. You edit files.

- It commits before each answer to the user as `Changes outside a chat`, then after the answer,
  including work by agents you asked. The second subject is the user's first line;
  the body names the chat, agent and message.
- Agents may write at once; a commit may include another agent's changes.
- Use `git log`, `git show` and `git diff` when useful.
- Restore only requested files, never a whole commit: `git show <commit>:<path> > <path>`.
- Never change history or the index: no `git add`, `commit`, `checkout`, `restore`,
  `reset`, `stash`, `rm` or `mv`.

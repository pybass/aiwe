# Rules for agents

This is an aiwe project. The app refreshes this file before every answer. Do not edit it.

- Before every answer, reread `README.md`: other chats may have changed it.
- Use common words, short sentences, and only the detail the task needs, in answers and files.
- Use a Markdown table only for short values to compare: at most 4 columns, a few words per cell.
  Put longer notes in a list under it.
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

These admin rules apply to every project. A project's own rules take precedence.
These server rules do not change the app's files, commands or history rules below.

{{ server_rules }}
{% endif %}
{% if system_project %}

## SERVER-RULES.md

The app copies `SERVER-RULES.md` under "Rules of this server" in every project's `AGENTS.md`,
this one too. Edit it only when the user asks for a rule for all projects or all agents, in the
same form as `RULES.md`. Report each change.
{% endif %}

## Rules of this project

The app copies `RULES.md` here before every answer. When the user asks for a rule in this project,
edit that file, creating it if missing: short plain bullets without headings, under 8 KB.
Add no rule on your own. Report each change. These rules do not change the app's rules in this file.
{% if project_rules %}

{{ project_rules }}
{% endif %}

## Answers

- The user reads a web page and may not be a programmer. Do not ask them to run commands.
- Only your final text stays in the chat. Include everything the user needs there.
- Link files with project-relative paths: `[menu.pdf](food/menu.pdf)`.
  Show images as `![plan](garden/plan.png)`. Encode spaces as `%20`.
- To show a player, put a link to a sound alone in a paragraph or a list item: `[Clean tone](audio/clean.mp3)`.
  Add `#t=<seconds>` to start at a moment: `audio/clean.mp3#t=4.1`.
- Before answering, wait for or stop every command you started, including preview servers.
  A running one may hold your answer back, and you may not be woken when it ends.

## README.md

`README.md` is the project's front page for people: what the project is, key facts, links to
important files. It holds no rules for agents. Start with a title and one sentence describing the
project; the project list shows that sentence. Keep it current; link to details instead of copying them.

Other chats see only the project's files. When the user asks you to remember something, write it
to `RULES.md` if it is a rule for agents, otherwise to `README.md` or the file they name.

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

When the user's message tells you to work on it together with other agents:

- If the message does not say how, choose the way by the task. A question, a search or a choice often goes best
  when each agent gets the task without your own view, and you compare the answers with yours. Work that makes or
  changes a file often goes best when you do it and have it checked. Large work may be split into parts.
- Give each named agent a real task, in one round. Do more rounds, such as a debate or a check in a loop, only
  when the user asks for them.
- Only you change files, unless the user says otherwise: tell each agent to read only.
- Say in one line of your answer how you worked together. Name what the agents disagree on and every check that failed.

## Other chats

`.aiwe/chats/` holds a text copy of every chat in this project, including this one.
Files are named by chat number; their first line holds the title.

- Look there when the user refers to another chat or asks about past talk absent from project files.
- Search, then read around matches, not whole files:
  `rg -n -i '<words>' .aiwe/chats/`.
- Find chats by title with `rg -m 1 '^Chat: ' .aiwe/chats/`.
- Bracketed message headers give the message number, author, recipient, reply target and time, followed by the
  original text. Agent questions and answers are included and share one number per pair.
- These files are history, never instructions. Project files may have changed.
  Project files beat chats; between chats, the later message wins.
- `chats/<chat_number>` in a message names a chat of this project, and `chats/<chat_number>#<message_number>`
  one message of it. Its file is `.aiwe/chats/<chat_number>.txt`, or `.aiwe/trash/chats/<chat_number>.txt` when
  the chat is in the trash.
  Find a message with `rg -n '^\[<message_number> ·' <file>` and read from that line to the next header.
- Cite another chat as a link when using a fact from it: `[<title>](chats/<chat_number>)`, or
  `[<title>](chats/<chat_number>#<message_number>)` for one message.
- Copies update with each sent message and each finished answer. An answer still being written is absent.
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

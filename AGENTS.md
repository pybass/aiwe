# AI Agent Start Guide

## Critical: Answers
Be brief. Use simple English: common words, short sentences.
Give the result, not the reasoning behind it. Say only what the user needs to act
or to avoid a mistake — no preamble, no recap, no filler. Go into detail only when asked.

All code, comments, commit messages, and files must ALWAYS be in English — no exceptions.

## Mandatory Rules (external)
Read these files fully and follow them.
- `~/.agents/rules/general.md`
- `~/.agents/rules/code.md`
- `~/.agents/rules/python.md`

## Project Reading (context)
Read these before the first task; do not answer until you have.
- `README.md`
- `docs/design.md`
- `docs/simplicity.md`
- `docs/scenarios.md`
- `docs/architecture.md`
- `docs/project-folder.md`
- `docs/agents-work.md`
- `docs/chats.md`

## Docs: What Goes Where
Each doc has one job, and a fact lives in one doc only.
- `docs/architecture.md`: how the code is written, and nothing about what the app does. A line belongs there
  only if it would still hold for another app built the same way.
- `docs/agents-work.md`, `docs/chats.md` and `docs/project-folder.md`: how a part of the app behaves, in
  detail. Follow these rules when you write or change code. When a change alters the behaviour, update the
  doc with it.
- `docs/design.md` and `docs/scenarios.md`: the target, and the cases it must serve. Their rules are below.
- `docs/simplicity.md`: what simple means in aiwe, and what we give up for it. Weigh every design against it.

## Critical: docs/design.md
`docs/design.md` is the key document of the project: what aiwe should be, as principles, terms, how it works, and open questions.
It states the target, not the code. Treat every line in it with great care.
- Write only what the user agreed to. Change the file only when the user asks.
- Stay strictly on the point: one idea per bullet, one to three lines. No filler, no repeats.
- Use very simple English: common words, short sentences.
- No implementation details. Fields, flags, and code layout live beside the code.
- The file must stay small. Before adding a line, look for a line to cut or merge.

## docs/scenarios.md
`docs/scenarios.md` lists what people do in aiwe, as short cases: one section per area, such as chats or files.
- Be brief: a case is a name, an example, and a sentence or two. No filler, no repeats.
- Use very simple English: common words, short sentences. A reader who is not a native speaker must
  understand every line.

## Running the App
The dev app is `just dev`: port 3000, data in `./data`. It restarts on a change of any file in `src`.
- The user runs it in their own terminal, to read its log there. While it runs, use it for your checks and
  never stop it, but for a schema change, as said below.
- If it does not answer, start it yourself, only for your checks: `just dev` in the background. When the checks
  are done, stop it with `pkill -f "watchfiles aiwe serve"`, and tell the user in chat to start it again by hand.
- Stop it before you change the schema, with the same command. A running app applies a migration at its next
  restart, half-written too, and never applies it again. Check first that no agent works there: the stop kills
  it. When the change is whole, start it as said above and check the version, read-only:
  `sqlite3 -readonly data/aiwe.db "PRAGMA user_version"`.
- Check a change there with `uv run scripts/devapp.py <command>`; `--help` lists the commands. Write no
  `curl` calls or scripts of your own for it. Never start a second app.
- Create each project made for a check in the dev app, with the slug `agent-<task>`. Leave it in place:
  the user deletes it.
- `wait` is the only way to wait for an agent. Never poll a page for an expected text: an agent that
  answers otherwise would leave you waiting.
- Use `js` only for what a page script does. Check the server side with `get` and `post`.
- An agent run costs real money. Write down the checks first, run each once, and pick the cheapest
  model and effort.
- Do not change a file in `src` while an agent works there: the restart kills it.

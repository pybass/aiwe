# AI Agent Start Guide

## Critical: Language and style
In chat, use the language the user writes in.
Do this even when the rules, code, and tool output are in English.

Write everything else in English only, even when the chat is in another language.
This includes code, comments, docs, commit messages, pull requests, issues,
and all other text for files or outside services.
Keep this text in English when you show it in chat.

Everything you write must be simple, short, and direct.
- Simple: Use common words and short sentences. Keep exact technical terms.
- Short: Write the shortest text that still gives the reader the facts and reasons they need.
- Direct: In chat, give the answer first. Do not answer follow-up questions the user has not asked.
  Unless asked, skip greetings, praise, and how you got the result.
  Do not repeat facts unless the reader needs them again.

## Mandatory Rules (external)
Read these files fully and follow them.
- `~/.agents/rules/general.md`
- `~/.agents/rules/code.md`
- `~/.agents/rules/python.md`

## Project Reading (context)
Read these before the first task; do not answer until you have.
- `README.md`
- `docs/purpose.md`
- `docs/simplicity.md`
- `docs/scenarios.md`
- `docs/architecture.md`
- `docs/project-folder.md`
- `docs/agents-work.md`
- `docs/chats.md`
- `docs/users.md`

## Docs: What Goes Where
Each doc has one job, and a fact lives in one doc only.
- `docs/architecture.md`: how the code is written, and nothing about what the app does. A line belongs there
  only if it would still hold for another app built the same way.
- `docs/agents-work.md`, `docs/chats.md`, `docs/project-folder.md` and `docs/users.md`: how a part of the
  app behaves, in detail. Follow these rules when you write or change code. When a change alters the
  behaviour, update the doc with it.
- `docs/scenarios.md`: the cases the app must serve. Its rules are below.
- `docs/purpose.md`: what aiwe is for, and the values every feature serves. Check every new feature against it.
- `docs/simplicity.md`: what simple means in aiwe, and what we give up for it. Weigh every design against it.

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
- Create each project made for a check in the dev app, with the dirname `agent-<task>`. Leave it in place:
  the user deletes it.
- `wait` is the only way to wait for an agent. Never poll a page for an expected text: an agent that
  answers otherwise would leave you waiting.
- Use `js` only for what a page script does. Check the server side with `get` and `post`.
- An agent run costs real money. Write down the checks first, run each once, and pick the cheapest
  model and effort.
- Do not change a file in `src` while an agent works there: the restart kills it.

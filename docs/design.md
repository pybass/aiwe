# Design

What aiwe should be: principles, terms, how it works, open questions. This is the target, not a
description of the code: not everything here is built, and nothing is final.

## What it is

A web app for a family, run on one home server. Each family member has a login.
The work lives in projects, and AI agents do the work in them.

## Why

Why not just use Claude or ChatGPT with your own subscription:

- **The data stays yours.** Files and chats live on your server. They stay when a subscription ends.
- **Agents think together.** A project is not tied to one agent. Agents can check each other and argue,
  such as Claude with Codex, and reach a better result.
- **Projects, not endless chats.** Instead of many scattered chats, the user keeps projects, where
  agents build useful content, first of all as files.

## Principles

Every decision must keep these.

- An agent must work here as well as when used directly, such as in its own CLI. The app may slow it
  a little, never make it worse.

## Terms

- **Project**: one topic, with files and chats. The files live in one folder.
- **File**: a plain file in the project folder.
- **Chat**: a named line of work in a project.
- **Agent**: a source of artificial intelligence. Two kinds: a CLI, by subscription or by key, and an API.
- **User**: a family member with a login.
- **Admin**: a user with the admin flag, who does the admin work.

## How it works

### Projects and files

- Agents change the files of a project.
- The app keeps the history of a project's files. Agents may read it; only the app saves to it.
- An agent that sees the folder starts every run from three files there: the app's rules, the
  project's own rules, and what agents learned from the user. More in [project-folder.md](project-folder.md).
- A project folder is useful without the app. Copied to another computer, it still holds the files,
  their history and the chats, and an agent started there can read them all.
- A user who creates a project gets full access to it. The admin says which users may create projects.
- A user with full access opens the project to other users: to read it, or with full access too.

### Agents

- The admin adds every agent. For now every user may use every agent, in any project.
- The app keeps the key of an API agent. A subscription login stays with the CLI;
  the app never sees it.
- An API agent does not see the project folder. It works only when a CLI agent asks it, and
  knows only the question it got.
- A CLI keeps its own memory of a chat in its home, not in the project folder. When that memory is
  lost, the agent reads the chat again.

### Chats

- The user picks one CLI agent for each message. That agent answers it.
- Each agent has a model and effort set for the app, for a project, or for one chat. The nearest one
  holds, for a picked agent and an asked one alike.
- The picked agent may ask other agents when the user's words tell it to. An agent never works
  unless picked or asked.
- An asked agent answers the agent that asked. It asks no one, and never writes to the user.
- The talk between agents stays in the chat, folded under the answer it was made for: their
  questions and answers, not the steps of their work.
- The user reads the talk, and writes only outside it.
- A CLI agent knows every message of the user and every answer to one, even where it was
  not picked.
- A message to an agent that still writes in the chat joins the answer it writes. The agent takes
  it at its next step.
- An agent works as long as the task needs, picked or asked: minutes or hours.

### Users

- While the app has no users, it asks to create the first one, an admin.
- The admin creates the other users and sets their passwords. A user changes their own password.

## Not now

Left for later on purpose.

- Phones. The app is made for a desktop browser only.

## Open questions

- Is an agent told of a talk it took no part in? Today it can only read it in the copy of the chat.
- When does the app stop an agent by itself, such as one that works too long?
- What happens to a project whose folder was deleted by hand?
- How does the admin limit a user: which agents may they use?

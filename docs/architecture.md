# Architecture

How the code of aiwe is written: the rules that guide a change. Nothing here says what the app
does. How its parts behave is in [agents-work.md](agents-work.md), [chats.md](chats.md),
[project-folder.md](project-folder.md) and [users.md](users.md).

## Layers

- `core/` is the whole app without an interface. It knows nothing of HTTP.
- `web/` is a thin client: it parses a request, calls core, and renders the answer. No rule of the app
  lives there.
- Imports go one way: `web` imports `core`, never the reverse.
- Core raises its own errors. Each client translates them; the web app turns them into HTTP codes.
- The web app translates errors in one place: the handlers registered on the app. A route catches no
  error by default. It catches one only when it clearly must answer that error in its own way.
- The pages of one part of the web app share a folder in `web/templates/`, such as `admin/`.

## Core and services

- `Core` is a container, not a layer with behaviour: it owns the data and the services.
- A feature is one service. Every service is listed by hand in `Services`: it is added there and
  nowhere else.
- A service keeps the `Core` it was built from as `self.core` and reaches everything through it: the
  data, and any other service as `self.core.services.<name>`.
- There is no other wiring: nothing is passed through constructors, and there is no injection container.
- Core is also the lifecycle. Building it starts no work. `start` calls `on_start` of every service in
  the listed order; `stop` calls `on_stop` in reverse, then closes the database.
- While `Services` is built, no service touches another. Work that needs another service or the
  project folders goes in `on_start`.
- Only the server calls `start`. Any other client builds a Core and uses it as it is.
- `start` locks the data dir until the process exits. A second server on the same data is refused.
- Services may call each other in both directions. A parent feature and its children need each other,
  so this is expected, not a fault.
- A service never asks who acts. It trusts its caller; a user comes in as data.
- A service method takes [keys](#keys) and plain values, never a record such as `Chat`. It reads what
  it needs itself, so it never works on a stale copy. It returns records.
- An agent run is one start of an agent's CLI. Nothing else is called a run.
- `service.py` of a feature holds one class, the service: the code that needs `self.core`. A small type
  the service returns may stand above it.
- Code of a feature that does not need `self.core` lives in a module beside the service, named for
  its subject. Such a module never sees `Core` or the database: it gets plain values as arguments,
  so it works without the app. Another feature may import it directly.
- A feature has no file of models. A type that is not stored lives in the module that makes it;
  what the database stores is in `core/db/models.py`, as said under Storage.
- A module starts with what it gives: its service, or its public classes and functions. The private
  helpers come below, and their names start with an underscore.

## Keys

- No table has an id that the database makes. A row is named by a key a person can read, so a row
  tells what it is without a join.
- A thing that stands by itself is named by one text: a project by its dirname, a user by its username,
  an agent by its name.
- A thing inside another is numbered there, from 1. Its key is the key of the parent and that number:
  a chat is `project_dirname` and `chat_number`, a message is the key of its chat and `message_number`.
- The numbers of a project depend on no other project. So the data of a project can move to another
  server with every key as it is, and what names a chat or a message outside the database stays right:
  a link, a file name, a commit.
- A number is given in the transaction that stores the row: the largest of the parent plus one. No
  number is given twice: where rows are deleted, the parent keeps the last number it gave. The one exception is a
  number that nothing outside its own record names, such as that of an agent run.
- 0 is kept for a thing every parent has. The code gives it by name; the rule above never gives it.
- A table that holds data of a project starts with `project_dirname`. So the rows of a project are found
  the same way in every table.
- A column, parameter or variable that holds a key is named for what it points to: `project_dirname`,
  `username`, `agent_name`. Only the own table of a thing has the short form: `projects.dirname`,
  `agents.name`. A number is written in full there too: `chat_number`, never a bare `number`.
- A text for people, any and not unique, is a `title`: of a project, of a chat.
- One word names one thing. Where two things share a word, each name says whose it is:
  `user_sessions` and `session_token` for a signed-in browser, `agent_session_id` for the session
  of an agent.
- In code a key of several parts is one object, such as `ChatKey` or `MessageKey`. These classes stand in
  `core/db/models.py`. A parameter that holds one is `chat_key`, `message_key` or `proposal_key`. The
  parts are not passed one by one: two numbers side by side are swapped with no error.
- Every query names the whole key. A join of two messages that leaves out the chat takes rows of
  another chat and raises no error.
- A key that is a text may change; a number never does. Every reference to such a key has
  `ON UPDATE CASCADE`, so one `UPDATE` of the key changes every row that holds it.
- The cascade works only with the foreign keys on. A migration runs with them off, so a migration
  changes no key, unless it makes every table that holds the key again.
- Code that changes a key first checks that no agent writes an answer that holds it: the thread of an
  answer holds the keys of its project, its chat and its agent. What a service keeps in memory by that
  key follows the change or is dropped.

## Api

`Api` is the checked door into core for anything that acts for a user.

- A client gets `Api` and never `Core`, so a route cannot skip a check.
- `Api` checks who may act, then calls a service. Access rules live there and nowhere else.
- `Api` holds only the check and the call. A rule that does not depend on who acts lives in a service.
- A method names a thing by its key alone: a project by its dirname, a chat by its `ChatKey`. The key of
  a chat holds its project, so no second value can disagree with it. The same goes for a URL a page
  posts to or fetches: each part of the key stands there once.
- A key names its project, so `Api` checks access by the key and reads nothing for the check. That the
  thing exists is the service's to tell: a service method raises `NotFoundError` for a key that names
  nothing.
- A method that checks access takes the `User` that the client resolved from the user session, not its
  token. The parameter is always named `current_user`.
- A method for an agent that acts on the app takes the token of the agent's answer in place of a user,
  as `answer_token`. The token is the check.
- A method for another app takes the token the two apps share, and the username it acts for. The token is the
  check.
- Work with no user behind it, such as startup, calls the services directly.
- The `Api` module is a reference file: each method states who may call it, its effects, and its errors.

## Web

- Moving between pages is plain navigation: a link, or a form answered with a 303. htmx is only for what
  changes while the user stays on a page.
- The address of a page is the key of what it shows, part by part:
  `/projects/<project_dirname>/chats/<chat_number>`. So a person reads where they are.
- A form that must keep what the user wrote when the app refuses it posts by htmx. When it leads to
  another page, the answer names that page in `HX-Redirect`.
- A part of a page that follows an agent fetches itself again every second. It stops when the server gives
  it without the trigger of that fetch.
- The answer to an error is never swapped into a page. A script may show its text in a line made for it.
- A fetch by htmx without a sign-in gets a 401, not the redirect: htmx would swap the sign-in page in.
- A write is taken only from a page of the app: its `Origin` must be the address the request came by. A
  route for a client that is not a browser is excepted by its path.

## Agents

- Each kind of agent has an adapter, a module in `core/features/agent/adapters/`. It alone knows its
  CLI or API: the flags, the environment, the output. It knows nothing of chats and never reads the
  database.
- `adapters/` holds the adapters and nothing else. What they share lives beside the service.
- One module owns a running CLI process. An adapter gives it the command and the talk with its CLI.
- The rest of core reaches an adapter only through `AgentService`, which picks it by the agent's kind.
- How agents run, remember and end is in [agents-work.md](agents-work.md).

## Storage

- The app has one SQLite database, in the data dir, and none in a project folder. What the app keeps
  in a folder is in [project-folder.md](project-folder.md).
- `core/db/` opens the database and brings its schema up to date. The SQL lives in the services.
- Only a service reads or writes the database, and only as `self.core.db`. Nothing else gets `Db`
  or a connection.
- Each thread has a connection of its own, which `Db.conn` gives. A connection is never kept for, or
  handed to, another thread.
- `core/db/models.py` holds every class that is a row of a table, with its parts and enums, in the
  order of the schema. A field changes there together with the schema.
- Such a class holds only what any reader of the row needs: how to build it from a row, and what
  follows from its own fields. A rule of an operation stays in the feature.
- Every write goes through `Db.transaction()`.
- A transaction opened inside another on the same thread joins it. So a service that must store its rows
  together with those of another service calls that service inside its own transaction.
- Every schema change adds a migration and makes the same change in the full schema. A released
  migration never changes. A test checks that the two give the same tables.
- The first migration is the starting schema. The app never runs it.
- A migration runs with the foreign keys off, so it may make a table again. The runner checks the
  keys before it commits.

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
- A service method takes ids and plain values, never a record such as `Chat`. It reads what it needs
  itself, so it never works on a stale copy. It returns records.
- A parameter or variable that holds an id is named for what it points to: `chat_id`, `user_id`,
  never a bare `id`. The same goes for a slug: `project_slug`.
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

## Api

`Api` is the checked door into core for anything that acts for a user.

- A client gets `Api` and never `Core`, so a route cannot skip a check.
- `Api` checks who may act, then calls a service. Access rules live there and nowhere else.
- `Api` holds only the check and the call. A rule that does not depend on who acts lives in a service.
- A method names a thing by its own key alone: a project by its slug, a chat or a message by its id. It
  never takes the parent too, since the two could disagree. The same goes for a URL a page posts to or
  fetches.
- A method that checks access takes the `User` that the client resolved from the session, not a token.
  The parameter is always named `current_user`.
- A method for an agent that acts on the app takes the token of the agent's run in place of a user.
  The token is the check.
- Work with no user behind it, such as startup, calls the services directly.
- The `Api` module is a reference file: each method states who may call it, its effects, and its errors.

## Web

- Moving between pages is plain navigation: a link, or a form answered with a 303. htmx is only for what
  changes while the user stays on a page.
- The address of a page names the parent too, so that a person reads where they are. When the two
  disagree, the own key holds: the page redirects to its right address.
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
- A migration runs with the foreign keys off, so it may make a table again. The runner checks the
  keys before it commits.

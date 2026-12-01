"""The full current schema of the database, written as if the database were made from scratch.

A new database is made from SCHEMA at the latest version. Every schema change edits it and adds a migration that brings
the older databases to the same result. A migrated database may differ in the order of columns, never in their names,
types, or defaults.
"""

# Times are ISO 8601 text in UTC, so they compare as text: to the second, unless a column says otherwise.
SCHEMA = """
-- A user is a family member with a login.
CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    -- For sign-in and URLs: lowercase letters, digits and dashes.
    username TEXT NOT NULL UNIQUE,
    -- '<salt hex>$<scrypt digest hex>'.
    password_hash TEXT NOT NULL,
    -- 1 for the admin: the first user, and the only one with the flag.
    is_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1)),
    -- 0 for a user who works only in the projects opened to them. The admin sets it; the admin's own is always 1.
    can_create_projects INTEGER NOT NULL DEFAULT 1 CHECK (can_create_projects IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT;

-- A session is one signed-in browser. It lasts 30 days from created_at.
CREATE TABLE sessions (
    -- SHA-256 hex of the token in the browser's cookie, so the database file alone opens no session.
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
) STRICT;

-- A project is one topic of work. Its files live in the folder `projects/<slug>/` of the data dir.
CREATE TABLE projects (
    id INTEGER PRIMARY KEY,
    -- The folder name and the URL: 1 to 64 lowercase letters, digits and dashes. A user may change it.
    slug TEXT NOT NULL UNIQUE,
    -- What people see: any text.
    name TEXT NOT NULL,
    -- The agent the form of a new chat starts on. NULL = the default agent of the app.
    default_agent_id INTEGER REFERENCES agents(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
) STRICT;

-- The users who may open a project, each at a level. A user with no row here does not see the project. The user who
-- creates a project gets 'full', and a project always keeps a user with 'full': nobody changes their own row, and
-- a user who alone has 'full' in a project is not deleted.
CREATE TABLE project_access (
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    -- 'read': sees the chats, the files and the proposals. 'propose': also creates chats, names a chat that has no
    -- title, writes proposals, and changes and deletes their own. 'full': writes to the agents open to them, sends
    -- and declines proposals, stops agents, renames and trashes chats, sets models, and changes these rows; creates
    -- chats too, and writes no proposal.
    level TEXT NOT NULL CHECK (level IN ('read', 'propose', 'full')),
    PRIMARY KEY (project_id, user_id)
) STRICT, WITHOUT ROWID;

-- An agent is one login to an AI source, added by the admin. Only the users it is open to write to it: `agent_access`.
CREATE TABLE agents (
    id INTEGER PRIMARY KEY,
    -- What it runs on: 'claude-cli' or 'codex-cli'.
    kind TEXT NOT NULL,
    -- What people see, and what an agent asks another agent by: any text. No two names differ only in case: the app
    -- checks that, since SQLite folds the case of ASCII letters only.
    name TEXT NOT NULL UNIQUE,
    -- What the kind takes, one setting per line as 'key=value', such as 'home_dir' of a CLI; empty for none. The
    -- code that runs the kind names the keys.
    settings TEXT NOT NULL,
    -- 1 for the default agent of the app: the form of a new chat starts on it in a project that names no agent of
    -- its own. While the app has agents, exactly one has the flag: the first agent added, until the admin moves it.
    is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT;

-- The users an agent is open to: a row means the user may write to the agent. Only the admin changes these rows, the
-- admin's own too. A new agent has no row, and a new user gets none.
CREATE TABLE agent_access (
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (agent_id, user_id)
) STRICT, WITHOUT ROWID;

-- A chat is a named line of work in a project.
CREATE TABLE chats (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    -- What people see in the list of chats: any text on one line, not unique. Empty until an agent or the user
    -- names the chat.
    title TEXT NOT NULL,
    -- 1 while the chat is in the trash, where the user put it: nobody writes there, and its text file is in a folder
    -- the search of an agent skips. The user may take it back.
    in_trash INTEGER NOT NULL DEFAULT 0 CHECK (in_trash IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT;

-- A model setting is the model and the effort an agent writes with at one level: the app, a project, or a chat. An
-- agent has at most one at each level: the app puts a new one in place of the old. An agent that writes in a chat
-- takes the setting of the chat, else of its project, else of the app, else the choice of its CLI. A setting whose
-- model or effort the CLI no longer offers is passed over.
CREATE TABLE model_settings (
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    -- The project the setting is the default of. NULL = not the default of one project.
    project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
    -- The chat the setting holds in. NULL = not of one chat. With `project_id` NULL too, the setting is of the app:
    -- the default of every project.
    chat_id INTEGER REFERENCES chats(id) ON DELETE CASCADE,
    -- A model id from the list of the agent's CLI.
    model TEXT NOT NULL,
    -- One of that model's effort levels. NULL = the model has none.
    effort TEXT,
    CHECK (project_id IS NULL OR chat_id IS NULL)
) STRICT;

-- A message is one text in a chat. Its kind says who wrote it and which columns it uses; the columns of the other
-- kind are NULL. The ids give the order in the chat.
CREATE TABLE messages (
    id INTEGER PRIMARY KEY,
    chat_id INTEGER NOT NULL REFERENCES chats(id),
    -- 'user': the user wrote it to an agent. 'answer': an agent wrote back, to the user or to the agent that asked it.
    kind TEXT NOT NULL,
    -- NULL while an agent writes an answer. A failed answer keeps the part the agent finished: NULL when it
    -- finished none.
    text TEXT,
    -- A message of the user: when it was sent. An answer: when its agent was picked or asked.
    created_at TEXT NOT NULL,

    -- Kind 'user' only.

    -- The user who wrote the message: an agent that answers it asks only the agents open to that user. NULL = the
    -- user was deleted since.
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    -- The answer an agent was writing when the user sent this message to that agent. The agent got it in the same
    -- run, and that answer answers it too. NULL = the message started an answer of its own.
    added_to_id INTEGER REFERENCES messages(id),
    -- JSON list of the files the user sent with the message: their paths from the project folder, in
    -- `.aiwe/uploads/`, as they were then. An agent may have moved a file since.
    attachments TEXT NOT NULL DEFAULT '[]',

    -- Kind 'answer' only. An answer to the user has `reply_to_id`. An answer to an agent that asked has
    -- `parent_answer_id` and `question` in its place.

    -- The message of the user that the answer answers.
    reply_to_id INTEGER REFERENCES messages(id),
    -- The answer to the user whose agent asked the question, while it wrote that answer. The chat shows the question
    -- and this answer folded under that answer.
    parent_answer_id INTEGER REFERENCES messages(id),
    -- What the asking agent asked. NULL = an answer to the user.
    question TEXT,
    -- The agent that writes the answer.
    agent_id INTEGER REFERENCES agents(id),
    -- What the agent writes the answer with: a model id from the list of its CLI, and one of that model's effort
    -- levels, as `model_settings` gave them for the chat when the agent was picked or asked. NULL = the CLI chose.
    model TEXT,
    effort TEXT,
    -- Why the answer failed: the agent broke, it was stopped, or the app stopped. NULL = the agent still writes, or
    -- the answer is done.
    error TEXT,
    -- CLI agent only: the id of the CLI's own session the answer was written in. The agent's next answer in the
    -- chat resumes it.
    session_id TEXT,
    -- When the agent ended, with the answer done or failed. NULL while the agent writes: a message of the user has
    -- NULL too, so a query for the answers being written names the kind or the agent.
    finished_at TEXT,
    -- JSON list of the files that changed in the project folder while the agent wrote the answer: the files of the
    -- commit made when the answer ended, each as its path from the project folder and its kind, 'new', 'changed' or
    -- 'deleted'. Empty while the agent writes, for an answer to a question, and when nothing changed.
    changed_files TEXT NOT NULL DEFAULT '[]'
) STRICT;

-- A proposal is a message a user with the level 'propose' wrote for a user with 'full' to send. It waits in its chat
-- until that user sends it as their own message, or it is deleted. It is not a message: no agent ever gets it, and
-- the text file of the chat does not hold it. A sent proposal leaves no row: the message keeps no link to it.
CREATE TABLE proposals (
    -- AUTOINCREMENT: an id is never used again, so a page that is old cannot name another proposal by it.
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL REFERENCES chats(id),
    -- The user who wrote it.
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    -- As its author left it. The user who sends it may change the text of the message.
    text TEXT NOT NULL,
    -- JSON list of the files the user sent with it: their paths from the project folder, in `.aiwe/uploads/`, as
    -- `messages.attachments` holds them.
    attachments TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
) STRICT;

-- The two tables below record how an agent worked. The meaning of a chat never depends on them: `messages` alone
-- must be enough for a person or a new agent. They are kept to study later how well the agents work: a person or an
-- agent reads them by hand, and the app itself does not.

-- An agent run is one start of an agent's CLI, from its launch to its exit.
CREATE TABLE agent_runs (
    id INTEGER PRIMARY KEY,
    -- The answer the run wrote. An answer has two runs only when the CLI lost its session and the app started it
    -- again.
    message_id INTEGER NOT NULL REFERENCES messages(id),
    -- JSON list: the exact command, the system prompt the CLI got included.
    argv TEXT NOT NULL,
    -- The exact text the run started with. What the user added while it ran is in `messages`.
    prompt TEXT NOT NULL,
    -- NULL while the CLI runs, and for good when the app did not see it exit.
    stderr TEXT,
    -- NULL until the app saw the CLI exit. Negative: the number of the signal that killed the CLI.
    exit_code INTEGER,
    -- To the millisecond.
    started_at TEXT NOT NULL,
    -- To the millisecond. NULL until the app saw the CLI exit.
    finished_at TEXT
) STRICT;

-- An agent event is one line of a CLI's output stream, stored as it came. The lines of a run in `seq` order are its
-- whole stdout: the last line of a run that got to its end holds the tokens, the cost and the duration.
CREATE TABLE agent_events (
    agent_run_id INTEGER NOT NULL REFERENCES agent_runs(id),
    -- From 1 within the run.
    seq INTEGER NOT NULL,
    -- Without its line break. JSON as a rule, but stored unchecked.
    line TEXT NOT NULL,
    -- When the app read the line, to the millisecond: the gap between two lines shows how long a step took.
    received_at TEXT NOT NULL,
    PRIMARY KEY (agent_run_id, seq)
) STRICT;
"""

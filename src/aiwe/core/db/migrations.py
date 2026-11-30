"""The migrations of the database, by the schema version each one brings the database to.

This file is append-only. A migration that a real database has run never changes, neither its SQL nor its comment: a
changed script would describe a step no database took. A mistake is fixed by a new migration. A new migration gets the
next number and a comment that says what it changes and why. A migration that changes the schema comes with the same
change to the full schema, which new databases are made from; one that only changes rows does not.
"""

MIGRATIONS: dict[int, str] = {
    # v1: the starting schema, which every later migration changes. The app never runs it: no database is older than
    # v1, and a new one is made from the full schema at the latest version. The full schema says what each table and
    # column means.
    1: """
CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1)),
    can_create_projects INTEGER NOT NULL DEFAULT 1 CHECK (can_create_projects IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE projects (
    id INTEGER PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE project_access (
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    level TEXT NOT NULL CHECK (level IN ('read', 'full')),
    PRIMARY KEY (project_id, user_id)
) STRICT, WITHOUT ROWID;

CREATE TABLE agents (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    name TEXT NOT NULL UNIQUE,
    settings TEXT NOT NULL,
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE chats (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    title TEXT NOT NULL,
    in_trash INTEGER NOT NULL DEFAULT 0 CHECK (in_trash IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE messages (
    id INTEGER PRIMARY KEY,
    chat_id INTEGER NOT NULL REFERENCES chats(id),
    kind TEXT NOT NULL,
    text TEXT,
    created_at TEXT NOT NULL,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    added_to_id INTEGER REFERENCES messages(id),
    attachments TEXT NOT NULL DEFAULT '[]',
    reply_to_id INTEGER REFERENCES messages(id),
    parent_answer_id INTEGER REFERENCES messages(id),
    question TEXT,
    agent_id INTEGER REFERENCES agents(id),
    model TEXT,
    effort TEXT,
    error TEXT,
    session_id TEXT,
    finished_at TEXT,
    changed_files TEXT NOT NULL DEFAULT '[]'
) STRICT;

CREATE TABLE agent_runs (
    id INTEGER PRIMARY KEY,
    message_id INTEGER NOT NULL REFERENCES messages(id),
    argv TEXT NOT NULL,
    prompt TEXT NOT NULL,
    stderr TEXT,
    exit_code INTEGER,
    started_at TEXT NOT NULL,
    finished_at TEXT
) STRICT;

CREATE TABLE agent_events (
    agent_run_id INTEGER NOT NULL REFERENCES agent_runs(id),
    seq INTEGER NOT NULL,
    line TEXT NOT NULL,
    received_at TEXT NOT NULL,
    PRIMARY KEY (agent_run_id, seq)
) STRICT;
""",
    # v2: the model and the effort of an agent are set for the app, a project or a chat, in the new table
    # `model_settings`; before, an agent wrote with what it wrote with last in the chat. A project names the agent
    # its new chats start on.
    2: """
ALTER TABLE projects ADD COLUMN default_agent_id INTEGER REFERENCES agents(id) ON DELETE SET NULL;

CREATE TABLE model_settings (
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
    chat_id INTEGER REFERENCES chats(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    effort TEXT,
    CHECK (project_id IS NULL OR chat_id IS NULL)
) STRICT;
""",
    # v3: one agent is the default agent of the app, by the new column `agents.is_default`: a project that names no
    # agent of its own starts its new chats on it. Before, such a project started them on the first agent by name, so
    # that agent gets the flag.
    3: """
ALTER TABLE agents ADD COLUMN is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1));

UPDATE agents SET is_default = 1 WHERE id = (SELECT id FROM agents ORDER BY name COLLATE NOCASE, id LIMIT 1);
""",
    # v4: an agent is open only to the users the admin names, in the new table `agent_access`: the terms of a
    # subscription forbid giving its account to another person. Before, every user wrote to every agent. No row is
    # added: every agent starts closed to every user, and the admin opens each by hand.
    4: """
CREATE TABLE agent_access (
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (agent_id, user_id)
) STRICT, WITHOUT ROWID;
""",
    # v5: a user who may write to no agent asks through another user. A project gets a third level, `propose`, and
    # the new table `proposals` holds what such a user wrote until a user with `full` sends it as their own message.
    # `project_access` is made again for the new level, since SQLite cannot change a CHECK; its rows stay as they are.
    5: """
CREATE TABLE project_access_new (
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    level TEXT NOT NULL CHECK (level IN ('read', 'propose', 'full')),
    PRIMARY KEY (project_id, user_id)
) STRICT, WITHOUT ROWID;

INSERT INTO project_access_new (project_id, user_id, level) SELECT project_id, user_id, level FROM project_access;

DROP TABLE project_access;

ALTER TABLE project_access_new RENAME TO project_access;

CREATE TABLE proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL REFERENCES chats(id),
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    attachments TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
) STRICT;
""",
}

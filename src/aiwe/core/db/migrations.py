"""The migrations of the database, by the schema version each one brings the database to.

This file is append-only. A migration that a real database has run never changes, neither its SQL nor its comment: a
changed script would describe a step no database took. A mistake is fixed by a new migration. A new migration gets the
next number and a comment that says what it changes and why. A migration that changes the schema comes with the same
change to the full schema, which new databases are made from; one that only changes rows does not.
"""

MIGRATIONS: dict[int, str] = {
    # v1: the starting schema, which every later migration changes. The app never runs it: a new database is made from
    # the full schema at the latest version. The full schema says what each table and column means.
    1: """
CREATE TABLE users (
    username TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1)),
    can_create_projects INTEGER NOT NULL DEFAULT 1 CHECK (can_create_projects IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT, WITHOUT ROWID;

CREATE TABLE user_sessions (
    token_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL REFERENCES users(username) ON UPDATE CASCADE ON DELETE CASCADE,
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE projects (
    dirname TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    default_agent_name TEXT REFERENCES agents(name) ON UPDATE CASCADE ON DELETE SET NULL,
    created_at TEXT NOT NULL
) STRICT, WITHOUT ROWID;

CREATE TABLE project_access (
    project_dirname TEXT NOT NULL REFERENCES projects(dirname) ON UPDATE CASCADE ON DELETE CASCADE,
    username TEXT NOT NULL REFERENCES users(username) ON UPDATE CASCADE ON DELETE CASCADE,
    level TEXT NOT NULL CHECK (level IN ('read', 'propose', 'full')),
    PRIMARY KEY (project_dirname, username)
) STRICT, WITHOUT ROWID;

CREATE TABLE agents (
    name TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    options TEXT NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT, WITHOUT ROWID;

CREATE TABLE agent_access (
    agent_name TEXT NOT NULL REFERENCES agents(name) ON UPDATE CASCADE ON DELETE CASCADE,
    username TEXT NOT NULL REFERENCES users(username) ON UPDATE CASCADE ON DELETE CASCADE,
    PRIMARY KEY (agent_name, username)
) STRICT, WITHOUT ROWID;

CREATE TABLE chats (
    project_dirname TEXT NOT NULL REFERENCES projects(dirname) ON UPDATE CASCADE,
    chat_number INTEGER NOT NULL,
    title TEXT NOT NULL,
    in_trash INTEGER NOT NULL DEFAULT 0 CHECK (in_trash IN (0, 1)),
    last_proposal_number INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_dirname, chat_number)
) STRICT, WITHOUT ROWID;

CREATE TABLE model_settings (
    agent_name TEXT NOT NULL REFERENCES agents(name) ON UPDATE CASCADE ON DELETE CASCADE,
    project_dirname TEXT REFERENCES projects(dirname) ON UPDATE CASCADE ON DELETE CASCADE,
    chat_number INTEGER,
    model TEXT NOT NULL,
    effort TEXT,
    CHECK (chat_number IS NULL OR project_dirname IS NOT NULL),
    FOREIGN KEY (project_dirname, chat_number) REFERENCES chats(project_dirname, chat_number) ON UPDATE CASCADE ON DELETE CASCADE
) STRICT;

CREATE TABLE messages (
    project_dirname TEXT NOT NULL,
    chat_number INTEGER NOT NULL,
    message_number INTEGER NOT NULL,
    kind TEXT NOT NULL,
    text TEXT,
    created_at TEXT NOT NULL,
    username TEXT REFERENCES users(username) ON UPDATE CASCADE ON DELETE SET NULL,
    added_to_message_number INTEGER,
    attachments TEXT NOT NULL DEFAULT '[]',
    reply_to_message_number INTEGER,
    asked_by_message_number INTEGER,
    question TEXT,
    agent_name TEXT REFERENCES agents(name) ON UPDATE CASCADE,
    model TEXT,
    effort TEXT,
    error TEXT,
    agent_session_id TEXT,
    finished_at TEXT,
    changed_files TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (project_dirname, chat_number, message_number),
    FOREIGN KEY (project_dirname, chat_number) REFERENCES chats(project_dirname, chat_number) ON UPDATE CASCADE,
    FOREIGN KEY (project_dirname, chat_number, added_to_message_number)
        REFERENCES messages(project_dirname, chat_number, message_number) ON UPDATE CASCADE,
    FOREIGN KEY (project_dirname, chat_number, reply_to_message_number)
        REFERENCES messages(project_dirname, chat_number, message_number) ON UPDATE CASCADE,
    FOREIGN KEY (project_dirname, chat_number, asked_by_message_number)
        REFERENCES messages(project_dirname, chat_number, message_number) ON UPDATE CASCADE
) STRICT;

CREATE TABLE proposals (
    project_dirname TEXT NOT NULL,
    chat_number INTEGER NOT NULL,
    proposal_number INTEGER NOT NULL,
    username TEXT NOT NULL REFERENCES users(username) ON UPDATE CASCADE ON DELETE CASCADE,
    text TEXT NOT NULL,
    attachments TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_dirname, chat_number, proposal_number),
    FOREIGN KEY (project_dirname, chat_number) REFERENCES chats(project_dirname, chat_number) ON UPDATE CASCADE
) STRICT;

CREATE TABLE agent_runs (
    project_dirname TEXT NOT NULL,
    chat_number INTEGER NOT NULL,
    message_number INTEGER NOT NULL,
    run_number INTEGER NOT NULL,
    argv TEXT NOT NULL,
    prompt TEXT NOT NULL,
    stderr TEXT,
    exit_code INTEGER,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    PRIMARY KEY (project_dirname, chat_number, message_number, run_number),
    FOREIGN KEY (project_dirname, chat_number, message_number)
        REFERENCES messages(project_dirname, chat_number, message_number) ON UPDATE CASCADE
) STRICT;

CREATE TABLE agent_events (
    project_dirname TEXT NOT NULL,
    chat_number INTEGER NOT NULL,
    message_number INTEGER NOT NULL,
    run_number INTEGER NOT NULL,
    event_number INTEGER NOT NULL,
    line TEXT NOT NULL,
    received_at TEXT NOT NULL,
    PRIMARY KEY (project_dirname, chat_number, message_number, run_number, event_number),
    FOREIGN KEY (project_dirname, chat_number, message_number, run_number)
        REFERENCES agent_runs(project_dirname, chat_number, message_number, run_number) ON UPDATE CASCADE
) STRICT;
""",
    # v2: the roles of a project. The column `level` becomes `role`. 'read' becomes 'reader' and 'propose' 'proposer'.
    # 'full' is split into 'writer' and 'manager': every user with 'full' becomes a manager, so nobody loses a right.
    # SQLite changes no check in place, so the table is made again.
    2: """
CREATE TABLE project_access_new (
    project_dirname TEXT NOT NULL REFERENCES projects(dirname) ON UPDATE CASCADE ON DELETE CASCADE,
    username TEXT NOT NULL REFERENCES users(username) ON UPDATE CASCADE ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('reader', 'proposer', 'writer', 'manager')),
    PRIMARY KEY (project_dirname, username)
) STRICT, WITHOUT ROWID;

INSERT INTO project_access_new (project_dirname, username, role)
SELECT project_dirname, username, CASE level WHEN 'read' THEN 'reader' WHEN 'propose' THEN 'proposer' ELSE 'manager' END
FROM project_access;

DROP TABLE project_access;
ALTER TABLE project_access_new RENAME TO project_access;
""",
    # v3: a chat may be pinned, so a list of chats keeps it over the others. Every chat starts unpinned.
    3: """
ALTER TABLE chats ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1));
""",
    # v4: the agent that answers each user in taskwe. No user has one until the admin sets it.
    4: """
CREATE TABLE taskwe_agents (
    username TEXT PRIMARY KEY,
    agent_name TEXT NOT NULL,
    model TEXT NOT NULL,
    effort TEXT,
    FOREIGN KEY (agent_name, username) REFERENCES agent_access(agent_name, username) ON UPDATE CASCADE ON DELETE CASCADE
) STRICT, WITHOUT ROWID;
""",
    # v5: a chat may be finished, so a list of chats sets it apart from the open ones. Every chat starts open.
    5: """
ALTER TABLE chats ADD COLUMN finished INTEGER NOT NULL DEFAULT 0 CHECK (finished IN (0, 1));
""",
    # v6: side chats, the talks that a command such as `/summary` opens apart from a chat. A run of an agent may write in
    # one, so a run is numbered in its chat, no more in its answer, and names either an answer or a side message. SQLite
    # changes no key in place, so both tables of the record are made again. Every old run stays, numbered by its start,
    # and its events get the new number of that run.
    6: """
CREATE TABLE side_chats (
    project_dirname TEXT NOT NULL,
    chat_number INTEGER NOT NULL,
    side_chat_number INTEGER NOT NULL,
    command TEXT NOT NULL,
    agent_name TEXT NOT NULL REFERENCES agents(name) ON UPDATE CASCADE,
    agent_session_id TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_dirname, chat_number, side_chat_number),
    FOREIGN KEY (project_dirname, chat_number) REFERENCES chats(project_dirname, chat_number) ON UPDATE CASCADE
) STRICT;

CREATE TABLE side_messages (
    project_dirname TEXT NOT NULL,
    chat_number INTEGER NOT NULL,
    side_chat_number INTEGER NOT NULL,
    side_message_number INTEGER NOT NULL,
    username TEXT REFERENCES users(username) ON UPDATE CASCADE ON DELETE SET NULL,
    text TEXT NOT NULL,
    model TEXT,
    effort TEXT,
    answer TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    PRIMARY KEY (project_dirname, chat_number, side_chat_number, side_message_number),
    FOREIGN KEY (project_dirname, chat_number, side_chat_number)
        REFERENCES side_chats(project_dirname, chat_number, side_chat_number) ON UPDATE CASCADE
) STRICT;

CREATE TABLE agent_runs_new (
    project_dirname TEXT NOT NULL,
    chat_number INTEGER NOT NULL,
    run_number INTEGER NOT NULL,
    message_number INTEGER,
    side_chat_number INTEGER,
    side_message_number INTEGER,
    argv TEXT NOT NULL,
    prompt TEXT NOT NULL,
    stderr TEXT,
    exit_code INTEGER,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    PRIMARY KEY (project_dirname, chat_number, run_number),
    CHECK ((message_number IS NULL) = (side_chat_number IS NOT NULL)),
    CHECK ((side_chat_number IS NULL) = (side_message_number IS NULL)),
    FOREIGN KEY (project_dirname, chat_number, message_number)
        REFERENCES messages(project_dirname, chat_number, message_number) ON UPDATE CASCADE,
    FOREIGN KEY (project_dirname, chat_number, side_chat_number, side_message_number)
        REFERENCES side_messages(project_dirname, chat_number, side_chat_number, side_message_number) ON UPDATE CASCADE
) STRICT;

CREATE TABLE agent_events_new (
    project_dirname TEXT NOT NULL,
    chat_number INTEGER NOT NULL,
    run_number INTEGER NOT NULL,
    event_number INTEGER NOT NULL,
    line TEXT NOT NULL,
    received_at TEXT NOT NULL,
    PRIMARY KEY (project_dirname, chat_number, run_number, event_number),
    FOREIGN KEY (project_dirname, chat_number, run_number)
        REFERENCES agent_runs(project_dirname, chat_number, run_number) ON UPDATE CASCADE
) STRICT;

CREATE TEMP TABLE run_numbers AS
SELECT project_dirname, chat_number, message_number, run_number AS old_number, row_number() OVER (
    PARTITION BY project_dirname, chat_number ORDER BY started_at, message_number, run_number
) AS new_number
FROM agent_runs;

INSERT INTO agent_runs_new
    (project_dirname, chat_number, run_number, message_number, argv, prompt, stderr, exit_code, started_at, finished_at)
SELECT project_dirname, chat_number, new_number, message_number, argv, prompt, stderr, exit_code, started_at, finished_at
FROM agent_runs JOIN run_numbers USING (project_dirname, chat_number, message_number)
WHERE run_number = old_number;

INSERT INTO agent_events_new (project_dirname, chat_number, run_number, event_number, line, received_at)
SELECT project_dirname, chat_number, new_number, event_number, line, received_at
FROM agent_events JOIN run_numbers USING (project_dirname, chat_number, message_number)
WHERE run_number = old_number;

DROP TABLE run_numbers;
DROP TABLE agent_events;
DROP TABLE agent_runs;
ALTER TABLE agent_runs_new RENAME TO agent_runs;
ALTER TABLE agent_events_new RENAME TO agent_events;
""",
    # v7: a side chat may be deleted, so a chat keeps the last number it gave to one, and no number is given twice. No side
    # chat was deleted before, so the largest number in a chat is the last one given there.
    7: """
ALTER TABLE chats ADD COLUMN last_side_chat_number INTEGER NOT NULL DEFAULT 0;

UPDATE chats SET last_side_chat_number = (
    SELECT coalesce(max(side_chat_number), 0) FROM side_chats
    WHERE side_chats.project_dirname = chats.project_dirname AND side_chats.chat_number = chats.chat_number
);
""",
}

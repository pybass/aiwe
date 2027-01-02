"""The full current schema of the database, written as if the database were made from scratch.

A new database is made from SCHEMA at the latest version. Every schema change edits it and adds a migration that brings
the older databases to the same result. A migrated database may differ in the order of columns, never in their names,
types, or defaults.
"""

# Times are ISO 8601 text in UTC, so they compare as text: to the second, unless a column says otherwise.
SCHEMA = """
-- A user is a family member with a login.
CREATE TABLE users (
    -- For sign-in and URLs: lowercase letters, digits and dashes.
    username TEXT PRIMARY KEY,
    -- '<salt hex>$<scrypt digest hex>'.
    password_hash TEXT NOT NULL,
    -- 1 for the admin: the first user, and the only one with the flag.
    is_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1)),
    -- 0 for a user who works only in the projects opened to them. The admin sets it; the admin's own is always 1.
    can_create_projects INTEGER NOT NULL DEFAULT 1 CHECK (can_create_projects IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT, WITHOUT ROWID;

-- A user session is one signed-in browser. It lasts 30 days from created_at.
CREATE TABLE user_sessions (
    -- SHA-256 hex of the token in the browser's cookie, so the database file alone opens no session.
    token_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL REFERENCES users(username) ON UPDATE CASCADE ON DELETE CASCADE,
    created_at TEXT NOT NULL
) STRICT;

-- A project is one topic of work. Its files live in the folder `projects/<dirname>/` of the data dir.
CREATE TABLE projects (
    -- The folder name and the URL: 1 to 64 lowercase letters, digits and dashes. A user may change it.
    dirname TEXT PRIMARY KEY,
    -- What people see: any text.
    title TEXT NOT NULL,
    -- The agent the form of a new chat starts on. NULL = the default agent of the app.
    default_agent_name TEXT REFERENCES agents(name) ON UPDATE CASCADE ON DELETE SET NULL,
    created_at TEXT NOT NULL
) STRICT, WITHOUT ROWID;

-- The users who may open a project, each in a role. A user with no row here does not see the project. The user who
-- creates a project gets 'manager', and a project always keeps a manager: nobody changes their own row, and a user
-- who is the only manager of a project is not deleted.
CREATE TABLE project_access (
    project_dirname TEXT NOT NULL REFERENCES projects(dirname) ON UPDATE CASCADE ON DELETE CASCADE,
    username TEXT NOT NULL REFERENCES users(username) ON UPDATE CASCADE ON DELETE CASCADE,
    -- Each role may do what the one before it may, but only 'proposer' writes proposals. 'reader': sees the chats,
    -- the files and the proposals. 'proposer': also creates chats, names a chat that has no title, writes proposals,
    -- and changes and deletes their own. 'writer': writes to the agents open to them, sends and declines proposals,
    -- stops agents, renames, pins and finishes chats, sets the model of a chat, and deletes files and side chats.
    -- 'manager': also changes these rows, the project and its models, puts chats in the trash, and alone writes in the
    -- project chat.
    role TEXT NOT NULL CHECK (role IN ('reader', 'proposer', 'writer', 'manager')),
    PRIMARY KEY (project_dirname, username)
) STRICT, WITHOUT ROWID;

-- An agent is one login to an AI source, added by the admin. Only the users it is open to write to it: `agent_access`.
CREATE TABLE agents (
    -- What people see, and what an agent asks another agent by: lowercase letters, digits and dashes. The admin may
    -- change it.
    name TEXT PRIMARY KEY,
    -- What it runs on: 'claude-cli' or 'codex-cli'.
    kind TEXT NOT NULL,
    -- What the kind takes, one option per line as 'key=value', such as 'home_dir' of a CLI; empty for none. The
    -- code that runs the kind names the keys.
    options TEXT NOT NULL,
    -- 1 for the default agent of the app: the form of a new chat starts on it in a project that names no agent of
    -- its own. While the app has agents, exactly one has the flag: the first agent added, until the admin moves it.
    is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT, WITHOUT ROWID;

-- The users an agent is open to: a row means the user may write to the agent. Only the admin changes these rows, the
-- admin's own too. A new agent has no row, and a new user gets none.
CREATE TABLE agent_access (
    agent_name TEXT NOT NULL REFERENCES agents(name) ON UPDATE CASCADE ON DELETE CASCADE,
    username TEXT NOT NULL REFERENCES users(username) ON UPDATE CASCADE ON DELETE CASCADE,
    PRIMARY KEY (agent_name, username)
) STRICT, WITHOUT ROWID;

-- The agent that answers a user in taskwe, the task manager that has a chat run by this app. A user with no row has no
-- such chat. Only the admin changes these rows.
CREATE TABLE taskwe_agents (
    -- The same name in both apps.
    username TEXT PRIMARY KEY,
    agent_name TEXT NOT NULL,
    -- A model name from the list of the agent's CLI.
    model TEXT NOT NULL,
    -- One of that model's effort levels. NULL = the model has none.
    effort TEXT,
    -- Only an agent open to the user: the row goes when the agent is closed to them.
    FOREIGN KEY (agent_name, username) REFERENCES agent_access(agent_name, username) ON UPDATE CASCADE ON DELETE CASCADE
) STRICT, WITHOUT ROWID;

-- A chat is a named line of work in a project.
CREATE TABLE chats (
    project_dirname TEXT NOT NULL REFERENCES projects(dirname) ON UPDATE CASCADE,
    -- The number of the chat in its project: 1 for the first, then the largest plus one. 0 is the project chat, for
    -- work on the project itself, stored with its first message. It never changes. The page of the chat, its text
    -- file and a link to it name the chat by it.
    chat_number INTEGER NOT NULL,
    -- What people see in the list of chats: any text on one line, not unique. Empty until an agent or the user
    -- names the chat.
    title TEXT NOT NULL,
    -- 1 while the chat is in the trash, where the user put it: nobody writes there, and its text file is in a folder
    -- the search of an agent skips. The user may take it back.
    in_trash INTEGER NOT NULL DEFAULT 0 CHECK (in_trash IN (0, 1)),
    -- 1 while the chat is pinned: the list of chats sets it over the others, for every user of the project.
    -- Never 1 in the trash or in a finished chat: the trash and the finish take the pin away.
    pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    -- 1 while the matter of the chat is settled: a list sets the chat apart from the open ones. A new message of a user
    -- or a new proposal sets it back to 0. A chat in the trash keeps it.
    finished INTEGER NOT NULL DEFAULT 0 CHECK (finished IN (0, 1)),
    -- The `proposal_number` given to the latest proposal written in the chat, a deleted one too. 0 = none was
    -- written. A new proposal gets it plus one, so a number is never given twice.
    last_proposal_number INTEGER NOT NULL DEFAULT 0,
    -- The `side_chat_number` given to the latest side chat of the chat, a deleted one too. 0 = none was opened. A new
    -- side chat gets it plus one, so a number is never given twice.
    last_side_chat_number INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_dirname, chat_number)
) STRICT, WITHOUT ROWID;

-- A model setting is the model and the effort an agent writes with in one scope: the app, a project, or a chat. An
-- agent has at most one in each scope: the app puts a new one in place of the old. An agent that writes in a chat
-- takes the setting of the chat, else of its project, else of the app, else the choice of its CLI. A setting whose
-- model or effort the CLI no longer offers is passed over.
CREATE TABLE model_settings (
    agent_name TEXT NOT NULL REFERENCES agents(name) ON UPDATE CASCADE ON DELETE CASCADE,
    -- NULL = the setting of the app: the default of every project.
    project_dirname TEXT REFERENCES projects(dirname) ON UPDATE CASCADE ON DELETE CASCADE,
    -- The chat of that project the setting holds in. NULL = the default of the project, or the setting of the app.
    chat_number INTEGER,
    -- A model name from the list of the agent's CLI.
    model TEXT NOT NULL,
    -- One of that model's effort levels. NULL = the model has none.
    effort TEXT,
    CHECK (chat_number IS NULL OR project_dirname IS NOT NULL),
    FOREIGN KEY (project_dirname, chat_number) REFERENCES chats(project_dirname, chat_number) ON UPDATE CASCADE ON DELETE CASCADE
) STRICT;

-- A message is one text in a chat. Its kind says who wrote it and which columns it uses; the columns of the other
-- kind are NULL.
CREATE TABLE messages (
    -- The chat the message is in.
    project_dirname TEXT NOT NULL,
    chat_number INTEGER NOT NULL,
    -- The number of the message in its chat: 1 for the first, then the largest plus one, whatever the kind. It never
    -- changes. The numbers give the order in the chat. A link to the message and the text file of the chat name the
    -- message by it.
    message_number INTEGER NOT NULL,
    -- 'user': the user wrote it to an agent. 'answer': an agent wrote back, to the user or to the agent that asked it.
    kind TEXT NOT NULL,
    -- NULL while an agent writes an answer, or the answer waits for its agent. A failed answer keeps the part the agent
    -- finished: NULL when it finished none.
    text TEXT,
    -- A message of the user: when it was sent. An answer: when its agent started; until then, when the agent
    -- was picked or asked.
    created_at TEXT NOT NULL,

    -- Kind 'user' only.

    -- The user who wrote the message: an agent that answers it asks only the agents open to that user. NULL = the
    -- user was deleted since.
    username TEXT REFERENCES users(username) ON UPDATE CASCADE ON DELETE SET NULL,
    -- The answer an agent was writing, or was to write next, when the user sent this message to that agent. The agent
    -- got it in the same run, and that answer answers it too. NULL = the message started an answer of its own.
    added_to_message_number INTEGER,
    -- JSON list of the files the user sent with the message: their paths from the project folder, in
    -- `.aiwe/uploads/`, as they were then. An agent may have moved a file since.
    attachments TEXT NOT NULL DEFAULT '[]',

    -- Kind 'answer' only. An answer to the user has `reply_to_message_number`. An answer to an agent that asked has
    -- `asked_by_message_number` and `question` in its place.

    -- The message of the user that the answer answers.
    reply_to_message_number INTEGER,
    -- The answer to the user whose agent asked the question, while it wrote that answer. The chat shows the question
    -- and this answer folded under that answer.
    asked_by_message_number INTEGER,
    -- What the asking agent asked. NULL = an answer to the user.
    question TEXT,
    -- The agent that writes the answer.
    agent_name TEXT REFERENCES agents(name) ON UPDATE CASCADE,
    -- What the agent writes the answer with: a model name from the list of its CLI, and one of that model's effort
    -- levels, as `model_settings` gave them for the chat when the agent was picked or asked. NULL = the CLI chose.
    model TEXT,
    effort TEXT,
    -- Why the answer failed: the agent broke, it was stopped, or the app stopped. NULL = the agent has not
    -- ended yet, or the answer is done.
    error TEXT,
    -- The id of the agent's own session the answer was written in, such as the session of a CLI. The agent's next
    -- answer in the chat resumes it. NULL = the agent named none.
    agent_session_id TEXT,
    -- When the agent ended, with the answer done or failed. NULL until then: a message of the user has
    -- NULL too, so a query for the answers being written names the kind or the agent.
    finished_at TEXT,
    -- JSON list of the files that changed in the project folder while the agent wrote the answer: the files of the
    -- commit made when the answer ended, each as its path from the project folder and its kind, 'new', 'changed' or
    -- 'deleted'. Empty while the agent writes, for an answer to a question, and when nothing changed.
    changed_files TEXT NOT NULL DEFAULT '[]',

    PRIMARY KEY (project_dirname, chat_number, message_number),
    FOREIGN KEY (project_dirname, chat_number) REFERENCES chats(project_dirname, chat_number) ON UPDATE CASCADE,
    -- The three below point to a message of the same chat: the database refuses one of another chat.
    FOREIGN KEY (project_dirname, chat_number, added_to_message_number)
        REFERENCES messages(project_dirname, chat_number, message_number) ON UPDATE CASCADE,
    FOREIGN KEY (project_dirname, chat_number, reply_to_message_number)
        REFERENCES messages(project_dirname, chat_number, message_number) ON UPDATE CASCADE,
    FOREIGN KEY (project_dirname, chat_number, asked_by_message_number)
        REFERENCES messages(project_dirname, chat_number, message_number) ON UPDATE CASCADE
) STRICT;

-- A proposal is a message a user in the role 'proposer' wrote for a writer or a manager to send. It waits in its chat
-- until that user sends it as their own message, or it is deleted. It is not a message: no agent ever gets it, and
-- the text file of the chat does not hold it. A sent proposal leaves no row: the message keeps no link to it.
CREATE TABLE proposals (
    -- The chat it waits in.
    project_dirname TEXT NOT NULL,
    chat_number INTEGER NOT NULL,
    -- The number of the proposal in its chat: `chats.last_proposal_number` plus one when it was written. It is never
    -- given again, so a page that is old cannot name another proposal by it.
    proposal_number INTEGER NOT NULL,
    -- The user who wrote it.
    username TEXT NOT NULL REFERENCES users(username) ON UPDATE CASCADE ON DELETE CASCADE,
    -- As its author left it. The user who sends it may change the text of the message.
    text TEXT NOT NULL,
    -- JSON list of the files the user sent with it: their paths from the project folder, in `.aiwe/uploads/`, as
    -- `messages.attachments` holds them.
    attachments TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_dirname, chat_number, proposal_number),
    FOREIGN KEY (project_dirname, chat_number) REFERENCES chats(project_dirname, chat_number) ON UPDATE CASCADE
) STRICT;

-- A side chat is a talk with one agent beside a chat, which a command such as `/summary` opens. It is apart from that
-- chat, its main chat: no agent gets its messages there, and the text file of the main chat does not hold them.
CREATE TABLE side_chats (
    -- The main chat.
    project_dirname TEXT NOT NULL,
    chat_number INTEGER NOT NULL,
    -- The number of the side chat in its main chat: `chats.last_side_chat_number` plus one when it was opened. It never
    -- changes and is never given again, so an old link or a commit cannot name another side chat by it.
    side_chat_number INTEGER NOT NULL,
    -- The command that opened it, without the slash: 'summary'. The text after the command is the first message.
    command TEXT NOT NULL,
    -- The one agent that writes there.
    agent_name TEXT NOT NULL REFERENCES agents(name) ON UPDATE CASCADE,
    -- The id of the agent's own session in the side chat: its next answer resumes it. NULL until a run named one.
    agent_session_id TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_dirname, chat_number, side_chat_number),
    FOREIGN KEY (project_dirname, chat_number) REFERENCES chats(project_dirname, chat_number) ON UPDATE CASCADE
) STRICT;

-- A side message is one message of a user in a side chat, with the answer of the agent to it. The next one comes only
-- after the answer has ended.
CREATE TABLE side_messages (
    -- The side chat the message is in.
    project_dirname TEXT NOT NULL,
    chat_number INTEGER NOT NULL,
    side_chat_number INTEGER NOT NULL,
    -- 1 for the first message of the side chat, then the largest plus one. It never changes.
    side_message_number INTEGER NOT NULL,
    -- The user who wrote it. NULL = the user was deleted since.
    username TEXT REFERENCES users(username) ON UPDATE CASCADE ON DELETE SET NULL,
    -- What the user wrote. In the first message, the text after the command: empty when the user wrote the command alone.
    text TEXT NOT NULL,
    -- What the agent writes the answer with, as `model_settings` gave them for the main chat when the message was sent.
    -- NULL = the CLI chose.
    model TEXT,
    effort TEXT,
    -- NULL while the agent writes. A failed answer keeps the part the agent finished: NULL when it finished none.
    answer TEXT,
    -- Why the answer failed. NULL = the agent has not ended yet, or the answer is done.
    error TEXT,
    -- When the message was sent.
    created_at TEXT NOT NULL,
    -- When the agent ended, with the answer done or failed. NULL until then.
    finished_at TEXT,
    PRIMARY KEY (project_dirname, chat_number, side_chat_number, side_message_number),
    FOREIGN KEY (project_dirname, chat_number, side_chat_number)
        REFERENCES side_chats(project_dirname, chat_number, side_chat_number) ON UPDATE CASCADE
) STRICT;

-- The two tables below record how an agent worked. The meaning of a chat never depends on them: `messages` alone
-- must be enough for a person or a new agent. They are kept to study later how well the agents work: a person or an
-- agent reads them by hand, and the app itself does not. The runs of a side chat are deleted with it.

-- An agent run is one start of an agent's CLI, from its launch to its exit. It wrote either an answer in a chat, which
-- `message_number` names, or the answer of a side message, which the two `side_` columns name.
CREATE TABLE agent_runs (
    -- The chat of the answer, or the main chat of the side chat.
    project_dirname TEXT NOT NULL,
    chat_number INTEGER NOT NULL,
    -- The number of the run in its chat, the runs of its side chats included: 1 for the first, then the largest plus
    -- one. The number of a deleted run may be given again: nothing outside these two tables names a run. An answer has a
    -- second run only when the CLI lost its session and the app started it again.
    run_number INTEGER NOT NULL,
    -- NULL = the run wrote in a side chat.
    message_number INTEGER,
    -- NULL for both = the run wrote an answer in the chat itself.
    side_chat_number INTEGER,
    side_message_number INTEGER,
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
    finished_at TEXT,
    PRIMARY KEY (project_dirname, chat_number, run_number),
    CHECK ((message_number IS NULL) = (side_chat_number IS NOT NULL)),
    CHECK ((side_chat_number IS NULL) = (side_message_number IS NULL)),
    FOREIGN KEY (project_dirname, chat_number, message_number)
        REFERENCES messages(project_dirname, chat_number, message_number) ON UPDATE CASCADE,
    FOREIGN KEY (project_dirname, chat_number, side_chat_number, side_message_number)
        REFERENCES side_messages(project_dirname, chat_number, side_chat_number, side_message_number) ON UPDATE CASCADE
) STRICT;

-- An agent event is one line of a CLI's output stream, stored as it came. The lines of a run in `event_number` order
-- are its whole stdout: the last line of a run that got to its end holds the tokens, the cost and the duration.
CREATE TABLE agent_events (
    -- The run that printed the line.
    project_dirname TEXT NOT NULL,
    chat_number INTEGER NOT NULL,
    run_number INTEGER NOT NULL,
    -- From 1 within the run.
    event_number INTEGER NOT NULL,
    -- Without its line break. JSON as a rule, but stored unchecked.
    line TEXT NOT NULL,
    -- When the app read the line, to the millisecond: the gap between two lines shows how long a step took.
    received_at TEXT NOT NULL,
    PRIMARY KEY (project_dirname, chat_number, run_number, event_number),
    FOREIGN KEY (project_dirname, chat_number, run_number)
        REFERENCES agent_runs(project_dirname, chat_number, run_number) ON UPDATE CASCADE
) STRICT;
"""

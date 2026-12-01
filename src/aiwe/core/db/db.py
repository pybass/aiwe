"""SQLite storage: the connections and the migration runner. The queries live in the feature services."""

import sqlite3
import threading
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from aiwe.core.db.migrations import MIGRATIONS
from aiwe.core.db.schema import SCHEMA
from aiwe.core.errors import AiweError


class Db:
    """The database every feature service runs its own SQL on, through `conn`, the connection of its thread."""

    def __init__(self, path: Path) -> None:
        """Open the database and bring its schema to the latest version; the folder must exist."""
        self._path = path
        self._local = threading.local()  # `.own` is the `_ThreadConnection` of the thread that reads it
        self._write_lock = threading.Lock()
        self._migrate(path)
        # WAL: a thread reads while another writes, and neither waits. The mode is stored in the file, so one
        # connection sets it for all. While the database is open it has two more files, `-wal` and `-shm`: a copy
        # of the database file alone may miss the latest writes.
        self.conn.execute("PRAGMA journal_mode = WAL")

    @property
    def conn(self) -> sqlite3.Connection:
        """The connection of the calling thread, opened on first use and closed when the thread ends.

        One per thread: threads that share a connection share its prepared statements, so two that run the same SQL
        text at once get each other's rows. Never hand it to another thread: sqlite3 refuses it there.
        """
        own: _ThreadConnection | None = getattr(self._local, "own", None)
        if own is None:
            # autocommit=True gives every lone statement its own transaction, so a write is never left hanging in an
            # implicit one.
            conn = sqlite3.connect(self._path, autocommit=True)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")  # off by default, and set per connection
            own = self._local.own = _ThreadConnection(conn)
        return own.conn

    def close(self) -> None:
        """Close the connection of the calling thread, which cannot use the Db after. Other threads close their own."""
        self.conn.close()

    def _migrate(self, path: Path) -> None:
        """Make a new database from the full schema, or apply pending migrations; PRAGMA user_version tracks the version.

        Before the first pending migration the database is copied to `<path>.v<version>`, named by the version it has:
        the copy to go back to when a migration proves wrong. The app never deletes one. Refuses a database a newer app
        has migrated. AiweError also for a migration that leaves a row pointing to no row.
        """
        conn = self.conn
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        latest = max(MIGRATIONS)
        if version > latest:
            conn.close()
            raise AiweError(f"{path} has schema v{version}, this aiwe knows up to v{latest}: update aiwe")
        # The script and the version bump commit together: a crash midway rolls back cleanly, so a script is either
        # fully applied and recorded, or not at all.
        if version == 0:
            conn.executescript(f"BEGIN;\n{SCHEMA}\nPRAGMA user_version = {latest};\nCOMMIT;")
            return
        if version == latest:
            return
        # VACUUM INTO, not a copy of the file: it also takes the writes that are still in the `-wal` file. It refuses
        # a file that is there, which a start that failed at this version leaves.
        backup = path.with_name(f"{path.name}.v{version}")
        backup.unlink(missing_ok=True)
        conn.execute("VACUUM INTO ?", (str(backup),))
        # Off, so that a migration may make a table again. With the keys on, DROP TABLE first deletes the rows of the
        # table: the rows that point to them are deleted too, or the drop fails. Set here: inside a transaction the
        # switch does nothing.
        conn.execute("PRAGMA foreign_keys = OFF")
        for number in range(version + 1, latest + 1):
            # An error ends the start with the transaction open, and the exit of the process rolls it back.
            conn.execute("BEGIN")
            conn.executescript(MIGRATIONS[number])
            broken = conn.execute("PRAGMA foreign_key_check").fetchone()
            if broken is not None:
                table, parent = broken["table"], broken["parent"]
                raise AiweError(f"migration v{number} leaves a row of {table} that points to no row of {parent}")
            conn.execute(f"PRAGMA user_version = {number}")
            conn.execute("COMMIT")
        conn.execute("PRAGMA foreign_keys = ON")

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection]:
        """Run one or more statements as a single transaction; every write goes through here, reads need not.

        One at a time, under the lock: SQLite takes one writer at a time, and a second one that waits for it fails
        after five seconds. IMMEDIATE makes the transaction a writer from its start: one that reads first would fail
        on its write if another process had written in between.

        A call inside a transaction of the same thread opens no second one: its statements join the outer one, which
        commits or rolls back all of them. So a service may call another service inside its transaction.
        """
        conn = self.conn
        if conn.in_transaction:
            yield conn
            return
        with self._write_lock:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except Exception:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")


class _ThreadConnection:
    """Holds the connection of one thread, and closes it when the thread ends and drops what it kept in `threading.local`."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def __del__(self) -> None:
        self.conn.close()

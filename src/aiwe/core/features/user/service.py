import re
import secrets
import time
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from aiwe.core.db.models import User
from aiwe.core.errors import InvalidOperationError, NotFoundError
from aiwe.core.features.user.passwords import hash_password, password_matches, token_hash
from aiwe.core.service import Service

if TYPE_CHECKING:  # Core builds the services, so importing it for real here would close a cycle
    from aiwe.core.core import Core

SESSION_LIFETIME = timedelta(days=30)


class UserService(Service):
    """Owner of the `users` and `sessions` tables: the family members, their passwords, and who is signed in."""

    def __init__(self, core: Core) -> None:
        super().__init__(core)
        # By username: wrong passwords in a row, and the monotonic time of the last. Lost on a restart.
        self._failures: dict[str, tuple[int, float]] = {}

    def has_users(self) -> bool:
        """Whether the app has any user yet."""
        return self.core.db.conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None

    def list_users(self) -> list[User]:
        """Every user, by username."""
        return [User.from_row(row) for row in self.core.db.conn.execute("SELECT * FROM users ORDER BY username")]

    def create_first_admin(self, username: str, password: str) -> None:
        """Create the one admin, in an app with no users, and the system project for them.

        InvalidOperationError once any user exists, for a username not of lowercase letters, digits and dashes, or for
        an empty password.
        """
        self._create_user(username, password, first_admin=True, can_create_projects=True)
        self.core.services.project.create_system_project()

    def create_user(self, username: str, password: str, can_create_projects: bool) -> None:
        """Add a user who is not an admin, and who may create projects only when *can_create_projects*.

        InvalidOperationError for a taken username, one not of lowercase letters, digits and dashes, or an empty password.
        """
        self._create_user(username, password, first_admin=False, can_create_projects=can_create_projects)

    def _create_user(self, username: str, password: str, *, first_admin: bool, can_create_projects: bool) -> None:
        """Add a user, who is the admin when *first_admin*: that one is refused once any user exists.

        InvalidOperationError also for a taken username, one not of lowercase letters, digits and dashes, or an empty
        password.
        """
        if re.fullmatch(r"[a-z0-9][a-z0-9-]*", username) is None:
            raise InvalidOperationError("a username is lowercase letters, digits and dashes")
        # Hashed before the transaction: scrypt is slow by design, and a transaction holds every other write.
        password_hash = hash_password(password)
        with self.core.db.transaction() as conn:
            if first_admin and conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None:
                raise InvalidOperationError("the first admin already exists")
            if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone() is not None:
                raise InvalidOperationError(f"the username {username} is taken")
            conn.execute(
                "INSERT INTO users (username, password_hash, is_admin, can_create_projects, created_at) VALUES (?, ?, ?, ?, ?)",
                (username, password_hash, first_admin, can_create_projects, datetime.now(UTC).isoformat(timespec="seconds")),
            )

    def set_can_create_projects(self, username: str, value: bool) -> None:
        """Say whether the user may create projects; the projects they have access to stay as they are.

        NotFoundError for an unknown user; InvalidOperationError for the admin, who always may.
        """
        with self.core.db.transaction() as conn:
            row = conn.execute("SELECT is_admin FROM users WHERE username = ?", (username,)).fetchone()
            if row is None:
                raise NotFoundError(f"user {username} not found")
            if row["is_admin"]:
                raise InvalidOperationError("the admin always may create projects")
            conn.execute("UPDATE users SET can_create_projects = ? WHERE username = ?", (value, username))

    def set_password(self, username: str, password: str) -> None:
        """Set the password and end every session of the user.

        NotFoundError for an unknown user; InvalidOperationError for an empty password.
        """
        password_hash = hash_password(password)
        with self.core.db.transaction() as conn:
            updated = conn.execute("UPDATE users SET password_hash = ? WHERE username = ?", (password_hash, username))
            if updated.rowcount == 0:
                raise NotFoundError(f"user {username} not found")
            conn.execute("DELETE FROM sessions WHERE user_id = (SELECT id FROM users WHERE username = ?)", (username,))

    def change_password(self, username: str, current_password: str, password: str) -> None:
        """Set the password of a user who knows the current one, and end every session of theirs.

        NotFoundError for an unknown user; InvalidOperationError for a wrong current password or an empty new one.
        """
        row = self.core.db.conn.execute("SELECT password_hash FROM users WHERE username = ?", (username,)).fetchone()
        if row is None:
            raise NotFoundError(f"user {username} not found")
        if not password_matches(current_password, row["password_hash"]):
            raise InvalidOperationError("the current password is wrong")
        self.set_password(username, password)

    def delete_user(self, username: str) -> None:
        """Delete the user with their sessions and their access to projects. The caller keeps the admin out of it.

        The messages they wrote stay, and no longer name a user.

        NotFoundError for an unknown user; InvalidOperationError for a user who alone has full access to a project:
        nobody could open that project to anyone after.
        """
        with self.core.db.transaction() as conn:
            row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if row is None:
                raise NotFoundError(f"user {username} not found")
            sql = """
                SELECT 1 FROM project_access AS mine WHERE mine.user_id = ? AND mine.level = 'full' AND NOT EXISTS (
                    SELECT 1 FROM project_access AS other
                    WHERE other.project_id = mine.project_id AND other.level = 'full' AND other.user_id != mine.user_id
                )
            """
            if conn.execute(sql, (row["id"],)).fetchone() is not None:
                raise InvalidOperationError(f"user {username} alone has full access to a project: give it to another user first")
            # The sessions and the access go with the row: their `user_id` cascades. That of a message becomes NULL.
            conn.execute("DELETE FROM users WHERE id = ?", (row["id"],))

    def login(self, username: str, password: str) -> str:
        """Check the password and open a session; its token, for `find_session_user`.

        InvalidOperationError for a wrong username or password, the same for both. After 5 wrong passwords in a row
        the username waits a minute, the right password included. Deletes the sessions that ran out.
        """
        count, last = self._failures.get(username, (0, 0.0))
        if count >= 5 and time.monotonic() - last < 60:
            raise InvalidOperationError("too many wrong passwords: wait a minute")
        row = self.core.db.conn.execute("SELECT id, password_hash FROM users WHERE username = ?", (username,)).fetchone()
        if row is None or not password_matches(password, row["password_hash"]):
            self._failures[username] = (count + 1, time.monotonic())
            raise InvalidOperationError("wrong username or password")
        self._failures.pop(username, None)
        token = secrets.token_urlsafe(32)
        now = datetime.now(UTC)
        with self.core.db.transaction() as conn:
            conn.execute("DELETE FROM sessions WHERE created_at <= ?", ((now - SESSION_LIFETIME).isoformat(timespec="seconds"),))
            conn.execute(
                "INSERT INTO sessions (token_hash, user_id, created_at) VALUES (?, ?, ?)",
                (token_hash(token), row["id"], now.isoformat(timespec="seconds")),
            )
        return token

    def logout(self, token: str) -> None:
        """End the session that holds *token*; an unknown token is a no-op."""
        with self.core.db.transaction() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))

    def find_session_user(self, token: str) -> User | None:
        """The user of the session that holds *token*; None when there is no such session or it ran out."""
        row = self.core.db.conn.execute(
            "SELECT u.* FROM users u JOIN sessions s ON s.user_id = u.id WHERE s.token_hash = ? AND s.created_at > ?",
            (token_hash(token), (datetime.now(UTC) - SESSION_LIFETIME).isoformat(timespec="seconds")),
        ).fetchone()
        return None if row is None else User.from_row(row)

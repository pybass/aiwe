import re
import sqlite3

from aiwe.core.db.migrations import MIGRATIONS
from aiwe.core.db.schema import SCHEMA


def _structure(script: str) -> dict[str, dict[str, object]]:
    """What *script* makes in an empty database, by table; the order of the columns and the text of the SQL are left out."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(script)
    structure: dict[str, dict[str, object]] = {}
    for table, sql in conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'").fetchall():
        indexes = conn.execute(f"PRAGMA index_list('{table}')").fetchall()
        structure[table] = {
            # name: type, not null, default, position in the primary key
            "columns": {row[1]: row[2:] for row in conn.execute(f"PRAGMA table_info('{table}')")},
            # referenced table, column, referenced column, on update, on delete, match
            "foreign_keys": sorted(row[2:] for row in conn.execute(f"PRAGMA foreign_key_list('{table}')")),
            # name: unique, columns
            "indexes": {row[1]: (row[2], [c[2] for c in conn.execute(f"PRAGMA index_info('{row[1]}')")]) for row in indexes},
            # The pattern takes a check with brackets inside it, one level deep.
            "checks": sorted(re.findall(r"CHECK \((?:[^()]|\([^()]*\))*\)", sql)),
            # without rowid, strict
            "options": conn.execute(f"PRAGMA table_list('{table}')").fetchone()[4:],
        }
    conn.close()
    return structure


class TestSchema:
    """The full schema and the migrations, which must make the same database."""

    def test_matches_migrations(self) -> None:
        """A new database, made from the full schema, has the same structure as one brought up by every migration."""
        assert _structure(SCHEMA) == _structure("\n".join(MIGRATIONS[number] for number in sorted(MIGRATIONS)))

import fcntl
import sqlite3
import threading
from typing import Optional

MIGRATIONS = {
    1: {
        "up": [
            """
            CREATE TABLE IF NOT EXISTS schema_version (
                version INTEGER PRIMARY KEY,
                applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                telegram_id INTEGER UNIQUE NOT NULL,
                username TEXT,
                first_name TEXT,
                last_seen TIMESTAMP
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                key TEXT NOT NULL,
                data TEXT NOT NULL,
                version INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT DEFAULT (datetime('now')),
                UNIQUE(user_id, key)
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                trip_id INTEGER NOT NULL,
                amount REAL NOT NULL,
                currency TEXT NOT NULL,
                category TEXT,
                idempotency_key TEXT UNIQUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """,
        ],
        "down": [
            "DROP TABLE IF EXISTS expenses;",
            "DROP TABLE IF EXISTS sessions;",
            "DROP TABLE IF EXISTS users;",
            "DROP TABLE IF EXISTS schema_version;",
        ],
    },
    2: {
        "up": [
            # Example second migration: add metadata column to sessions
            "ALTER TABLE sessions ADD COLUMN metadata TEXT DEFAULT '{}';",
        ],
        "down": [
            # sqlite doesn't support DROP COLUMN easily; simplified down will recreate table
            """
            BEGIN TRANSACTION;
            CREATE TABLE sessions_new (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                key TEXT NOT NULL,
                data TEXT NOT NULL,
                version INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT DEFAULT (datetime('now')),
                UNIQUE(user_id, key)
            );
            INSERT INTO sessions_new(id,user_id,key,data,version,updated_at)
                SELECT id,user_id,key,data,version,updated_at FROM sessions;
            DROP TABLE sessions;
            ALTER TABLE sessions_new RENAME TO sessions;
            COMMIT;
            """,
        ],
    },
}

_migration_lock = threading.Lock()


def _get_current_version(conn: sqlite3.Connection) -> int:
    cur = conn.execute("SELECT version FROM schema_version ORDER BY version DESC LIMIT 1").fetchone()
    if not cur:
        return 0
    return int(cur[0])


def apply_migrations(conn: sqlite3.Connection, db_path: str, target_version: Optional[int] = None) -> None:
    """
    Apply migrations up to target_version (or latest if None).
    Uses fcntl.flock on db_path to prevent parallel migration runs.
    """
    if conn is None:
        raise ValueError("conn must be provided")
    # lock file to prevent concurrent migration
    with open(db_path, "rb+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            with _migration_lock:
                latest = max(MIGRATIONS.keys())
                target = latest if target_version is None else int(target_version)
                # ensure schema_version table exists
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_version (
                        version INTEGER PRIMARY KEY,
                        applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    );
                    """
                )
                conn.commit()
                current = _get_current_version(conn)
                if current == target:
                    return
                if current < target:
                    # apply up migrations
                    for ver in sorted(k for k in MIGRATIONS.keys() if current < k <= target):
                        for stmt in MIGRATIONS[ver]["up"]:
                            conn.execute(stmt)
                        conn.execute("INSERT INTO schema_version(version) VALUES(?)", (ver,))
                        conn.commit()
                else:
                    # apply down migrations (reverse order)
                    for ver in sorted((k for k in MIGRATIONS.keys() if target < k <= current), reverse=True):
                        for stmt in MIGRATIONS[ver]["down"]:
                            conn.execute(stmt)
                        # remove from schema_version
                        conn.execute("DELETE FROM schema_version WHERE version = ?", (ver,))
                        conn.commit()
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)

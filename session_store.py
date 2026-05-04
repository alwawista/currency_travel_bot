import json
import sqlite3
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import logging

from migrations import apply_migrations

logger = logging.getLogger(__name__)

# Cache defaults
CACHE_MAX_MEMORY_BYTES = 256 * 1024  # 256 KB default
CACHE_TTL_SECONDS = 60 * 60  # 1 hour


def _now_timestamp() -> float:
    return time.time()


class SessionStore:
    """
    Persistent store for sessions, users and expenses backed by SQLite.

    Public methods are thread-safe.
    """

    def __init__(self, db_path: str, cache_max_bytes: int = CACHE_MAX_MEMORY_BYTES, cache_ttl_seconds: int = CACHE_TTL_SECONDS):
        """
        Initialize SessionStore.

        :param db_path: path to sqlite database file.
        :param cache_max_bytes: approximate max memory for session cache.
        :param cache_ttl_seconds: ttl for cache entries and for cleanup default.
        """
        self.db_path = db_path
        self.cache_max = cache_max_bytes
        self.cache_ttl = cache_ttl_seconds

        # simple in-memory LRU cache: key -> (data_dict, version, stored_ts, size_bytes)
        self._cache: "OrderedDict[Tuple[int,str], Tuple[dict,int,float,int]]" = OrderedDict()
        self._cache_lock = threading.RLock()
        self._cache_size = 0

        # metrics
        self._metrics = {
            "sessions_saved": 0,
            "sessions_loaded": 0,
            "sessions_deleted": 0,
            "cache_hits": 0,
            "cache_misses": 0,
            "expenses_added": 0,
            "expenses_idempotent_skips": 0,
            "db_errors": 0,
        }

        # apply migrations (ensure schema exists)
        try:
            conn = self._get_conn()
            apply_migrations(conn, self.db_path)
            conn.close()
        except Exception:
            logger.exception("Failed to apply migrations at init")
            raise

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=3, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=3000;")
        conn.row_factory = sqlite3.Row
        return conn

    @contextmanager
    def _conn_ctx(self):
        conn = self._get_conn()
        try:
            yield conn
        finally:
            conn.close()

    def _make_cache_key(self, user_id: int, key: str) -> Tuple[int, str]:
        return (int(user_id), str(key))

    def _evict_if_needed(self) -> None:
        with self._cache_lock:
            while self._cache_size > self._cache_max and self._cache:
                _, (_, _, _, size) = self._cache.popitem(last=False)
                self._cache_size -= size

    def _calc_size(self, data: dict) -> int:
        return len(json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def save_session(self, user_id: int, key: str, data: Dict[str, Any], version: int = 1) -> bool:
        """
        Save session data. Returns True on success.
        Writes to DB first; only on success updates in-memory cache.
        """
        payload = json.dumps(data, ensure_ascii=False)
        try:
            with self._conn_ctx() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO sessions(user_id, key, data, version, updated_at)
                    VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(user_id, key) DO UPDATE SET
                      data=excluded.data,
                      version=excluded.version,
                      updated_at=CURRENT_TIMESTAMP
                    """,
                    (user_id, key, payload, int(version)),
                )
                conn.commit()
        except Exception:
            self._metrics["db_errors"] += 1
            logger.exception("DB error saving session")
            return False

        # update cache
        with self._cache_lock:
            cache_key = self._make_cache_key(user_id, key)
            size = self._calc_size(data)
            self._cache[cache_key] = (data, int(version), _now_timestamp(), size)
            # move to end as most recently used
            self._cache.move_to_end(cache_key)
            self._cache_size += size
            self._evict_if_needed()
        self._metrics["sessions_saved"] += 1
        return True

    def load_session(self, user_id: int, key: str, max_age_seconds: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """
        Load session. If max_age_seconds provided, return None when session is older.
        Checks cache first (LRU).
        """
        cache_key = self._make_cache_key(user_id, key)
        with self._cache_lock:
            entry = self._cache.get(cache_key)
            if entry:
                data, version, ts, size = entry
                age = _now_timestamp() - ts
                if max_age_seconds is not None and age > max_age_seconds:
                    # expire
                    self._cache.pop(cache_key, None)
                    self._cache_size -= size
                else:
                    # cache hit
                    self._cache.move_to_end(cache_key)
                    self._metrics["cache_hits"] += 1
                    self._metrics["sessions_loaded"] += 1
                    return data
        # cache miss -> load from DB
        self._metrics["cache_misses"] += 1
        try:
            with self._conn_ctx() as conn:
                row = conn.execute(
                    "SELECT data, updated_at FROM sessions WHERE user_id = ? AND key = ? LIMIT 1",
                    (user_id, key),
                ).fetchone()
                if not row:
                    return None
                # check age
                updated_at = datetime.fromisoformat(row["updated_at"])
                if max_age_seconds is not None:
                    if (datetime.utcnow() - updated_at).total_seconds() > max_age_seconds:
                        return None
                data = json.loads(row["data"])
        except Exception:
            self._metrics["db_errors"] += 1
            logger.exception("DB error loading session")
            return None

        # populate cache
        with self._cache_lock:
            size = self._calc_size(data)
            self._cache[cache_key] = (data, 1, _now_timestamp(), size)
            self._cache.move_to_end(cache_key)
            self._cache_size += size
            self._evict_if_needed()
        self._metrics["sessions_loaded"] += 1
        return data

    def delete_session(self, user_id: int, key: str) -> None:
        """Delete session from DB and cache."""
        try:
            with self._conn_ctx() as conn:
                conn.execute("DELETE FROM sessions WHERE user_id = ? AND key = ?", (user_id, key))
                conn.commit()
        except Exception:
            self._metrics["db_errors"] += 1
            logger.exception("DB error deleting session")
            return
        with self._cache_lock:
            cache_key = self._make_cache_key(user_id, key)
            ent = self._cache.pop(cache_key, None)
            if ent:
                _, _, _, size = ent
                self._cache_size -= size
        self._metrics["sessions_deleted"] += 1

    def ensure_user(self, user_id: int, username: Optional[str], first_name: Optional[str]) -> int:
        """
        Ensure user exists. Returns internal user id (same as telegram/user_id here).
        """
        try:
            with self._conn_ctx() as conn:
                conn.execute(
                    """
                    INSERT INTO users(telegram_id, username, first_name, last_seen)
                    VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(telegram_id) DO UPDATE SET
                      username=excluded.username,
                      first_name=excluded.first_name,
                      last_seen=CURRENT_TIMESTAMP
                    """,
                    (int(user_id), username or "", first_name or ""),
                )
                conn.commit()
                row = conn.execute("SELECT id FROM users WHERE telegram_id = ? LIMIT 1", (int(user_id),)).fetchone()
                return int(row["id"])
        except Exception:
            self._metrics["db_errors"] += 1
            logger.exception("DB error ensuring user")
            raise

    def get_user(self, user_id: int) -> Optional[Dict[str, Any]]:
        """Return user record or None."""
        try:
            with self._conn_ctx() as conn:
                row = conn.execute("SELECT telegram_id, username, first_name, last_seen FROM users WHERE telegram_id = ? LIMIT 1", (int(user_id),)).fetchone()
                if not row:
                    return None
                return {"telegram_id": row["telegram_id"], "username": row["username"], "first_name": row["first_name"], "last_seen": row["last_seen"]}
        except Exception:
            self._metrics["db_errors"] += 1
            logger.exception("DB error get_user")
            return None

    def add_expense(self, user_id: int, trip_id: int, amount: float, currency: str, category: str, idempotency_key: str) -> bool:
        """
        Add an expense. Idempotent by idempotency_key.
        Returns True when inserted, False when skipped due to existing idempotency_key.
        """
        try:
            with self._conn_ctx() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO expenses(user_id, trip_id, amount, currency, category, idempotency_key, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    """,
                    (int(user_id), int(trip_id), float(amount), str(currency), str(category), str(idempotency_key)),
                )
                conn.commit()
                self._metrics["expenses_added"] += 1
                return True
        except sqlite3.IntegrityError:
            # unique constraint on idempotency_key
            self._metrics["expenses_idempotent_skips"] += 1
            return False
        except Exception:
            self._metrics["db_errors"] += 1
            logger.exception("DB error adding expense")
            raise

    def get_expenses(self, user_id: int, trip_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """Return list of expenses for a user (optionally filtered by trip_id)."""
        try:
            with self._conn_ctx() as conn:
                if trip_id is None:
                    rows = conn.execute("SELECT * FROM expenses WHERE user_id = ? ORDER BY created_at DESC", (int(user_id),)).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM expenses WHERE user_id = ? AND trip_id = ? ORDER BY created_at DESC", (int(user_id), int(trip_id))).fetchall()
                return [dict(r) for r in rows]
        except Exception:
            self._metrics["db_errors"] += 1
            logger.exception("DB error get_expenses")
            return []

    def cleanup_old_sessions(self) -> int:
        """
        Remove sessions older than cache_ttl. Returns number deleted.
        No background threads here — called externally.
        """
        cutoff = datetime.utcnow() - timedelta(seconds=self.cache_ttl)
        try:
            with self._conn_ctx() as conn:
                cur = conn.execute("DELETE FROM sessions WHERE updated_at < ?", (cutoff.isoformat(),))
                deleted = cur.rowcount
                conn.commit()
        except Exception:
            self._metrics["db_errors"] += 1
            logger.exception("DB error cleanup_old_sessions")
            return 0
        # also purge cache entries older than ttl
        now = _now_timestamp()
        with self._cache_lock:
            keys_to_delete = []
            for k, (_, _, ts, size) in self._cache.items():
                if now - ts > self.cache_ttl:
                    keys_to_delete.append(k)
            for k in keys_to_delete:
                _, _, _, size = self._cache.pop(k, (None, None, None, 0))
                self._cache_size -= size
        return deleted

    def get_stats(self) -> Dict[str, Any]:
        """Return metrics and cache stats."""
        with self._cache_lock:
            return {
                "metrics": dict(self._metrics),
                "cache_size_bytes": self._cache_size,
                "cache_entries": len(self._cache),
            }

    def close(self) -> None:
        """Close the store: clear cache and release resources."""
        with self._cache_lock:
            self._cache.clear()
            self._cache_size = 0

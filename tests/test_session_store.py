import time
import threading

import pytest

from session_store import SessionStore


def make_store(tmp_path):
    path = str(tmp_path / "test.db")
    store = SessionStore(path, cache_max_bytes=10 * 1024, cache_ttl_seconds=1)
    return store


def test_save_load_and_max_age(tmp_path):
    store = make_store(tmp_path)
    uid = 123
    assert store.save_session(uid, "flow", {"step": 1})
    loaded = store.load_session(uid, "flow")
    assert loaded == {"step": 1}
    # max_age_seconds=0 should consider immediately expired
    assert store.load_session(uid, "flow", max_age_seconds=0) is None
    store.close()


def test_idempotent_expense_and_get(tmp_path):
    store = make_store(tmp_path)
    uid = 5
    store.ensure_user(uid, "bob", "Bob")
    ok = store.add_expense(uid, trip_id=1, amount=10.5, currency="EUR", category="food", idempotency_key="k1")
    assert ok is True
    ok2 = store.add_expense(uid, trip_id=1, amount=10.5, currency="EUR", category="food", idempotency_key="k1")
    assert ok2 is False
    exps = store.get_expenses(uid)
    assert len(exps) == 1
    store.close()


def test_concurrent_idempotent_inserts(tmp_path):
    store = make_store(tmp_path)
    uid = 7
    store.ensure_user(uid, "alice", "Alice")
    key = "concurrent-1"

    def worker(results, idx):
        try:
            res = store.add_expense(uid, trip_id=2, amount=1.0, currency="USD", category="x", idempotency_key=key)
            results[idx] = res
        except Exception as e:
            results[idx] = e

    threads = []
    results = [None] * 8
    for i in range(8):
        t = threading.Thread(target=worker, args=(results, i))
        threads.append(t)
        t.start()
    for t in threads:
        t.join()
    # exactly one True, rest False
    trues = sum(1 for r in results if r is True)
    falses = sum(1 for r in results if r is False)
    assert trues == 1
    assert falses == 7
    exps = store.get_expenses(uid, trip_id=2)
    assert len(exps) == 1
    store.close()


def test_cleanup_old_sessions(tmp_path):
    store = make_store(tmp_path)
    uid = 9
    assert store.save_session(uid, "a", {"x": 1})
    assert store.save_session(uid, "b", {"x": 2})
    # artificially mark 'a' as old by updating DB directly
    with store._conn_ctx() as conn:
        cutoff = (time.time() - 3600)
        old_ts = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(cutoff - 10))
        conn.execute("UPDATE sessions SET updated_at = ? WHERE user_id = ? AND key = ?", (old_ts, uid, "a"))
        conn.commit()
    deleted = store.cleanup_old_sessions()
    assert deleted >= 1
    # session 'b' should still load
    assert store.load_session(uid, "b") == {"x": 2}
    store.close()

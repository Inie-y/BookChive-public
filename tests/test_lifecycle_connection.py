"""bookchive.db is opened once per thread, not once per call: a rebuild registers every book, and an open + fsync commit per book cost 53 ms each."""
import sqlite3
import threading

import pytest

from core import identity
from core.db_paths import connect_lifecycle_db


@pytest.fixture()
def path(tmp_path):
    p = tmp_path / "bookchive.db"
    con = connect_lifecycle_db(p)
    con.execute("CREATE TABLE t (k TEXT PRIMARY KEY, v TEXT)")
    con.commit()
    return p


def test_the_same_thread_and_file_get_the_same_connection(path, tmp_path):
    assert connect_lifecycle_db(path) is connect_lifecycle_db(path)
    assert connect_lifecycle_db(path) is not connect_lifecycle_db(tmp_path / "other.db")


def test_close_keeps_the_connection_usable_and_discards_uncommitted_work(path):
    con = connect_lifecycle_db(path)
    con.execute("INSERT INTO t VALUES ('kept', '1')")
    con.commit()
    con.execute("INSERT INTO t VALUES ('dropped', '2')")
    con.close()                                                    # what every caller does at the end
    again = connect_lifecycle_db(path)
    assert again is con
    assert [r["k"] for r in again.execute("SELECT k FROM t")] == ["kept"]     # the uncommitted insert is gone, as a real close would do
    assert not again.in_transaction                                 # and no write lock is left behind
    other = sqlite3.connect(str(path), timeout=1)
    other.execute("INSERT INTO t VALUES ('from-elsewhere', '3')")   # a second writer is not blocked
    other.commit()
    other.close()


def test_rows_are_named_and_another_thread_has_its_own_connection(path):
    con = connect_lifecycle_db(path)
    con.execute("INSERT INTO t VALUES ('a', 'x')")
    con.commit()
    assert con.execute("SELECT v FROM t WHERE k='a'").fetchone()["v"] == "x"
    seen = {}

    def worker():
        other = connect_lifecycle_db(path)
        seen["same"] = other is con
        seen["value"] = other.execute("SELECT v FROM t WHERE k='a'").fetchone()["v"]

    t = threading.Thread(target=worker)
    t.start()
    t.join()
    assert seen == {"same": False, "value": "x"}


def test_identity_registers_and_resolves_through_the_shared_connection(tmp_path, monkeypatch):
    monkeypatch.setattr(identity, "_DB_PATH", tmp_path / "bookchive.db")
    identity.ensure_tables()
    for i in range(5):
        identity.db_register(f"uuid-{i}", f"postype_{i}_abcdef01")
    assert identity.get_uuid_for_file_id("postype_3_abcdef01") == "uuid-3"
    identity.db_register("uuid-3", "postype_33_abcdef01")           # the same uuid moves to another file id
    assert identity.get_uuid_for_file_id("postype_33_abcdef01") == "uuid-3"


def test_a_write_left_open_by_a_caller_that_failed_is_not_committed_by_the_next_one(path):
    con = connect_lifecycle_db(path)
    con.execute("INSERT INTO t VALUES ('half', 'done')")           # the caller raised before commit() and close()
    nxt = connect_lifecycle_db(path)
    nxt.execute("INSERT INTO t VALUES ('good', '1')")
    nxt.commit()
    assert [r["k"] for r in nxt.execute("SELECT k FROM t ORDER BY k")] == ["good"]


def test_a_fresh_database_gets_the_identity_tables_without_anyone_asking(tmp_path, monkeypatch):
    monkeypatch.setattr(identity, "_DB_PATH", tmp_path / "fresh.db")          # a new install: no tables yet, nothing called ensure_tables()
    identity.db_register("uuid-1", "postype_1_abcdef01")
    assert identity.get_uuid_for_file_id("postype_1_abcdef01") == "uuid-1"
    identity.db_record_absorption("uuid-2", "uuid-1")
    assert identity.resolve_canonical_uuid("uuid-2") == "uuid-1"                # the absorption table exists too

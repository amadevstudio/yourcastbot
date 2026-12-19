# -*- coding: utf-8 -*-
"""get_user_by_tg finds or creates a user, and never deletes one.

It used to answer any error of its SELECT ("database is locked" under load)
by deleting the user's row and inserting a new one: a new users.id, so the
plan (user_tariff_cs.uid) and everything keyed by the old id were orphaned.

Uses a temporary file DB only. Run: python db/test_get_user_by_tg.py
"""
import os
import sqlite3
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from db.sqliteAdapter import SQLighter  # noqa: E402


def _assert_eq(got, expected, label):
    if got != expected:
        raise AssertionError("%s: expected %r, got %r" % (label, expected, got))
    print("ok  %s = %r" % (label, got))


class _LockedOnce:
    """A cursor whose first SELECT from users fails as a busy database does."""

    def __init__(self, cursor):
        self._cursor = cursor
        self.failed = False

    def execute(self, sql, *args):
        if not self.failed and sql.lstrip().upper().startswith("SELECT") and "users" in sql:
            self.failed = True
            raise sqlite3.OperationalError("database is locked")
        return self._cursor.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._cursor, name)


def main():
    path = os.path.join(tempfile.mkdtemp(prefix="yourcast_get_user_"), "u.db")
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE users (id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT UNIQUE, "
        "telegramId INTEGER NOT NULL UNIQUE, lang char(15), deleted_at TEXT, "
        "nosub_digest_sent_at TEXT, created_at TEXT)")
    conn.commit()
    conn.close()
    db = SQLighter(path)
    try:
        created = db.get_user_by_tg(5001)
        _assert_eq(created["telegramId"], 5001, "a new chat gets a row")
        _assert_eq(db.get_user_by_tg(5001)["id"], created["id"], "the same row next time")

        real = db.cursor
        db.cursor = _LockedOnce(real)
        try:
            db.get_user_by_tg(5001)
            raised = False
        except sqlite3.OperationalError:
            raised = True
        finally:
            db.cursor = real
        _assert_eq(raised, True, "a busy database is an error, not a new user")
        row = db.connection.execute(
            "SELECT id FROM users WHERE telegramId = 5001").fetchall()
        _assert_eq([r["id"] for r in row], [created["id"]], "the row and its id survive")
    finally:
        db.close()
    print("all get_user_by_tg checks passed")


if __name__ == "__main__":
    main()

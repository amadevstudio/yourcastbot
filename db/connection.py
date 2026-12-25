# -*- coding: utf-8 -*-
"""Shared SQLite connection helper.

Every production connection should go through connect_sqlite() so WAL,
busy_timeout, and synchronous=NORMAL are applied consistently.

New migrations and scripts that open the bot DB should import this helper
rather than calling sqlite3.connect() directly.

WAL is not enabled for :memory: / mode=memory URIs.
PRAGMA foreign_keys is on: a table that declares a key (since migration
00027: episodes, tg_files) has it checked and its rows cascade. The older
tables declare none, so nothing about them changes.
"""
import sqlite3
import time

DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_BUSY_TIMEOUT_MS = int(DEFAULT_TIMEOUT_SECONDS * 1000)


def _is_memory_database(database: str) -> bool:
    name = str(database).strip().lower()
    if name == ":memory:":
        return True
    if name.startswith("file:") and (":memory:" in name or "mode=memory" in name):
        return True
    return False


def _enable_wal(conn: sqlite3.Connection) -> None:
    # Simultaneous DELETE -> WAL switches deadlock on the SHARED->EXCLUSIVE upgrade and fail
    # immediately with SQLITE_BUSY; checking first and retrying avoids spurious lock errors.
    for attempt in range(10):
        try:
            mode = conn.execute("PRAGMA journal_mode").fetchone()
            if mode and str(mode[0]).lower() == "wal":
                return
            conn.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError as e:
            if "locked" not in str(e).lower() and "busy" not in str(e).lower():
                raise
            if attempt == 9:
                raise
            time.sleep(0.01 * (attempt + 1))


def connect_sqlite(
        database: str,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS) -> sqlite3.Connection:
    # timeout= on connect IS busy_timeout, in seconds
    conn = sqlite3.connect(database, timeout=timeout_seconds)
    busy_timeout_ms = int(round(timeout_seconds * 1000))
    conn.execute("PRAGMA busy_timeout=%d" % busy_timeout_ms)
    if not _is_memory_database(database):
        _enable_wal(conn)
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn

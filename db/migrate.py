# -*- coding: utf-8 -*-
"""Ordered, tracked SQLite migrations (`schema_migrations`).

Runs automatically once at supervisor startup (`main.py`) before child roles
spawn, and manually via `python db/migrate.py [--db PATH]`.

Legacy standalone scripts 00001..00023 already ran on production and are not
imported automatically (`MANAGED_FROM = 24`). New migrations starting at
00024_* are `.sql` files or `.py` modules exposing `upgrade(conn)` or
`upgrade(conn, database)`.
"""
from __future__ import annotations

import argparse
import importlib.util
import inspect
import os
import re
import sqlite3
import sys
import time
from typing import List, Optional, Tuple

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from db.connection import connect_sqlite  # noqa: E402
from lib.tools.logger import logger  # noqa: E402

MIGRATIONS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "migrations")
MANAGED_FROM = 24
_FILE_RE = re.compile(r"^(\d+)_([A-Za-z0-9_.-]+)\.(sql|py)$")

SCHEMA_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    name TEXT PRIMARY KEY,
    applied_at REAL NOT NULL
);
"""


def _discover(migrations_dir: str) -> List[Tuple[int, str, str, str]]:
    found = []
    if not os.path.isdir(migrations_dir):
        return found
    for entry in os.listdir(migrations_dir):
        match = _FILE_RE.match(entry)
        if not match:
            continue
        num = int(match.group(1))
        if num < MANAGED_FROM:
            continue
        stem = os.path.splitext(entry)[0]
        ext = match.group(3)
        found.append((num, stem, ext, os.path.join(migrations_dir, entry)))
    found.sort(key=lambda item: (item[0], item[1]))
    return found


def _load_module(name: str, path: str):
    spec = importlib.util.spec_from_file_location("yourcast_mig_%s" % name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load migration %s" % path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _apply_one(conn: sqlite3.Connection, database: str, name: str, ext: str, path: str) -> None:
    if ext == "sql":
        with open(path, encoding="utf-8") as f:
            sql = f.read().strip()
        if sql:
            conn.executescript(sql)
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations (name, applied_at) VALUES (?, ?)",
            (name, time.time()),
        )
        conn.commit()
        return

    module = _load_module(name, path)
    upgrade = getattr(module, "upgrade", None)
    if not callable(upgrade):
        raise RuntimeError("Migration %s has no upgrade() function" % path)

    params = len(inspect.signature(upgrade).parameters)
    if params >= 2:
        # Multi-connection baseline helper manages its own per-helper commits;
        # close any read transaction first so secondary connections never block.
        conn.commit()
        upgrade(conn, database)
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations (name, applied_at) VALUES (?, ?)",
            (name, time.time()),
        )
        conn.commit()
        return

    conn.execute("BEGIN IMMEDIATE")
    try:
        upgrade(conn)
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations (name, applied_at) VALUES (?, ?)",
            (name, time.time()),
        )
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
        raise


def migrate(database: Optional[str] = None, migrations_dir: Optional[str] = None,
            timeout_seconds: float = 60.0) -> List[str]:
    """Apply all pending managed migrations in order; return names applied."""
    if database is None:
        from config import db_path as database
    migrations_dir = MIGRATIONS_DIR if migrations_dir is None else migrations_dir

    conn = connect_sqlite(database, timeout_seconds=timeout_seconds)
    try:
        conn.execute(SCHEMA_TABLE_SQL)
        conn.commit()
        applied = {
            row[0]
            for row in conn.execute("SELECT name FROM schema_migrations").fetchall()
        }
        newly_applied: List[str] = []
        for _num, name, ext, path in _discover(migrations_dir):
            if name in applied:
                continue
            _apply_one(conn, database, name, ext, path)
            applied.add(name)
            newly_applied.append(name)
        if newly_applied:
            logger.log("Applied DB migrations:", ", ".join(newly_applied))
        return newly_applied
    finally:
        conn.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Apply pending Yourcast SQLite migrations.")
    parser.add_argument("--db", default=None, help="Path to SQLite database (defaults to config.db_path)")
    args = parser.parse_args(argv)
    applied = migrate(args.db)
    print("applied:" if applied else "up-to-date", ", ".join(applied) if applied else "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

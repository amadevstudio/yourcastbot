# -*- coding: utf-8 -*-
"""Tracked SQLite migrations: ordered, transactional, idempotent, once per database.

Run from the repo root: python db/test_migrate.py
"""
import os
import sqlite3
import sys
import tempfile
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


def _assert_eq(got, expected, label):
    if got != expected:
        raise AssertionError("%s: expected %r, got %r" % (label, expected, got))
    print("ok  %s = %r" % (label, got))


def _cols(conn, table):
    return {row[1] for row in conn.execute("PRAGMA table_info(%s)" % table).fetchall()}


def _tables(conn):
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}


def _schema_db():
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    schema_path = os.path.join(_ROOT, "tools", "botsim", "schema.sql")
    with open(schema_path, encoding="utf-8") as f:
        sql = f.read()
    conn = sqlite3.connect(path)
    conn.executescript(sql)
    conn.close()
    return path


def _legacy_db():
    """Minimal pre-2026-10 database before runtime columns/tables existed."""
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, telegramId INTEGER UNIQUE, lang TEXT);
        CREATE TABLE channels (id INTEGER PRIMARY KEY, name TEXT, rss_link TEXT);
        CREATE TABLE user_channel_cs (id INTEGER PRIMARY KEY, user_telegram_id INTEGER,
            channel_id INTEGER, notify INTEGER);
        CREATE TABLE user_tariff_cs (id INTEGER PRIMARY KEY, uid INTEGER, tariff_id INTEGER,
            balance INTEGER, notify_count INTEGER, time_left INTEGER);
        CREATE TABLE payment_history (user_id INTEGER, service_type TEXT, invoice_id TEXT,
            invoice_hash TEXT, status TEXT, amount INTEGER, datetime TEXT);
    """)
    conn.commit()
    conn.close()
    return path


def test_baseline_on_schema_and_legacy():
    from db import migrate

    for label, path in (("schema.sql", _schema_db()), ("legacy", _legacy_db())):
        try:
            applied = migrate.migrate(path)
            _assert("00024_baseline_runtime_schema" in applied,
                    "%s: baseline migration applied" % label)
            second = migrate.migrate(path)
            _assert_eq(second, [], "%s: second run is a no-op" % label)

            conn = sqlite3.connect(path)
            try:
                tables = _tables(conn)
                for name in ("schema_migrations", "send_outbox", "bot_runtime_kv", "digest_outbox",
                             "payment_effects", "plan_grants", "click_packs", "usage_events",
                             "ai_episodes", "studio_jobs", "studio_cache", "voice_batches",
                             "episodes", "tg_files", "feed_recovery", "user_activity", "winback",
                             "admin_mail_jobs"):
                    _assert(name in tables, "%s: has table %s" % (label, name))
                _assert({"deleted_at", "nosub_digest_enabled", "nosub_digest_sent_at",
                         "created_at", "episode_format", "flags"} <= _cols(conn, "users"),
                        "%s: users runtime columns present" % label)
                _assert({"http_etag", "http_last_modified"} <= _cols(conn, "channels"),
                        "%s: channels validator columns present" % label)
                _assert({"charged", "bundle_back"} <= _cols(conn, "payment_history"),
                        "%s: payment_history columns present" % label)
            finally:
                conn.close()
        finally:
            os.remove(path)


def test_custom_sql_and_py_and_rollback():
    from db import migrate

    tmp = tempfile.mkdtemp(prefix="yourcast_mig_")
    mig_dir = os.path.join(tmp, "migrations")
    os.makedirs(mig_dir)
    db_path = os.path.join(tmp, "t.db")

    with open(os.path.join(mig_dir, "00002_legacy_ignored.py"), "w", encoding="utf-8") as f:
        f.write("raise RuntimeError('legacy script below MANAGED_FROM must not be imported')\n")
    with open(os.path.join(mig_dir, "00024_init.sql"), "w", encoding="utf-8") as f:
        f.write("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT);\n")
    with open(os.path.join(mig_dir, "00025_seed.py"), "w", encoding="utf-8") as f:
        f.write("def upgrade(conn):\n    conn.execute(\"INSERT INTO items (name) VALUES ('ok')\")\n")

    applied = migrate.migrate(db_path, migrations_dir=mig_dir)
    _assert_eq(applied, ["00024_init", "00025_seed"], "runs 00024+ sql and py in order, skips <=23")
    _assert_eq(migrate.migrate(db_path, migrations_dir=mig_dir), [], "idempotent on rerun")

    with open(os.path.join(mig_dir, "00026_broken.py"), "w", encoding="utf-8") as f:
        f.write(
            "def upgrade(conn):\n"
            "    conn.execute(\"INSERT INTO items (name) VALUES ('partial')\")\n"
            "    raise RuntimeError('boom')\n"
        )
    failed = False
    try:
        migrate.migrate(db_path, migrations_dir=mig_dir)
    except RuntimeError:
        failed = True
    _assert(failed, "failing migration propagates error")

    conn = sqlite3.connect(db_path)
    try:
        rows = [r[0] for r in conn.execute("SELECT name FROM items").fetchall()]
        _assert_eq(rows, ["ok"], "failed py migration rolled back partial write")
        recorded = [r[0] for r in conn.execute("SELECT name FROM schema_migrations ORDER BY name").fetchall()]
        _assert_eq(recorded, ["00024_init", "00025_seed"], "failed migration not recorded")
    finally:
        conn.close()


def test_main_calls_migrate_before_spawn():
    main_path = os.path.join(_ROOT, "main.py")
    with open(main_path, encoding="utf-8") as f:
        src = f.read()
    mig_idx = src.find("migrate")
    spawn_idx = src.find("run_supervisor(")
    _assert(mig_idx != -1 and spawn_idx != -1 and mig_idx < spawn_idx,
            "main.py runs migrations before spawning child roles")


def main():
    test_baseline_on_schema_and_legacy()
    test_custom_sql_and_py_and_rollback()
    test_main_calls_migrate_before_spawn()
    print("all migration tests passed (%s)" % int(time.time()))


if __name__ == "__main__":
    main()

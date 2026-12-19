# -*- coding: utf-8 -*-
"""Baseline tracked migration: ensure all post-00023 runtime tables, columns, and indexes exist."""
from __future__ import annotations

import os
import sqlite3
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute("PRAGMA table_info(%s)" % table).fetchall()}


def _add_column_if_missing(conn: sqlite3.Connection, table: str, column: str, col_def: str) -> None:
    cols = _table_columns(conn, table)
    if not cols or column in cols:
        return
    try:
        conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, column, col_def))
        conn.commit()
    except sqlite3.OperationalError as e:
        if "duplicate column" not in str(e).lower():
            raise


def upgrade(connection: sqlite3.Connection, database=None) -> None:
    from app.admin_web import mail_jobs
    from db import (
        activity, ai, click_packs, feed_recovery, listening,
        payment_effects, payments, plan_grants, runtime_kv, sqliteAdapter,
        studio, usage, winback)
    from db.hot_indexes import ensure_hot_path_indexes

    # Legacy column checks without per-db cache in sqliteAdapter
    _add_column_if_missing(connection, "users", "deleted_at", "text")
    _add_column_if_missing(connection, "channels", "http_etag", "TEXT")
    _add_column_if_missing(connection, "channels", "http_last_modified", "TEXT")

    sqliteAdapter.ensure_send_outbox_table(connection, database)
    sqliteAdapter.ensure_bot_runtime_kv_table(connection, database)
    sqliteAdapter.ensure_digest_outbox_table(connection, database)
    sqliteAdapter.ensure_users_nosub_digest_columns(connection, database)
    sqliteAdapter.ensure_users_created_at_column(connection, database)
    sqliteAdapter.ensure_users_episode_format_columns(connection, database)

    if _table_columns(connection, "payment_history"):
        payments.ensure_charged_column(connection)
        payments.ensure_bundle_back_column(connection)

    payment_effects.ensure_table(connection)
    plan_grants.ensure_table(connection)
    runtime_kv.ensure_table(connection, database)
    connection.commit()

    ensure_hot_path_indexes(connection, database)

    for repo_connect in (
        click_packs.connect,
        usage.connect,
        ai.connect,
        studio.connect,
        listening.connect,
        feed_recovery.connect,
        activity.connect,
        winback.connect,
        mail_jobs.ensure_table,
    ):
        if repo_connect is mail_jobs.ensure_table:
            repo_connect(database)
        else:
            c = repo_connect(database)
            c.close()

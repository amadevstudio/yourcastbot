# -*- coding: utf-8 -*-
"""Every user has a tariff row; a user who never had one is "no tariff".

A user without a user_tariff_cs row (registered before the tariff system, or
created by SQLighter.get_user_by_tg's fallback) was in neither of
get_uccs_by_channel's two lists: not "paid", not "without a tariff". Their
channels were polled and skipped, the feed never fetched, nothing ever sent
(653 users, 1116 channels on 2026-10-09).

The row is the one the product writes when a plan is switched off
(subscribeUserToTariffByUid: tariff_id 0, balance 0, time_left 0,
notify_count 0). Deploy git-pulls and restarts, it does not run migrations:
the supervisor heals at start, like hot_indexes. Idempotent and cheap (one
anti-join); a user who has a row, whatever it says, is never touched, except
a row with no plan and days or deliveries on it: "Disable" kept the days
(65 rows on 2026-11-08, "no plan, 14 days left" for good: the tick never counts
tariff 0 down, and a switch charged a price difference for those days). Its
days and deliveries go, its balance stays.
"""
from __future__ import annotations

import sqlite3

from db.connection import connect_sqlite
from db import payments
from lib.tools.logger import logger


def ensure_tariff_rows(database=None) -> int:
    """Give every user without a tariff row the "no tariff" row; returns how many."""
    if database is None:
        from config import db_path as database
    connection = connect_sqlite(database)
    try:
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
        if not {"users", "user_tariff_cs"} <= tables:
            return 0
        cursor = connection.execute(
            "INSERT INTO user_tariff_cs (uid, tariff_id, balance, notify_count, time_left) "
            "SELECT u.id, 0, 0, 0, 0 FROM users u "
            "WHERE NOT EXISTS (SELECT 1 FROM user_tariff_cs ut WHERE ut.uid = u.id)")
        given = cursor.rowcount or 0
        cleared = connection.execute(
            "UPDATE user_tariff_cs SET time_left = 0, notify_count = 0 "
            "WHERE COALESCE(tariff_id, 0) = 0 AND (COALESCE(time_left, 0) != 0 OR COALESCE(notify_count, 0) != 0)"
        ).rowcount or 0
        connection.commit()
    finally:
        connection.close()
    if given:
        logger.log("Users without a tariff row got 'no tariff':", given)
    if cleared:
        logger.log("Rows with no plan lost their days and deliveries:", cleared)
    return given


def running_plan_level(chat_id, database=None) -> int:
    """The level of the plan this Telegram chat has time left on, 0 without one
    (whatever its notify_count: that counts automatic deliveries only)."""
    if database is None:
        from config import db_path as database
    connection = connect_sqlite(database)
    try:
        return _running_plan_level(connection, chat_id)
    finally:
        connection.close()


def _running_plan_level(connection, chat_id):
    row = connection.execute(
        "SELECT t.level FROM user_tariff_cs ut JOIN users u ON u.id = ut.uid "
        "JOIN tariffs t ON t.id = ut.tariff_id "
        "WHERE u.telegramId = ? AND ut.tariff_id > 0 AND ut.time_left > 0",
        (int(chat_id),)).fetchone()
    return int(row[0]) if row else 0


def running_plan(chat_id, database=None) -> tuple:
    """(level, price in cents) of the plan this Telegram chat has time left on, (0, 0) without one."""
    if database is None:
        from config import db_path as database
    connection = connect_sqlite(database)
    try:
        row = connection.execute(
            "SELECT t.level, t.price FROM user_tariff_cs ut JOIN users u ON u.id = ut.uid "
            "JOIN tariffs t ON t.id = ut.tariff_id "
            "WHERE u.telegramId = ? AND ut.tariff_id > 0 AND ut.time_left > 0",
            (int(chat_id),)).fetchone()
    except sqlite3.OperationalError:  # a tariffs table without prices: tests' databases
        row = connection.execute(
            "SELECT t.level, 0 FROM user_tariff_cs ut JOIN users u ON u.id = ut.uid "
            "JOIN tariffs t ON t.id = ut.tariff_id "
            "WHERE u.telegramId = ? AND ut.tariff_id > 0 AND ut.time_left > 0",
            (int(chat_id),)).fetchone()
    finally:
        connection.close()
    return (int(row[0]), int(row[1] or 0)) if row else (0, 0)


def running_plan_price(chat_id, database=None) -> int:
    """The price in cents of the plan this Telegram chat has time left on, 0 without one (or a tariffs
    table without prices: tests' databases)."""
    if database is None:
        from config import db_path as database
    connection = connect_sqlite(database)
    try:
        row = connection.execute(
            "SELECT t.price FROM user_tariff_cs ut JOIN users u ON u.id = ut.uid "
            "JOIN tariffs t ON t.id = ut.tariff_id "
            "WHERE u.telegramId = ? AND ut.tariff_id > 0 AND ut.time_left > 0",
            (int(chat_id),)).fetchone()
        return int(row[0] or 0) if row else 0
    except sqlite3.OperationalError:
        return 0
    finally:
        connection.close()


# Patreon credits wrote no payment_history row before db/patreon.credit_month (2026-10-24); since then a
# month's credit is a row like any payment (a pledge of nothing is 'credited', not 'paid')
PATREON_ROWS_SINCE = '2026-10-24'


def paid_for_days(chat_id, database=None) -> bool:
    """A payment for a plan of this chat ever went through (ever_paid: at least the cheapest plan's
    price), or a Patreon replenishment from before Patreon wrote payment rows. Days without it (the
    welcome trial, referral days) were never paid for."""
    if ever_paid(chat_id, database):
        return True
    if database is None:
        from config import db_path as database
    connection = connect_sqlite(database)
    try:
        return connection.execute(
            "SELECT 1 FROM payment_service_user_data p JOIN users u ON u.id = p.user_id "
            "WHERE u.telegramId = ? AND p.last_replenishment IS NOT NULL AND p.last_replenishment < ? LIMIT 1",
            (int(chat_id), PATREON_ROWS_SINCE)).fetchone() is not None
    except sqlite3.OperationalError:  # no Patreon table in this database
        return False
    finally:
        connection.close()


def ever_paid(chat_id, database=None) -> bool:
    """A payment for a plan of this Telegram chat went through, ever (payment_history keys users.id):
    at least the cheapest plan's price (payments.plan_payment_sql). A pack of episodes (db/click_packs.py)
    is a payment for clicks, not for a plan: it opens no paid plan's rights."""
    if database is None:
        from config import db_path as database
    connection = connect_sqlite(database)
    try:
        return _ever_paid(connection, chat_id)
    finally:
        connection.close()


def _ever_paid(connection, chat_id):
    return connection.execute(
        "SELECT 1 FROM payment_history p JOIN users u ON u.id = p.user_id "
        "WHERE u.telegramId = ? AND p.status = 'paid'" + payments.plan_payment_sql(connection) + " LIMIT 1",
        (int(chat_id),)).fetchone() is not None


def start_pending_trial(connection, chat_id, flag, mute_channel=None):
    """Claim the pending hours and grant Relay together. Return hours only to the caller that started it.

    `mute_channel`: a subscription whose files stop with the trial (the welcome show nobody chose)."""
    from db import plan_grants
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        key = '$.' + flag
        user = connection.execute(
            "SELECT id, json_extract(COALESCE(flags, '{}'), ?) FROM users WHERE telegramId = ?",
            (key, int(chat_id))).fetchone()
        if user is None or not user[1] or _running_plan_level(connection, chat_id):
            return None  # a running plan keeps the trial for later
        uid, hours = user
        claimed = connection.execute("UPDATE users SET flags = json_remove(flags, ?) WHERE id = ?", (key, uid))
        if not claimed.rowcount:
            return None
        if _ever_paid(connection, chat_id):
            return None  # a past payer loses the pending offer
        relay = connection.execute("SELECT id, notify_count FROM tariffs ORDER BY level DESC LIMIT 1").fetchone()
        if not relay or not relay[0]:
            raise RuntimeError("Missing trial tariff")
        hours = int(hours)
        plan_grants.end(connection.execute, uid, 'replaced')
        if connection.execute("SELECT 1 FROM user_tariff_cs WHERE uid = ?", (uid,)).fetchone():
            written = connection.execute(
                "UPDATE user_tariff_cs SET tariff_id = ?, time_left = ?, notify_count = ? WHERE uid = ?",
                (relay[0], hours, relay[1], uid))
        else:
            written = connection.execute(
                "INSERT INTO user_tariff_cs (uid, tariff_id, balance, time_left, notify_count) VALUES (?, ?, 0, ?, ?)",
                (uid, relay[0], hours, relay[1]))
        if not written.rowcount:
            raise RuntimeError("Trial plan write was ignored")
        if mute_channel is not None:
            connection.execute("UPDATE user_channel_cs SET notify = 0 WHERE user_telegram_id = ? AND channel_id = ?",
                               (int(chat_id), int(mute_channel)))
        return hours

# -*- coding: utf-8 -*-
"""The hourly tariff clock's SQL: who renews, who ends, renew, count down.

One tick is one transaction (`tick`): the lists, the renewal, the hour taken
and the hour's mark are written together or not at all. Before, four
transactions: a failure between the renewal and the countdown charged a
period and took no hour, and a payment between the lists and the renewal was
charged without its notice. The mark (`bot_runtime_kv` TICK_KEY, the UTC hour)
is read in the same transaction, so an hour is ticked once whoever asks: a
restart or a retry in the hour takes no second hour.

Every function takes `execute` (a connection's or a cursor's), so SQLighter's
methods and the tick share one statement each.
"""
import sqlite3

from db import plan_grants
from db.connection import connect_sqlite

TICK_KEY = "tariff_tick_hour"

RENEWABLE_SQL = """
    SELECT utc.balance, u.telegramId, u.lang,
        t.price as tprice, t.level AS tlevel, t.notify_count as tnc
    FROM user_tariff_cs utc
    INNER JOIN tariffs t ON t.id = utc.tariff_id
    INNER JOIN users u ON u.id = utc.uid
    WHERE utc.balance >= t.price AND utc.time_left <= 1
        AND u.deleted_at IS NULL
        -- a grant's plan is never renewed from money (db/plan_grants.py)
        AND %s
    ORDER BY u.lang
""" % (plan_grants.NOT_HELD_SQL % 'u.id')

ENDING_SQL = """
    SELECT utc.balance, u.telegramId, u.lang,
        t.id as tid, t.price as tprice, t.level AS tlevel,
        t.notify_count as tnc
    FROM user_tariff_cs utc
    INNER JOIN tariffs t ON t.id = utc.tariff_id
    INNER JOIN users u ON u.id = utc.uid
    WHERE utc.balance < t.price AND utc.time_left = 1
        AND u.deleted_at IS NULL
        -- a grant ends by its check, which says so (app/jobs/plan_grants.py)
        AND %s
    ORDER BY u.lang
""" % (plan_grants.NOT_HELD_SQL % 'u.id')

# Помеченного удалённым не продлеваем: списывать с баланса за выпуски, которые ему всё
# равно не отправляются, нельзя. Тот же фильтр стоит в RENEWABLE_SQL, и условия обязаны
# совпадать, иначе деньги списываются, а уведомление о списании не уходит.
# Продлеваем на последнем часе (time_left <= 1), до count_down: при time_left = 0 все
# проверки тарифа считают пользователя бесплатным, и до следующего тика он получал
# дайджест "без Relay" вместо выпуска.
PROLONG_SQL = """
    UPDATE user_tariff_cs
    SET time_left = time_left + ?,
        balance = balance - (
            SELECT price FROM tariffs
            WHERE tariffs.id = user_tariff_cs.tariff_id),
        notify_count = (
            SELECT notify_count FROM tariffs
            WHERE tariffs.id = user_tariff_cs.tariff_id)
    WHERE balance >= (
        SELECT price FROM tariffs
        WHERE tariffs.id = user_tariff_cs.tariff_id
    ) AND time_left <= 1
        AND NOT EXISTS (
            SELECT 1 FROM users u
            WHERE u.id = user_tariff_cs.uid
                AND u.deleted_at IS NOT NULL)
        -- as RENEWABLE_SQL: never a grant's plan
        AND %s
""" % (plan_grants.NOT_HELD_SQL % 'user_tariff_cs.uid')

# Подписка помеченного удалённым заморожена: он ничего не получает, поэтому его дни не
# должны сгорать. Когда он вернётся, отсчёт продолжится с того же места.
COUNT_DOWN_SQL = """
    UPDATE user_tariff_cs
    SET time_left = time_left - 1
    WHERE time_left > 0 AND tariff_id != 0
        AND NOT EXISTS (SELECT 1 FROM users u
            WHERE u.id = user_tariff_cs.uid
                AND u.deleted_at IS NOT NULL)
"""


def renewable(execute):
    return execute(RENEWABLE_SQL).fetchall()


def ending(execute):
    return execute(ENDING_SQL).fetchall()


def prolong(execute, period):
    return execute(PROLONG_SQL, (str(period),)).rowcount


def count_down(execute):
    return execute(COUNT_DOWN_SQL).rowcount


def last_hour(database):
    """The UTC hour the last tick took, None before the first marked one."""
    conn = connect_sqlite(database)
    try:
        return conn.execute(
            "SELECT value FROM bot_runtime_kv WHERE key = ?", (TICK_KEY,)).fetchone()[0]
    except (sqlite3.OperationalError, TypeError):
        return None
    finally:
        conn.close()


def tick(database, period, hour=None):
    """(renewed, ending) of this tick, or None when `hour` was ticked already.

    Both lists are read before the update, in its transaction. Without `hour`
    nothing is marked (tests that tick hour after hour).
    """
    conn = connect_sqlite(database)
    conn.row_factory = sqlite3.Row
    conn.isolation_level = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            plan_grants.ensure_table(conn)
            if hour is not None:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS bot_runtime_kv "
                    "(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
                row = conn.execute(
                    "SELECT value FROM bot_runtime_kv WHERE key = ?", (TICK_KEY,)).fetchone()
                if row is not None and row[0] == hour:
                    conn.execute("ROLLBACK")
                    return None
            renewed = renewable(conn.execute)
            ends = ending(conn.execute)
            # rowcount не сверяем со списком: если пользователя нет, число не совпадёт
            prolong(conn.execute, period)
            count_down(conn.execute)
            if hour is not None:
                conn.execute(
                    "INSERT INTO bot_runtime_kv (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (TICK_KEY, hour))
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        return renewed, ends
    finally:
        conn.close()

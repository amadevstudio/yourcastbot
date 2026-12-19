# -*- coding: utf-8 -*-
"""A tariff row is written from what was read only while it is still that.

The change-plan page and the referral award read the row, computed the new one
and wrote it with absolute values. A Stars payment, a refund or the tick in
between was overwritten: money credited was lost, a refund's debt erased.
`subscribeUserToTariffByUid(expected=...)` is a compare-and-swap, with the grant's
end and the bundles' settlement in the same transaction.

Temp DB only. Run: python db/test_tariff_write.py
"""
import os
import sqlite3
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from db import plan_grants  # noqa: E402
from db.sqliteAdapter import SQLighter, TARIFF_NO_ROW, tariff_state  # noqa: E402

CHAT = 7001
FRESH = 7002


def _assert_eq(got, expected, label):
    if got != expected:
        raise AssertionError("%s: expected %r, got %r" % (label, expected, got))
    print("ok  %s = %r" % (label, got))


def _db():
    path = os.path.join(tempfile.mkdtemp(prefix="yourcast_tariff_write_"), "t.db")
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegramId INTEGER NOT NULL UNIQUE, lang TEXT, deleted_at TEXT);
        CREATE TABLE tariffs (id INTEGER PRIMARY KEY, level INTEGER, price INTEGER,
            notify_count INTEGER);
        CREATE TABLE user_tariff_cs (id INTEGER PRIMARY KEY, uid INTEGER NOT NULL,
            tariff_id INTEGER NOT NULL, balance INTEGER, notify_count INTEGER, time_left INTEGER);
        CREATE TABLE payment_history (user_id INTEGER, amount INTEGER, charged INTEGER,
            status TEXT, datetime TEXT);
        INSERT INTO tariffs VALUES (1, 1, 100, 10), (3, 3, 500, -1);
    """)
    conn.execute("INSERT INTO users (telegramId) VALUES (?)", (CHAT,))
    conn.execute("INSERT INTO users (telegramId) VALUES (?)", (FRESH,))
    conn.execute("INSERT INTO user_tariff_cs (uid, tariff_id, balance, notify_count, time_left) "
                 "VALUES (1, 3, 1000, -1, 200)")
    conn.execute("INSERT INTO payment_history (user_id, amount, charged, status, datetime) "
                 "VALUES (1, 6000, 4500, 'paid', '2026-12-01 10:00:00')")
    conn.commit()
    conn.close()
    return path, SQLighter(path)


def _row(db, uid=1):
    return db.connection.execute(
        "SELECT tariff_id, balance, time_left FROM user_tariff_cs WHERE uid = ?", (uid,)).fetchone()


def _credit(path, cents):
    """A payment from another process, between the read and the write."""
    conn = sqlite3.connect(path)
    conn.execute("UPDATE user_tariff_cs SET balance = balance + ? WHERE uid = 1", (cents,))
    conn.commit()
    conn.close()


def main():
    path, db = _db()
    try:
        seen = tariff_state(db.getUserSubscriptionByTg(CHAT))
        _assert_eq(seen, (3, 1000, 200), "the state is plan, balance, days")
        _credit(path, 500)
        ok = db.subscribeUserToTariffByTg(CHAT, 1, 1000 + 50, 200, 10, expected=seen,
                                         settle=[(1, 375)])
        _assert_eq(ok, False, "a payment in between: nothing written")
        _assert_eq(tuple(_row(db)), (3, 1500, 200), "the payment stays")
        bundle = db.connection.execute("SELECT bundle_back FROM payment_history").fetchone()[0]
        _assert_eq(bundle, None, "the bundle is not settled by a switch that did not happen")

        seen = tariff_state(db.getUserSubscriptionByTg(CHAT))
        ok = db.subscribeUserToTariffByTg(CHAT, 1, 1500 - 375, 200, 10, expected=seen,
                                         settle=[(1, 375)])
        _assert_eq(ok, True, "the row as read: written")
        _assert_eq(tuple(_row(db)), (1, 1125, 200), "the switch")
        bundle = db.connection.execute("SELECT bundle_back FROM payment_history").fetchone()[0]
        _assert_eq(bundle, 375, "and its settlement, together")

        _assert_eq(db.subscribeUserToTariffByTg(CHAT, 3, 0, 0, 0), True,
                   "no expectation: written as before")

        # a grant ends with the write, or not at all
        plan_grants.ensure_table(db.connection)
        db.connection.execute(
            "INSERT INTO plan_grants (user_id, kind, tariff_id, prev_tariff_id, started_at, "
            "period_started_at) VALUES (1, 'channels', 1, 0, 0, 0)")
        db.connection.execute("UPDATE user_tariff_cs SET tariff_id = 1, time_left = 168 WHERE uid = 1")
        db.connection.commit()
        seen = tariff_state(db.getUserSubscriptionByTg(CHAT))
        _credit(path, 1)
        _assert_eq(db.subscribeUserToTariffByTg(CHAT, 3, 0, 720, -1, expected=seen,
                                               end_grant='purchase'), False, "stale: refused")
        running = db.connection.execute(
            "SELECT COUNT(*) FROM plan_grants WHERE ended_at IS NULL").fetchone()[0]
        _assert_eq(running, 1, "the grant still holds")
        seen = tariff_state(db.getUserSubscriptionByTg(CHAT))
        _assert_eq(db.subscribeUserToTariffByTg(CHAT, 3, 0, 720, -1, expected=seen,
                                               end_grant='purchase'), True, "fresh: written")
        reason = db.connection.execute("SELECT end_reason FROM plan_grants").fetchone()[0]
        _assert_eq(reason, 'purchase', "the grant ended for the purchase, in the same write")

        # no row yet: the expectation is that there is none
        _assert_eq(tariff_state(db.getUserSubscriptionByTg(FRESH)), TARIFF_NO_ROW, "no row")
        db.connection.execute("INSERT INTO user_tariff_cs (uid, tariff_id, balance, notify_count, "
                              "time_left) VALUES (2, 3, 0, -1, 48)")
        db.connection.commit()
        _assert_eq(db.subscribeUserToTariffByTg(FRESH, 3, 0, 336, -1, expected=TARIFF_NO_ROW),
                   False, "a row made in between is not overwritten")
        _assert_eq(tuple(_row(db, 2)), (3, 0, 48), "it stays")
    finally:
        db.close()
    test_offer_spent_once()
    print("all tariff write checks passed")


def test_offer_spent_once():
    """Two invoices of a one-time offer paid through a webhook (each checked before the other was
    credited): the second is a top-up of what was paid, read under the credit's own lock. Stars
    credit as sold (app/service/payment/test_stars_invoice.py winback_offer)."""
    path = os.path.join(tempfile.mkdtemp(prefix="yourcast_offer_once_"), "o.db")
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, telegramId INTEGER NOT NULL UNIQUE,
            lang TEXT, deleted_at TEXT, flags TEXT);
        CREATE TABLE tariffs (id INTEGER PRIMARY KEY, level INTEGER, price INTEGER, notify_count INTEGER);
        CREATE TABLE user_tariff_cs (id INTEGER PRIMARY KEY, uid INTEGER NOT NULL, tariff_id INTEGER NOT NULL,
            balance INTEGER, notify_count INTEGER, time_left INTEGER);
        CREATE TABLE payment_history (user_id integer NOT NULL, service_type text NOT NULL,
            invoice_id text, invoice_hash text, status text, amount integer, datetime text,
            PRIMARY KEY (user_id, service_type, invoice_id));
        INSERT INTO tariffs VALUES (3, 3, 500, -1);
        INSERT INTO users (telegramId) VALUES (7101);
        INSERT INTO user_tariff_cs (uid, tariff_id, balance, notify_count, time_left) VALUES (1, 0, 0, 0, 0);
    """)
    conn.commit()
    conn.close()
    db = SQLighter(path)
    try:
        import datetime
        offer = dict(planId=3, planPrice=500, chargedCents=350, userFlag='winback_offer_used',
                     offerOnce=True)  # a webhook's credit (scripts/payment/credit.py)
        user = db.get_user_by_tg(7101)
        db.applyPaymentReplenishmentOnce(user, 'telegramStars', 'a', datetime.datetime.now(), 500, 720,
                                         status='paid', **offer)
        row = db.connection.execute("SELECT tariff_id, balance, time_left FROM user_tariff_cs").fetchone()
        _assert_eq(tuple(row), (3, 0, 720), "the first invoice: Relay's month for $3.50")
        db.applyPaymentReplenishmentOnce(db.get_user_by_tg(7101), 'telegramStars', 'b',
                                         datetime.datetime.now(), 500, 720, status='paid', **offer)
        row = db.connection.execute("SELECT balance FROM user_tariff_cs").fetchone()
        _assert_eq(row[0], 350, "the second: what was paid, not a second $5 month")
        amounts = [tuple(r) for r in db.connection.execute(
            "SELECT invoice_id, amount, charged FROM payment_history ORDER BY invoice_id")]
        _assert_eq(amounts, [('a', 500, 350), ('b', 350, 350)], "its row credits what was charged")
    finally:
        db.close()


if __name__ == "__main__":
    main()

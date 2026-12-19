# -*- coding: utf-8 -*-
"""What a plan's money brings a chat (db/payments.brought_share), and the AI budget built on it
(app/service/ai/quota.budget): a discounted bundle or offer, or an affiliate's commission, lowers the
budget, so no plan costs more in AI than it brings.

Run: python db/test_brought_share.py
"""
import os
import sqlite3
import sys
import tempfile
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

NOW = time.mktime((2026, 12, 12, 12, 0, 0, 0, 0, -1))


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  " + label)


def _db():
    path = os.path.join(tempfile.mkdtemp(), 'share.db')
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, telegramId INTEGER UNIQUE, flags TEXT, created_at TEXT);
        CREATE TABLE payment_history (user_id INTEGER, service_type TEXT, invoice_id TEXT, status TEXT,
            amount INTEGER, datetime TEXT, charged INTEGER);
    """)
    c.executemany("INSERT INTO users VALUES (?,?,?,?)", [
        (1, 101, None, '2026-01-01 00:00:00'),
        (2, 102, None, '2026-01-01 00:00:00'),
        (3, 103, '{"source":"affiliate"}', '2026-11-20 00:00:00'),
        (4, 104, '{"source":"affiliate"}', '2025-06-01 00:00:00'),
        (5, 105, None, '2026-01-01 00:00:00'),
    ])
    c.executemany("INSERT INTO payment_history VALUES (?,?,?,?,?,?,?)", [
        (1, 'telegramStars', 'a', 'paid', 500, '2026-12-01 10:00:00', 500),
        # Relay's 12 months at 25% off: $60 credited, $45 charged
        (2, 'telegramStars', 'b', 'paid', 6000, '2026-11-01 10:00:00', 4500),
        (2, 'telegramStars', 'c', 'refunded', 500, '2026-11-02 10:00:00', 100),
        (3, 'telegramStars', 'd', 'paid', 500, '2026-11-25 10:00:00', 500),
        # the win-back's month at 30% off, more than a year ago: no longer read
        (5, 'telegramStars', 'e', 'paid', 500, '2025-10-01 10:00:00', 350),
        (5, 'telegramStarsPack', 'f', 'paid', 65, '2026-12-01 10:00:00', 65),
        (5, 'cryptoBot', 'g', 'paid', 100, '2026-12-02 10:00:00', None),
    ])
    c.commit()
    c.close()
    return path


def main():
    from db import payments
    path = _db()
    share = lambda tg: payments.brought_share(tg, path, NOW)
    _assert(share(101) == 1.0, "a payment at full price brings all of it")
    _assert(abs(share(102) - 0.75) < 1e-9, "a bundle at 25% off brings 75% (a refunded row is not read)")
    _assert(abs(share(103) - 0.7) < 1e-9, "an affiliate's chat in its first year: Telegram keeps 30% for it")
    _assert(share(104) == 1.0, "the affiliate's months are over")
    _assert(share(105) == 1.0, "a discount older than a year and a pack of episodes do not count; NULL charged is the amount")
    _assert(share(999) == 1.0, "an unknown chat: the price")
    _assert(payments.brought_share(101, ':memory:', NOW) == 1.0, "a database without the tables: the price")

    import config
    from app.service.ai import quota
    from app.service.plan import entitlements
    from db import usage
    rights = entitlements.for_plan(3, paid=True, price=500)
    real_of, real_spent = entitlements.of, usage.ai_spent_since
    entitlements.of = lambda chat_id, database=None: rights
    usage.ai_spent_since = lambda chat_id, since, database=None: 0.0
    try:
        full = quota.budget(101, NOW, path)
        bundle = quota.budget(102, NOW, path)
    finally:
        entitlements.of, usage.ai_spent_since = real_of, real_spent
    base = 5.0 * config.payout_share['telegramStars'] * config.ai_budget_share
    _assert(abs(full.limit - base) < 1e-9, "the budget of a full price: the price's share, as before")
    _assert(abs(bundle.limit - base * 0.75) < 1e-9 and bundle.limit < 5.0 * 0.75 * config.payout_share['telegramStars'],
            "the budget of a discounted bundle stays under what it brings")
    test_busy_database_is_no_full_share(path)
    print("all brought share checks passed")


def test_busy_database_is_no_full_share(path):
    """1.0 is the most a budget gives: only a database without the tables reads as it."""
    import sqlite3
    from db import connection as connection_module, payments

    class Busy:
        def execute(self, *args):
            raise sqlite3.OperationalError("database is locked")

        def close(self):
            pass

    real = connection_module.connect_sqlite
    connection_module.connect_sqlite = lambda database, *a, **kw: Busy()
    try:
        payments.brought_share(101, path, NOW)
        raised = False
    except sqlite3.OperationalError:
        raised = True
    finally:
        connection_module.connect_sqlite = real
    _assert(raised, "a busy database is an error, not the full budget")


if __name__ == "__main__":
    main()

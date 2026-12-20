# -*- coding: utf-8 -*-
"""payment_history.charged: what the payer was charged, beside `amount`, the
balance the payment credited.

A Stars bundle of prepaid months or an offer credits the full price and charges
less (app/service/payment/offers.py): revenue is the charge, the balance is
what the tick renews from. NULL is "the same as amount": rows from before the
column, CryptoBot, Robokassa, Patreon. Payments are rare, so the column is made
when a payment is written (deploy does not run db/migrations), and readers ask
whether it is there.

payment_history.bundle_back: the cents of a bundle's discount taken back when its
plan was left before its months were used (offers.bundle_discount_back), NULL
while it was not; a refund of the bundle takes the rest (db/stars_refund.py).
Lock: python app/service/payment/test_stars_invoice.py, python app/admin_web/test_economics.py.
"""
import sqlite3


def has_column(connection, name) -> bool:
    return any(row[1] == name for row in connection.execute("PRAGMA table_info(payment_history)"))


def has_charged(connection) -> bool:
    return has_column(connection, 'charged')


def _ensure_column(connection, name) -> None:
    """Outside a transaction: the ALTER commits."""
    if has_column(connection, name):
        return
    try:
        connection.execute("ALTER TABLE payment_history ADD COLUMN %s INTEGER" % name)
        connection.commit()
    except sqlite3.OperationalError as e:
        if "duplicate column" not in str(e).lower():
            raise


def ensure_charged_column(connection) -> None:
    _ensure_column(connection, 'charged')


def ensure_bundle_back_column(connection) -> None:
    _ensure_column(connection, 'bundle_back')


PACK_SERVICE_TYPE = 'telegramStarsPack'  # db/click_packs.SERVICE_TYPE
AI_ONCE_SERVICE_TYPE = 'telegramStarsAi'  # db/ai_once.SERVICE_TYPE
# payments that buy something other than a plan: they open no plan's rights
NOT_PLAN_SERVICE_TYPES = (PACK_SERVICE_TYPE, AI_ONCE_SERVICE_TYPE)


def not_pack_sql(connection, alias='p') -> str:
    """" AND <alias> is no pack of episodes and no episode's AI" (db/click_packs.py, db/ai_once.py:
    payments for clicks or one episode, not for a plan), for the readers that ask whether a plan was
    paid for; '' for a payment_history without service_type (the minimal tables of tests: production's
    has it in its key)."""
    if not has_column(connection, 'service_type'):
        return ""
    return " AND COALESCE(%s.service_type, '') NOT IN (%s)" % (  # NULL-safe
        alias, ', '.join("'%s'" % service for service in NOT_PLAN_SERVICE_TYPES))


def cheapest_plan_cents(connection) -> int:
    """The lowest price of a plan on sale, in cents; 1 for a database without prices (tests)."""
    try:
        row = connection.execute("SELECT MIN(price) FROM tariffs WHERE price > 0").fetchone()
    except sqlite3.OperationalError:
        return 1
    return int(row[0]) if row and row[0] else 1


def plan_payment_sql(connection, alias='p') -> str:
    """" AND <alias> paid for a plan": no pack of episodes, and charged at least the cheapest plan's
    price (CryptoBot took $0.01 and that cent opened the welcome Relay's paid rights: its AI budget,
    better models, half the trial's days back on a downgrade, the inviter's award; audit 2026-12-18).
    The readers that ask whether a plan was paid for use it with `status = 'paid'`."""
    if not has_column(connection, 'amount'):
        return not_pack_sql(connection, alias)  # the minimal tables of tests
    charge = "COALESCE(%s.charged, %s.amount)" % (alias, alias) if has_charged(connection) else "%s.amount" % alias
    return not_pack_sql(connection, alias) + " AND %s >= %d" % (charge, cheapest_plan_cents(connection))


BROUGHT_DAYS = 365


def brought_share(chat_id, database=None, now=None) -> float:
    """What a plan's money brings this chat, per cent of its price (1.0: all of it), for the AI budget
    (app/service/ai/quota.budget): the owner's rule is that no plan costs more in AI than it brings.

    - A bundle of months or an offer credits the full price and charges less: the share of what the
      chat's plan payments of the last year credited that was charged (a pack of episodes buys no plan).
    - A chat that came by a Telegram affiliate's link (users.flags `source` 'affiliate') in the last
      `config.affiliate_months`: Telegram pays the affiliate `config.affiliate_commission` of its Stars.
    """
    import json
    import time
    import config
    if database is None:
        database = config.db_path
    now = time.time() if now is None else now
    since = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now - BROUGHT_DAYS * 86400))
    from db.connection import connect_sqlite
    connection = connect_sqlite(database)
    try:
        user = connection.execute("SELECT id, flags, created_at FROM users WHERE telegramId = ?",
                                  (int(chat_id),)).fetchone()
        if user is None:
            return 1.0
        share = 1.0
        row = connection.execute(
            "SELECT SUM(%s), SUM(p.amount) FROM payment_history p WHERE p.user_id = ? AND p.status = 'paid' "
            "AND p.amount > 0 AND p.datetime >= ?%s" % (revenue_sql(connection), not_pack_sql(connection)),
            (user[0], since)).fetchone()
        if row and row[1]:
            share = min(1.0, max(0.0, (row[0] or 0) / float(row[1])))
        try:
            source = (json.loads(user[1] or '{}') or {}).get('source')
        except ValueError:
            source = None
        affiliate_since = time.strftime('%Y-%m-%d %H:%M:%S',
                                        time.localtime(now - config.affiliate_months * 30.5 * 86400))
        if source == 'affiliate' and (user[2] or '') >= affiliate_since:
            share *= 1.0 - config.affiliate_commission
        return share
    except sqlite3.OperationalError as e:
        if 'no such' in str(e):  # a minimal database without these tables or columns
            return 1.0
        raise  # 1.0 is the most a budget gives: a busy database is no reason for it
    finally:
        connection.close()


def revenue_sql(connection, alias='p') -> str:
    """The cents a payment row brought in, for a query over payment_history `alias`."""
    if has_charged(connection):
        return "COALESCE(%s.charged, %s.amount)" % (alias, alias)
    return "%s.amount" % alias

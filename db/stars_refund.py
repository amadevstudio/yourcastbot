# -*- coding: utf-8 -*-
"""A Stars payment taken back: by the bot (refundStarPayment) or by the buyer's
chargeback at Apple, Google or their bank, which Telegram deducts from the
bot's balance (Bot API, StarTransaction).

The payment's row turns `refunded` (not `paid`: revenue, payers, "ever paid"
and the paid AI models stop counting it) and what it credited leaves the
balance, less what already left it: a bundle's discount taken back when its
plan was left (`payment_history.bundle_back`, app/service/payment/offers.py). Money still on the balance pays it back; money the tick already
turned into days does not exist any more, so the plan gives back the hours it
bought at the running plan's price, as many as the debt needs and the plan
has. What the hours do not cover stays as a balance below zero: the next
payment pays it first, and the tick does not renew a plan the balance does not
cover. A plan left with no hours is off at once (time_left 0 reads as "no
plan" everywhere; the tick's plan-off notice does not come, the refund notice
says it).

Once per payment: the row's status is checked and changed in one transaction,
so the service message and the daily check of the bot's transactions can both
see the same refund. The inviter's referral days stay. A grant's days (db/plan_grants.py) were
never bought: a refund takes none of them. A pack of episodes (db/click_packs.py) credited no
balance: its refund turns the row `refunded` and nothing else, and the pack's episodes not used go
with it (click_packs counts only packs still paid; the used ones were delivered). One episode's AI
(db/ai_once.py) is the same: the row turns `refunded`, and with it the right to that episode's AI.
Lock: python app/service/payment/test_stars_refund.py
"""
from config import db_path, tariff_period
from db import payments, plan_grants
from db.connection import connect_sqlite

STARS_SERVICE_TYPE = 'telegramStars'  # starsPaymentModule.STARS_SERVICE_TYPE (no telebot here)
PACK_SERVICE_TYPE = 'telegramStarsPack'  # db/click_packs.SERVICE_TYPE
AI_ONCE_SERVICE_TYPE = 'telegramStarsAi'  # db/ai_once.SERVICE_TYPE
SERVICE_TYPES = (STARS_SERVICE_TYPE, PACK_SERVICE_TYPE, AI_ONCE_SERVICE_TYPE)
_IN = ', '.join('?' for _ in SERVICE_TYPES)
REFUNDED = 'refunded'
SUBSCRIPTION_FLAGS = (  # stars_subscription.FLAGS (no app.service import here)
    'stars_sub_until', 'stars_sub_charge', 'stars_sub_nonce', 'stars_sub_plan', 'stars_sub_cents')


def _clear_subscription_flags(execute, user_id: int, charge_id: str, invoice_hash: str | None) -> None:
    if not any(row[1] == 'flags' for row in execute("PRAGMA table_info(users)")):
        return
    row = execute(
        "SELECT json_extract(COALESCE(flags, '{}'), '$.stars_sub_charge'), "
        "json_extract(COALESCE(flags, '{}'), '$.stars_sub_nonce') "
        "FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        return
    sub_charge, sub_nonce = row[0], row[1]
    is_first = sub_charge is not None and str(sub_charge) == charge_id
    is_renewal = bool(sub_nonce) and str(invoice_hash or '').startswith(str(sub_nonce) + ':')
    if is_first or is_renewal:
        execute(
            "UPDATE users SET flags = json_remove(flags, %s) WHERE id = ?"
            % ", ".join("'$.%s'" % key for key in SUBSCRIPTION_FLAGS), (user_id,))


def apply_refund(charge_id, database=None, period=tariff_period):
    """The payment with this Telegram charge id is taken back. None when there
    is no such paid Stars payment (unknown, or taken back before); else a dict:
    user_id, amount (cents off the balance), hours (taken off the plan),
    time_left, balance (after), tariff_id; and pack (the episodes of a pack, 0 for
    any other payment: a pack's refund takes nothing off the balance or the plan), ai_once
    (True for one episode's AI: nothing off the balance or the plan either)."""
    connection = connect_sqlite(db_path if database is None else database)
    try:
        connection.execute("BEGIN IMMEDIATE")
        back = "COALESCE(bundle_back, 0)" if payments.has_column(connection, 'bundle_back') else "0"
        payment = connection.execute(
            "SELECT user_id, amount - " + back + ", service_type, invoice_hash FROM payment_history "
            "WHERE service_type IN (" + _IN + ") AND invoice_id = ? AND status = 'paid'",
            SERVICE_TYPES + (str(charge_id),)).fetchone()
        if payment is None:
            connection.commit()
            return None
        user_id, amount, service_type, invoice_hash = (
            int(payment[0]), int(payment[1] or 0), payment[2], payment[3])
        connection.execute(
            "UPDATE payment_history SET status = ? WHERE service_type = ? AND invoice_id = ?",
            (REFUNDED, service_type, str(charge_id)))
        if service_type == PACK_SERVICE_TYPE:
            pack = connection.execute(
                "SELECT episodes FROM click_packs WHERE charge_id = ?", (str(charge_id),)).fetchone()
            connection.commit()
            return {'user_id': user_id, 'amount': 0, 'hours': 0, 'time_left': 0, 'balance': 0,
                    'tariff_id': 0, 'pack': int(pack[0]) if pack else 0, 'charged': amount}
        if service_type == AI_ONCE_SERVICE_TYPE:
            connection.commit()
            return {'user_id': user_id, 'amount': 0, 'hours': 0, 'time_left': 0, 'balance': 0,
                    'tariff_id': 0, 'pack': 0, 'ai_once': True, 'charged': amount}

        row = connection.execute(
            "SELECT utc.tariff_id, utc.balance, utc.time_left, t.price FROM user_tariff_cs utc "
            "LEFT JOIN tariffs t ON t.id = utc.tariff_id WHERE utc.uid = ?", (user_id,)).fetchone()
        if row is None:  # a payment always writes the row; nothing to take it from
            connection.commit()
            return {'user_id': user_id, 'amount': amount, 'hours': 0,
                    'time_left': 0, 'balance': 0, 'tariff_id': 0, 'pack': 0}
        tariff_id, balance, time_left = int(row[0] or 0), int(row[1] or 0) - amount, int(row[2] or 0)
        price = int(row[3] or 0)
        hours = 0
        if balance < 0 and tariff_id > 0 and price > 0 and time_left > 0 \
                and plan_grants.active(connection.execute, user_id) is None:
            hours = min(time_left, (-balance * period + price - 1) // price)
            balance = min(0, balance + hours * price // period)
            time_left -= hours
        connection.execute(
            "UPDATE user_tariff_cs SET balance = ?, time_left = ? WHERE uid = ?",
            (balance, time_left, user_id))
        _clear_subscription_flags(connection.execute, user_id, str(charge_id), invoice_hash)
        connection.commit()
        return {'user_id': user_id, 'amount': amount, 'hours': hours,
                'time_left': time_left, 'balance': balance, 'tariff_id': tariff_id, 'pack': 0}
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def paid_charge_ids(database=None) -> set:
    """Charge ids of the Stars payments (packs too) that still count as paid."""
    connection = connect_sqlite(db_path if database is None else database)
    try:
        return {str(row[0]) for row in connection.execute(
            "SELECT invoice_id FROM payment_history WHERE service_type IN (" + _IN + ") AND status = 'paid'",
            SERVICE_TYPES)}
    finally:
        connection.close()

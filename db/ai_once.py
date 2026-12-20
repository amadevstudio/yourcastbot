# -*- coding: utf-8 -*-
"""One episode's AI bought for Stars without a plan: its summary and its transcript
(app/service/ai/once.py; sales path 7(a), 2026-12-20).

Like a pack of episodes (db/click_packs.py) it is a payment, not a plan: its payment_history row
(service_type SERVICE_TYPE, status 'paid', amount = charged = its price in cents) is revenue, a payer
and a refundable charge, and the episode it bought is a row here keyed by the charge id, written in the
same transaction, once. It is never "paid for" a plan (payments.not_pack_sql leaves it out): it opens
no plan's AI hours, better models, half-days refund or referral award.

What it buys is the right to that episode's AI for that chat, not one request: `bought` is true while
the payment is paid (a refund takes it away), so a request that failed (the audio's host down) is tapped
again at no cost, and the summary and the transcript come from the same audio, as for a plan (ai.audio_paid).
Lock: python db/test_ai_once.py
"""
import datetime
import threading
import time

from config import db_path
from db import payments
from db.connection import connect_sqlite

SERVICE_TYPE = 'telegramStarsAi'

_ready = set()
_lock = threading.Lock()
SCHEMA = '''
CREATE TABLE IF NOT EXISTS ai_once (
    charge_id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, ref TEXT NOT NULL, at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ai_once_user ON ai_once(user_id, ref);
'''


def connect(database=None):
    database = db_path if database is None else database
    connection = connect_sqlite(database)
    with _lock:
        if database not in _ready or database == ':memory:':
            connection.executescript(SCHEMA)
            _ready.add(database)
    return connection


def credit(telegram_id, charge_id, ref, cents, invoice_hash='', now=None, database=None) -> bool:
    """The payment and the episode it bought, once per charge id. False: credited before, or no such
    user (nothing written)."""
    now = time.time() if now is None else now
    connection = connect(database)
    try:
        payments.ensure_charged_column(connection)  # outside the transaction: the ALTER commits
        connection.execute("BEGIN IMMEDIATE")
        user = connection.execute("SELECT id FROM users WHERE telegramId = ?", (int(telegram_id),)).fetchone()
        if user is None:
            connection.rollback()
            return False
        if connection.execute("SELECT 1 FROM payment_history WHERE service_type = ? AND invoice_id = ? LIMIT 1",
                              (SERVICE_TYPE, str(charge_id))).fetchone() is not None:
            connection.commit()
            return False  # credited before: the charge id is the payment's
        written = connection.execute(
            "INSERT OR IGNORE INTO payment_history "
            "(user_id, service_type, invoice_id, invoice_hash, status, amount, datetime, charged) "
            "VALUES (?, ?, ?, ?, 'paid', ?, ?, ?)",
            (int(user[0]), SERVICE_TYPE, str(charge_id), str(invoice_hash), int(cents),
             str(datetime.datetime.fromtimestamp(now)), int(cents))).rowcount
        if written:
            connection.execute("INSERT OR IGNORE INTO ai_once (charge_id, user_id, ref, at) VALUES (?, ?, ?, ?)",
                               (str(charge_id), int(telegram_id), str(ref), now))
        connection.commit()
        return bool(written)
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def bought(telegram_id, ref, database=None) -> bool:
    """Has this chat bought this episode's AI, with a payment that still counts?"""
    connection = connect(database)
    try:
        return connection.execute(
            "SELECT 1 FROM ai_once o JOIN payment_history p ON p.service_type = ? AND p.invoice_id = o.charge_id "
            "AND p.status = 'paid' WHERE o.user_id = ? AND o.ref = ? LIMIT 1",
            (SERVICE_TYPE, int(telegram_id), str(ref))).fetchone() is not None
    finally:
        connection.close()


def ref_of(charge_id, database=None) -> str | None:
    """The episode the payment of this charge bought, None when it bought none."""
    connection = connect(database)
    try:
        row = connection.execute("SELECT ref FROM ai_once WHERE charge_id = ?", (str(charge_id),)).fetchone()
        return str(row[0]) if row else None
    finally:
        connection.close()

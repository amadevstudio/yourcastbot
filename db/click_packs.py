# -*- coding: utf-8 -*-
"""Packs of episodes by click, sold for Stars at the free limit (app/service/record/free_limit.py).

A pack is a payment, not a plan: its row in payment_history (service_type SERVICE_TYPE, status
'paid', amount = charged = its price in cents) makes it revenue, a payer and a refundable charge
like any Stars payment, and its episodes are a row here keyed by the charge id, written in the same
transaction (once: the charge id is the payment's key). It is never "paid for" a plan
(tariff_rows.ever_paid leaves SERVICE_TYPE out): $0.65 must not open a paid plan's AI hours, the
better models, the half-days refund or a referral award.

The episodes do not expire and nothing counts them down: what is left is, for each pack still paid
(a refund turns the payment's status, and its episodes go), its episodes minus those used of it. A use
is a row per episode (ref = usage.episode_ref of the link) that names its pack, the oldest with an
episode left: what a refunded pack gave is never taken from the next one. It is written when its click is
queued, and counts
while it is fresh (USE_GRACE_SECONDS: between the row and the queue), waiting in the outbox, or
delivered within DELIVERED_WITHIN_SECONDS after it (usage_events 'rec'). A click that failed counts
for nothing: its episode comes back by itself, with no refund to forget or to do twice, and the same
episode fetched free a week later is the week's, not the pack's. The same episode again is free.
The ledger's cleanup keeps the deliveries of a pack's episodes (usage.prune): without them they would read
as failed and come back.
The free week does not count the episodes a pack pays for (free_limit asks counting_refs): a pack is
on top of the week.
Lock: python db/test_click_packs.py
"""
import collections
import sqlite3
import threading
import time

from config import db_path
from db import payments, usage
from db.connection import connect_sqlite

SERVICE_TYPE = payments.PACK_SERVICE_TYPE
USE_GRACE_SECONDS = 600
DELIVERED_WITHIN_SECONDS = 24 * 3600  # a pack's click delivered later than this was another click

_ready = set()
_lock = threading.Lock()
SCHEMA = '''
CREATE TABLE IF NOT EXISTS click_packs (
    charge_id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, episodes INTEGER NOT NULL, at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS click_pack_uses (
    user_id INTEGER NOT NULL, ref TEXT NOT NULL, at REAL NOT NULL, charge_id TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (user_id, ref)
);
'''


def _ensure_charge_column(connection) -> None:
    """click_pack_uses made before 2026-12-22 had no charge_id (and no rows: no pack was sold by then)."""
    if any(row[1] == 'charge_id' for row in connection.execute("PRAGMA table_info(click_pack_uses)")):
        return
    try:
        connection.execute("ALTER TABLE click_pack_uses ADD COLUMN charge_id TEXT NOT NULL DEFAULT ''")
        connection.commit()
    except sqlite3.OperationalError as e:  # another process was first
        if "duplicate column" not in str(e).lower():
            raise


def connect(database=None):
    database = db_path if database is None else database
    connection = connect_sqlite(database)
    with _lock:
        if database not in _ready or database == ':memory:':
            connection.executescript(SCHEMA)
            _ensure_charge_column(connection)
            usage.connect(database).close()  # usage_events, which the uses are read against
            _ready.add(database)
    return connection


def credit(telegram_id, charge_id, episodes, cents, invoice_hash='', now=None, database=None) -> bool:
    """The pack's payment and its episodes, once per charge id. False: credited before, or no such
    user (nothing written)."""
    now = time.time() if now is None else now
    connection = connect(database)
    try:
        return payments.credit_purchase(
            connection, SERVICE_TYPE, telegram_id, charge_id, cents, invoice_hash, now,
            lambda execute: execute(
                "INSERT INTO click_packs (charge_id, user_id, episodes, at) VALUES (?, ?, ?, ?)",
                (str(charge_id), int(telegram_id), int(episodes), now)))
    finally:
        connection.close()


def _paid_packs(connection, telegram_id) -> list:
    """[(charge id, episodes)] of the chat's packs whose payment still counts, the oldest first."""
    if connection.execute("SELECT 1 FROM click_packs WHERE user_id = ? LIMIT 1", (int(telegram_id),)).fetchone() is None:
        return []  # most chats: no pack, no join
    return [(row[0], int(row[1])) for row in connection.execute(
        "SELECT k.charge_id, k.episodes FROM click_packs k JOIN payment_history p "
        "ON p.service_type = ? AND p.invoice_id = k.charge_id AND p.status = 'paid' WHERE k.user_id = ? "
        "ORDER BY k.at, k.charge_id", (SERVICE_TYPE, int(telegram_id)))]


def _counting(connection, telegram_id, open_refs, now) -> dict:
    """{ref: its pack's charge id} of the uses that count: fresh, waiting, or delivered soon after the use."""
    counted = {}
    for ref, at, charge_id in connection.execute(
            "SELECT ref, at, charge_id FROM click_pack_uses WHERE user_id = ?", (int(telegram_id),)):
        if at > now - USE_GRACE_SECONDS or ref in open_refs or connection.execute(
                "SELECT 1 FROM usage_events WHERE user_id = ? AND kind = 'rec' AND ref = ? AND at >= ? AND at <= ? "
                "LIMIT 1", (usage.chat_key(telegram_id), ref, at, at + DELIVERED_WITHIN_SECONDS)).fetchone():
            counted[ref] = charge_id
    return counted


def _packs_left(connection, telegram_id, counted) -> list:
    """[(charge id, episodes left)] of the packs still paid that have one left, the oldest first."""
    used = collections.Counter(counted.values())
    return [(charge_id, episodes - used[charge_id])
            for charge_id, episodes in _paid_packs(connection, telegram_id) if episodes > used[charge_id]]


def _open_refs(open_links) -> set:
    return {usage.episode_ref(link) for link in open_links}


def left(telegram_id, open_links=(), now=None, database=None) -> int:
    """Episodes the chat's packs still have."""
    now = time.time() if now is None else now
    connection = connect(database)
    try:
        counted = _counting(connection, telegram_id, _open_refs(open_links), now)
        return sum(episodes for _charge_id, episodes in _packs_left(connection, telegram_id, counted))
    finally:
        connection.close()


def counting_refs(telegram_id, open_links=(), now=None, database=None) -> set:
    """The episodes the chat's packs pay for: the free window does not count them."""
    now = time.time() if now is None else now
    connection = connect(database)
    try:
        if connection.execute("SELECT 1 FROM click_pack_uses WHERE user_id = ? LIMIT 1",
                              (int(telegram_id),)).fetchone() is None:
            return set()
        return set(_counting(connection, telegram_id, _open_refs(open_links), now))
    finally:
        connection.close()


def use(telegram_id, link, open_links=(), now=None, database=None) -> bool:
    """This click goes on the chat's packs: True when it may be queued (an episode the pack already
    counts is free; else one episode is taken while one is left), False when there is none left.
    One transaction: two taps never take the last episode twice."""
    now = time.time() if now is None else now
    ref = usage.episode_ref(link)
    connection = connect(database)
    try:
        connection.execute("BEGIN IMMEDIATE")
        counted = _counting(connection, telegram_id, _open_refs(open_links), now)
        if ref in counted:
            connection.commit()
            return True
        packs = _packs_left(connection, telegram_id, counted)
        if not packs:
            connection.commit()
            return False
        # a use that failed before is the same row, counting again from now
        connection.execute("INSERT OR REPLACE INTO click_pack_uses (user_id, ref, at, charge_id) "
                           "VALUES (?, ?, ?, ?)", (int(telegram_id), ref, now, packs[0][0]))
        connection.commit()
        return True
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def episodes_of(charge_id, database=None) -> int:
    """The episodes the pack of this charge brought, 0 when it is no pack."""
    connection = connect(database)
    try:
        row = connection.execute("SELECT episodes FROM click_packs WHERE charge_id = ?", (str(charge_id),)).fetchone()
        return int(row[0]) if row else 0
    finally:
        connection.close()

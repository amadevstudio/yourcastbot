# -*- coding: utf-8 -*-
"""One episode's AI bought for Stars (db/ai_once.py): credited once per charge, bought for that chat and
that episode only, a payment that opens no plan's rights, a refund that takes the right and nothing else,
and the offer only when the audio fits what the price brings (app/service/ai/once.py).

Run from the repo root: python db/test_ai_once.py
"""
import os
import sqlite3
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import config  # noqa: E402
from db import ai_once, payments, stars_refund, tariff_rows  # noqa: E402

BUYER, OTHER = 7201, 7202
REF, OTHER_REF = '0123456789abcdef', 'fedcba9876543210'


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


def _schema(db):
    c = sqlite3.connect(db)
    c.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, telegramId INTEGER UNIQUE, lang TEXT);
        CREATE TABLE tariffs (id INTEGER PRIMARY KEY, level INTEGER, price INTEGER, notify_count INTEGER);
        CREATE TABLE user_tariff_cs (id INTEGER PRIMARY KEY, uid INTEGER, tariff_id INTEGER,
                                     balance INTEGER, notify_count INTEGER, time_left INTEGER);
        CREATE TABLE payment_history (user_id INTEGER NOT NULL, service_type TEXT NOT NULL, invoice_id TEXT,
                                      invoice_hash TEXT, status TEXT, amount INTEGER, datetime TEXT,
                                      PRIMARY KEY (user_id, service_type, invoice_id));
        INSERT INTO tariffs VALUES (1, 1, 100, 60), (3, 3, 500, -1);
        INSERT INTO users VALUES (1, %d, 'en'), (2, %d, 'en');
        INSERT INTO user_tariff_cs VALUES (1, 1, 0, 300, 0, 0), (2, 2, 0, 0, 0, 0);
    """ % (BUYER, OTHER))
    c.commit()
    c.close()


def main():
    with tempfile.TemporaryDirectory() as folder:
        db = os.path.join(folder, 'test.db')
        _schema(db)
        _assert(not ai_once.bought(BUYER, REF, database=db), "nothing bought yet")
        _assert(ai_once.credit(BUYER, 'ch-1', REF, 25, 'p:1300:', database=db), "a purchase is credited")
        _assert(not ai_once.credit(BUYER, 'ch-1', REF, 25, 'p:1300:', database=db),
                "the same charge again credits nothing (a retried update)")
        _assert(not ai_once.credit(999999, 'ch-x', REF, 25, database=db), "no such user: nothing written")
        c = sqlite3.connect(db)
        rows = c.execute("SELECT service_type, status, amount, charged FROM payment_history").fetchall()
        balance = c.execute("SELECT balance FROM user_tariff_cs WHERE uid = 1").fetchone()[0]
        c.close()
        _assert(rows == [(ai_once.SERVICE_TYPE, 'paid', 25, 25)], "one paid row, charged its price: %r" % rows)
        _assert(balance == 300, "no balance credited")
        _assert(ai_once.bought(BUYER, REF, database=db), "the episode is the buyer's")
        _assert(not ai_once.bought(BUYER, OTHER_REF, database=db), "another episode is not")
        _assert(not ai_once.bought(OTHER, REF, database=db), "another chat has not bought it")
        _assert(ai_once.ref_of('ch-1', database=db) == REF, "the charge names its episode")

        _assert(not tariff_rows.ever_paid(BUYER, db), "it is no payment for a plan (no plan's rights)")
        _assert(payments.AI_ONCE_SERVICE_TYPE == ai_once.SERVICE_TYPE == stars_refund.AI_ONCE_SERVICE_TYPE,
                "one service type everywhere")
        _assert('ch-1' in stars_refund.paid_charge_ids(db), "a paid Stars charge the daily check knows")

        refund = stars_refund.apply_refund('ch-1', db)
        _assert(refund is not None and refund['ai_once'] and refund['amount'] == 0 and refund['hours'] == 0,
                "its refund takes nothing off the balance or the plan: %r" % refund)
        _assert(not ai_once.bought(BUYER, REF, database=db), "and takes the episode's AI away")
        _assert(stars_refund.apply_refund('ch-1', db) is None, "a refund once")

    from app.service.ai import once
    saved = config.ai_once_cents
    try:
        short = {'ref': REF, 'seconds': 3600, 'owner_chat': None}
        _assert(once.fits(short), "an hour's episode is sold")
        _assert(not once.fits({'ref': REF, 'seconds': 40 * 3600, 'owner_chat': None}),
                "a 40-hour one is not: its audio would cost more than the price brings")
        _assert(not once.fits({'ref': 'b_x', 'seconds': 60, 'owner_chat': BUYER}), "never a voice message")
        config.ai_once_cents = 0
        _assert(not once.fits(short), "price 0: not sold")
    finally:
        config.ai_once_cents = saved
    data = once.button_data(REF, 2147483647, once.TRANSCRIPT)
    import json
    _assert(len(json.dumps(data, separators=(',', ':')).encode()) <= 64, "the button fits Telegram's 64 bytes")
    print("all ai once checks passed")


if __name__ == "__main__":
    main()

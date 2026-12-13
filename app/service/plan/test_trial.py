# -*- coding: utf-8 -*-
"""The welcome trial waits for the chat's first show of its own: not the welcome show, once, not over
a running plan, never after a payment; it never fails the subscription. Temp DB, made-up ids.

Run from the repo root: python app/service/plan/test_trial.py (needs the bot's requirements)
"""
import os
import sqlite3
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

try:
    from db.sqliteAdapter import SQLighter  # noqa: E402
except ImportError as e:
    print("skip trial checks (%s)" % e)
    sys.exit(0)
from app.service.plan import trial  # noqa: E402

WELCOME = trial.WELCOME_CHANNEL_ID
WEEKS_2 = 14 * 24


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


def _db():
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, telegramId INTEGER UNIQUE, lang TEXT, "
              "ref_id INTEGER, bitrate INTEGER)")
    c.commit()
    c.close()
    db = SQLighter(path)
    db.connection.executescript("""
        CREATE TABLE IF NOT EXISTS tariffs (id INTEGER PRIMARY KEY, level INTEGER,
            price INTEGER, notify_count INTEGER, compression INTEGER, channel_control INTEGER);
        CREATE TABLE IF NOT EXISTS user_tariff_cs (id INTEGER PRIMARY KEY, uid INTEGER,
            tariff_id INTEGER, balance INTEGER, notify_count INTEGER, time_left INTEGER);
        CREATE TABLE IF NOT EXISTS payment_history (user_id INTEGER, service_type TEXT, invoice_id TEXT,
            invoice_hash TEXT, status TEXT, amount INTEGER, datetime TEXT, charged INTEGER, bundle_back INTEGER);
        CREATE TABLE IF NOT EXISTS user_channel_cs (id INTEGER PRIMARY KEY, user_telegram_id INTEGER,
            channel_id INTEGER, notify INTEGER);
        INSERT INTO tariffs VALUES (1, 1, 100, 60, 0, 0), (3, 3, 500, -1, 0, 1);
    """)
    for tg in (7301, 7302, 7303, 7304, 7305):
        db.register_new_user(tg, 'en')
        db.connection.execute("INSERT INTO user_channel_cs (user_telegram_id, channel_id, notify) VALUES (?, ?, 1)",
                              (tg, trial.WELCOME_CHANNEL_ID))
        db.subscribeUserToTariffByTg(tg, 0, 0, 0, 0)
        db.set_user_flag(tg, trial.PENDING_FLAG, WEEKS_2)
    db.subscribeUserToTariffByTg(7303, 1, 0, 100, 60)  # a plan runs
    uid = db.cursor.execute("SELECT id FROM users WHERE telegramId = 7304").fetchone()[0]
    db.connection.execute("INSERT INTO payment_history (user_id, service_type, status, amount) "
                          "VALUES (?, 'telegramStars', 'paid', 100)", (uid,))
    db.connection.commit()
    db.close()
    return path


def _welcome_notify(path, tg):
    c = sqlite3.connect(path)
    try:
        return int(c.execute("SELECT notify FROM user_channel_cs WHERE user_telegram_id = ? AND channel_id = ?",
                             (tg, WELCOME)).fetchone()[0])
    finally:
        c.close()


def _plan(path, tg):
    db = SQLighter(path)
    try:
        row = db.getUserSubscriptionByTg(tg)
        return int(row['tariff_id']), int(row['time_left'])
    finally:
        db.close()


def test_start():
    path = _db()
    sent, events = [], []
    from app.service import analytics_events
    saved = trial.notice, analytics_events.track
    trial.notice = lambda tg, hours, lang: {'type': 'text', 'text': 'trial %d %s' % (hours, lang)}
    analytics_events.track = lambda tg, event, props=None, database=None, **kw: events.append((tg, event, props))

    def send(chat_id, messages):
        sent.append((chat_id, messages[0]['text']))
        return [{'id': 1}]
    try:
        _assert(trial.on_subscribed(7301, WELCOME, path, send) is None and _plan(path, 7301) == (0, 0)
                and trial.pending_hours(7301, path) == WEEKS_2, "the welcome show starts nothing")
        _assert(trial.on_subscribed(7301, 77, path, send) == WEEKS_2, "a show of its own starts it")
        _assert(_plan(path, 7301) == (3, WEEKS_2), "Relay for the pending hours")
        _assert(trial.pending_hours(7301, path) is None, "the flag is gone")
        _assert(_welcome_notify(path, 7301) == 0, "the welcome show's files stop with the trial, the subscription stays")
        _assert(sent == [(7301, 'trial %d en' % WEEKS_2)], "the chat hears it, in its language")
        _assert(events == [(7301, 'trial_started', {'hours': WEEKS_2, 'trigger': 'own_show'})],
                "Amplitude hears it")
        _assert(trial.on_subscribed(7301, 78, path, send) is None and len(sent) == 1, "only once")
        _assert(trial.on_subscribed(7302, None, path, send) is None and trial.pending_hours(7302, path),
                "no channel id: nothing, the flag stays")
        _assert(trial.on_subscribed(7303, 77, path, send) is None and _plan(path, 7303) == (1, 100)
                and trial.pending_hours(7303, path) == WEEKS_2 and _welcome_notify(path, 7303) == 1,
                "a running plan stays; the trial waits, the welcome show keeps its files")
        _assert(trial.on_subscribed(7304, 77, path, send) is None and _plan(path, 7304) == (0, 0)
                and trial.pending_hours(7304, path) is None and _welcome_notify(path, 7304) == 1,
                "a chat that paid gets no trial, the flag goes, the welcome show untouched")
        _assert(trial.on_subscribed(7399, 77, path, send) is None, "no such user: nothing")

        def broken(chat_id, messages):
            raise RuntimeError("telegram is down")
        _assert(trial.on_subscribed(7305, 77, path, broken) is None and _plan(path, 7305) == (3, WEEKS_2),
                "a failed notice never fails the subscription; the trial runs")
    finally:
        trial.notice, analytics_events.track = saved
        os.remove(path)


def test_failed_write():
    path = _db()
    db = SQLighter(path)
    try:
        db.subscribeUserToTariffByTg(7302, 0, 123, 0, 0)
        db.connection.executescript("""
            CREATE TRIGGER reject_trial BEFORE UPDATE OF tariff_id ON user_tariff_cs
            BEGIN SELECT RAISE(ABORT, 'trial write failed'); END;
        """)
        try:
            trial.start(7302, 77, path)
        except sqlite3.IntegrityError as exc:
            assert 'trial write failed' in str(exc)
        else:
            raise AssertionError("expected failed plan write")
        _assert(trial.pending_hours(7302, path) == WEEKS_2 and _plan(path, 7302) == (0, 0)
                and _welcome_notify(path, 7302) == 1, "a failed plan write rolls back the claim")
        db.connection.execute("DROP TRIGGER reject_trial")
        _assert(trial.start(7302, 78, path) == WEEKS_2 and _plan(path, 7302) == (3, WEEKS_2),
                "a later subscription can still start the trial")
        row = db.getUserSubscriptionByTg(7302)
        _assert(row['balance'] == 123 and row['notify_count'] == -1, "balance stays and Relay deliveries apply")
    finally:
        db.close()
        os.remove(path)


def test_claim_once():
    path = _db()
    ready = Barrier(2)

    def subscribe(channel_id):
        ready.wait(timeout=10)
        return trial.start(7302, channel_id, path)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(subscribe, [77, 78]))
        _assert(results.count(WEEKS_2) == results.count(None) == 1 and _plan(path, 7302) == (3, WEEKS_2)
                and trial.pending_hours(7302, path) is None, "two concurrent subscriptions start it once")
    finally:
        os.remove(path)


if __name__ == '__main__':
    test_start()
    test_failed_write()
    test_claim_once()
    print("all trial checks passed")

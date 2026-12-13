# -*- coding: utf-8 -*-
"""Amplitude events that are not taps: tracked under users.id from any role,
never for a chat the bot does not know (no row created), never failing the
caller; a digest's Listen tap carries its source, a sign-up its source link.

Run from the repo root: python app/service/test_analytics_events.py
"""
import os
import sqlite3
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.service import analytics_events  # noqa: E402


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


class FakeAnalytics:
    def __init__(self):
        self.queued, self.sent = [], []
        self.queue = self

    def put(self, item):
        self.queued.append(item[1])

    def event(self, args):
        self.sent.append(args)


def test_track(db):
    fake = FakeAnalytics()
    _assert(analytics_events.track(1001, 'digest_sent', {'episodes': 3}, db, analytics=fake), "tracked")
    event = fake.queued[0]
    _assert(event['user_id'] == 7 and event['command'] == 'digest_sent' and event['event_properties'] == {'episodes': 3}
            and event['user_properties'] == {'lang': 'ru', 'telegram_id': 1001},
            "under users.id, as taps are, with the user's language")
    _assert(not analytics_events.track(5555, 'digest_sent', None, db, analytics=fake), "an unknown chat is not tracked")
    count = sqlite3.connect(db).execute("SELECT count(*) FROM users").fetchone()[0]
    _assert(count == 1, "and no user row is created for it")
    analytics_events.track(1001, 'payment', {'method': 'cryptoBot'}, db, analytics=fake, sync=True)
    _assert(fake.sent and fake.sent[0]['command'] == 'payment', "sync: sent at once (a script exits next)")

    class Broken(FakeAnalytics):
        def put(self, item):
            raise RuntimeError('amplitude is down')
    _assert(analytics_events.track(1001, 'digest_sent', None, db, analytics=Broken()) is False,
            "a failing tracker never fails the caller")
    _assert(analytics_events.track(1001, 'x', None, os.path.join(os.path.dirname(db), 'missing', 'x.db'),
                                   analytics=fake) is False, "nor does a database error")


def test_plan_off(db):
    fake = FakeAnalytics()
    saved = analytics_events._analytics
    analytics_events._analytics = lambda: fake
    try:
        analytics_events.plan_off(1001, 3, db, offer=True)
        _assert(fake.queued[-1]['event_properties'] == {'level': 3, 'paid_before': False, 'offer': True},
                "a plan nobody paid for that ended: a trial that did not convert, offered the discount")
        analytics_events.plan_reminder_sent(1001, 3, 2, True, 4, db)
        _assert(fake.queued[-1]['command'] == 'plan_reminder_sent' and fake.queued[-1]['event_properties'] == {
                    'level': 3, 'days_left': 2, 'paid_before': False, 'offer': True, 'shows': 4},
                "D-3 is counted: the step between a plan that ends and a payment")
        analytics_events.winback_sent(1001, 1, False, db)
        _assert(fake.queued[-1]['command'] == 'winback_sent'
                and fake.queued[-1]['event_properties'] == {'stage': 1, 'offer': False}, "so is a win-back message")
        analytics_events.free_limit_hit(1001, 'week', False, 30 * 3600 + 1, db)
        _assert(fake.queued[-1]['command'] == 'free_limit_hit' and fake.queued[-1]['event_properties'] == {
                    'limit': 'week', 'quiet': False, 'hours': 31},
                "a click the free limit stopped is counted, with the hours until the next episode")
        sqlite3.connect(db).executescript(
            "INSERT INTO payment_history(user_id, status) VALUES (7, 'paid');")
        analytics_events.plan_off(1001, 3, db)
        _assert(fake.queued[-1]['event_properties'] == {'level': 3, 'paid_before': True, 'offer': False},
                "a paid plan that ended")
    finally:
        analytics_events._analytics = saved


def test_tap_source():
    _assert(analytics_events.tap_properties({'tp': 'rec', 's': 'd'}) == {'source': 'digest'},
            "a digest's Listen tap carries its source")
    for key, source in (('d3', 'reminder'), ('po', 'plan_off'), ('wb', 'winback'), ('lim', 'free_limit'),
                        ('why', 'survey'), ('st', 'studio')):
        _assert(analytics_events.tap_properties({'tp': 'bs_stars_pay', 's': key}) == {'source': source},
                "a pay button under %s carries its source" % source)
    _assert(analytics_events.tap_properties({'tp': 'rec'}) == {} and analytics_events.tap_properties(None) == {},
            "other taps carry nothing new")


def test_tap_event():
    try:
        from lib.analytics.analytics import Analytics
    except Exception as e:  # CI has no bot requirements
        print("skip tap event (%s)" % e.__class__.__name__)
        return
    queued = []
    tracker = Analytics.__new__(Analytics)
    tracker.queue = type('Q', (), {'put': lambda self, item: queued.append(item[1])})()
    tracker.smart_event_telegram_processing({
        'tgData': {'callback': object(), 'route_name': 'recs', 'language_code': 'en', 'chat_id': 1001},
        'userSystemId': 7, 'actionName': 'recs', 'language_code': 'en', 'specialEventData': None,
        'eventProperties': {'source': 'digest'}})
    _assert(queued[0]['command'] == 'recs' and queued[0]['event_properties']['source'] == 'digest'
            and queued[0]['event_properties']['request_type'] == 'call', "the tap's Amplitude event has the source")
    _assert('action' not in queued[0]['event_properties'], "a route's own tap names no action")
    tracker.smart_event_telegram_processing({
        'tgData': {'callback': object(), 'route_name': 'recs', 'language_code': 'en', 'chat_id': 1001},
        'userSystemId': 7, 'actionName': 'desc', 'language_code': 'en', 'specialEventData': None})
    _assert(queued[1]['command'] == 'recs' and queued[1]['event_properties']['action'] == 'desc',
            "a button inside the route (Show notes) is the event's action: the route alone hid it")
    tracker.smart_event_telegram_processing({
        'tgData': {'callback': None, 'message': object(), 'route_name': 'start', 'language_code': 'en',
                   'chat_id': 1001},
        'userSystemId': 7, 'actionName': 'None', 'language_code': 'en',
        'specialEventData': {'mode': 'new_user', 'is_referred': True, 'link_source': 'ph'}})
    _assert(queued[2]['command'] == 'new_user' and queued[2]['event_properties']['link_source'] == 'ph'
            and queued[2]['event_properties']['is_referred'] is True
            and queued[2]['user_properties']['link_source'] == 'ph',
            "a sign-up by a source link carries it on the event and as the user's property")


def test_deliveries(db):
    fake = FakeAnalytics()
    count = analytics_events.episode_delivered([1001, -100123, 5555], 'circle', {1001: 'brief'}, db, analytics=fake,
                                               background=False)
    _assert(count == 1 and fake.queued[0]['command'] == 'episode_delivered'
            and fake.queued[0]['event_properties'] == {'mode': 'circle', 'format': 'brief'},
            "one event per user chat that got the audio; a channel and an unknown chat are not users")
    _assert('plan' not in fake.queued[0]['user_properties'], "a plan that cannot be read sends no plan property")
    connection = sqlite3.connect(db)
    connection.executescript(
        "CREATE TABLE tariffs(id INTEGER PRIMARY KEY, level INTEGER);"
        "CREATE TABLE user_tariff_cs(uid INTEGER, tariff_id INTEGER, time_left INTEGER);"
        "INSERT INTO tariffs VALUES (3, 3); INSERT INTO user_tariff_cs VALUES (7, 3, 100);")
    connection.close()
    queued = []
    background = FakeAnalytics()
    background.put = lambda item: queued.append(item)
    _assert(analytics_events.episode_delivered([1001], 'rec', None, db, analytics=background) == 0
            and len(queued) == 1 and not background.queued, "the sender only queues one job: lookups run on the analytics thread")
    queued[0][0](queued[0][1])
    fake.queued.append(queued[-1][1])
    _assert(fake.queued[-1]['user_properties']['plan'] == 3 and fake.queued[-1]['event_properties'] == {'mode': 'rec'},
            "the running plan's level is a user property: every chart splits by plan")


def test_never_blocks():
    try:
        from lib.analytics.analytics import DroppingQueue
    except Exception as e:  # CI has no bot requirements
        print("skip queue (%s)" % e.__class__.__name__)
        return
    full = DroppingQueue(1)
    full.put(1)
    full.put(2)
    _assert(full.qsize() == 1, "a full queue drops the event, never blocks the button or the sender")
    broken = FakeAnalytics()

    def boom(_item):
        raise RuntimeError('db locked')
    broken.put = boom
    _assert(analytics_events.episode_delivered([1001], 'rec', analytics=broken) == 0,
            "a tracker that fails to queue never fails the delivery")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, 'test.sqlite')
        sqlite3.connect(db).executescript(
            "CREATE TABLE users(id INTEGER PRIMARY KEY, telegramId INTEGER, lang TEXT);"
            "INSERT INTO users VALUES (7, 1001, 'ru');"
            "CREATE TABLE payment_history(user_id INTEGER, status TEXT);")
        test_track(db)
        test_plan_off(db)
        test_deliveries(db)
    test_tap_source()
    test_tap_event()
    test_never_blocks()
    print("all analytics event checks passed")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""A 304 does not leave a paying listener behind. Temp DB, local feed.

Real send_new_records_by_channel against a local RSS server that honors
If-None-Match. Only outbox.enqueue is captured (no Telegram).

A manual refresh parses the feed for one chat and stores the new ETag for
the channel; the next circle got 304 and the other payers waited for the
feed to change again (a day for a daily show). Now a 304 with a paid
cursor behind the channel refetches without validators.

Needs the bot's requirements (like test_digest_outbox.py); the CD gate
locks the decision in app/jobs/test_feed_health.py.
Run from the repo root: python app/jobs/test_updater_not_modified.py
"""
import os
import sqlite3
import sys
import tempfile
import threading
import types
from http.server import BaseHTTPRequestHandler, HTTPServer

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import config  # noqa: E402

_PROD_DB = config.db_path
config.db_path = os.path.join(tempfile.mkdtemp(prefix="yourcast_not_modified_"), "t.db")
if os.path.abspath(config.db_path) == os.path.abspath(_PROD_DB):
    raise AssertionError("refusing to use production yourcast.db")

# podcastsUpdater imports the Telethon session; a test must not log in.
_telethon = types.ModuleType("agent.bot_telethon")
_telethon.thobot_session_handler = ""
sys.modules["agent.bot_telethon"] = _telethon

from db.connection import connect_sqlite  # noqa: E402
import app.jobs.podcastsUpdater as updater  # noqa: E402
from app.jobs import digest_outbox  # noqa: E402
from db import runtime_kv  # noqa: E402
from app.service.podcast.podcast import prepare_string_from_rss  # noqa: E402
from app.service.record.helpers import get_record_uniq_id  # noqa: E402
from db.sqliteAdapter import SQLighter  # noqa: E402
from lib.tools.time_tools.general import format_rss_last_date  # noqa: E402
from lib.net import public_only  # noqa: E402

public_only.allow_private(True)  # this test serves from 127.0.0.1

CHANNEL_ID = 7
PAYER_A, PAYER_B, FREE_C = 1001, 1002, 1003
EPISODES = {
    1: ("ep-1", "Mon, 28 Sep 2026 23:00:00 +0000", "Monday"),
    2: ("ep-2", "Tue, 29 Sep 2026 23:00:00 +0000", "Tuesday"),
    3: ("ep-3", "Wed, 30 Sep 2026 23:00:00 +0000", "Wednesday"),
}
FEED = {"version": 1, "requests": [], "build_date": None, "script": False}
SENT = []


def _assert_eq(got, expected, label):
    if got != expected:
        raise AssertionError("%s: expected %r, got %r" % (label, expected, got))
    print("ok  %s = %r" % (label, got))


def _pub_date(number):
    # the host re-renders the same instant as GMT: the episode id changes
    date = EPISODES[number][1]
    return date.replace("+0000", "GMT") if FEED.get("redate") else date


def _feed_xml(version):
    items = "".join(
        "<item><title>%s</title><guid>%s</guid><pubDate>%s</pubDate>"
        "<enclosure url='http://127.0.0.1/%s.mp3' length='1000' type='audio/mpeg'/>"
        "<m:content xmlns:m='http://search.yahoo.com/mrss/' expression='sample' url='http://127.0.0.1/ep-2.mp3'/>"
        "</item>" % (EPISODES[i][2], EPISODES[i][0], _pub_date(i), EPISODES[i][0])
        for i in range(version, 0, -1))
    build = ("<lastBuildDate>%s</lastBuildDate>" % FEED["build_date"]
             if FEED["build_date"] else "")
    # feeds.acast.com puts an XHTML <script> before <channel>
    script = ("<script xmlns='http://www.w3.org/1999/xhtml'>var x = 1;</script>"
              if FEED["script"] else "")
    return ("<?xml version='1.0'?><rss version='2.0'>%s<channel><title>News</title>"
            "<link>http://127.0.0.1/</link>%s%s</channel></rss>" % (script, build, items)).encode()


class _Feed(BaseHTTPRequestHandler):
    def do_GET(self):
        if FEED.get("www_refused") and "www." in self.path:
            FEED["requests"].append("403")  # europe1.fr: www. refused, the bare host redirects
            self.send_response(403)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        etag = '"v%d%s"' % (FEED["version"], "r" if FEED.get("redate") else "")
        conditional = self.headers.get("If-None-Match")
        if conditional == etag:
            FEED["requests"].append("304")
            self.send_response(304)
            self.send_header("ETag", etag)
            self.end_headers()
            return
        FEED["requests"].append("200 conditional" if conditional else "200 full")
        body = _feed_xml(FEED["version"])
        self.send_response(200)
        self.send_header("ETag", etag)
        self.send_header("Content-Type", "application/rss+xml")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


def _pgd(number):
    guid, date, title = EPISODES[number]
    return get_record_uniq_id(guid, prepare_string_from_rss(date), title)


def _setup(feed_url):
    conn = connect_sqlite(config.db_path)
    try:
        # Rows are reset, tables kept: SQLighter adds http_etag once per process.
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY,
                telegramId INTEGER UNIQUE, lang TEXT, deleted_at TEXT, bitrate INTEGER);
            CREATE TABLE IF NOT EXISTS tariffs (id INTEGER PRIMARY KEY, level INTEGER,
                price INTEGER, notify_count INTEGER, compression INTEGER);
            CREATE TABLE IF NOT EXISTS user_tariff_cs (id INTEGER PRIMARY KEY, uid INTEGER,
                tariff_id INTEGER, balance INTEGER, notify_count INTEGER, time_left INTEGER);
            CREATE TABLE IF NOT EXISTS user_channel_cs (id INTEGER PRIMARY KEY,
                user_telegram_id INTEGER, channel_id INTEGER, last_guid TEXT,
                last_date TEXT, notify INTEGER);
            CREATE TABLE IF NOT EXISTS channels (id INTEGER PRIMARY KEY, itunes_id INTEGER,
                name TEXT, rss_link TEXT, last_guid TEXT, last_date TEXT);
            DELETE FROM users;
            DELETE FROM tariffs;
            DELETE FROM user_tariff_cs;
            DELETE FROM user_channel_cs;
            DELETE FROM channels;
            INSERT INTO tariffs VALUES (3, 3, 500, -1, NULL);
        """)
        first_date = format_rss_last_date(EPISODES[1][1])
        conn.execute(
            "INSERT INTO channels (id, itunes_id, name, rss_link, last_guid, last_date) "
            "VALUES (?, NULL, 'News', ?, ?, ?)",
            (CHANNEL_ID, feed_url, _pgd(1), first_date))
        for uid, telegram_id, time_left in (
                (1, PAYER_A, 500), (2, PAYER_B, 500), (3, FREE_C, 0)):
            conn.execute(
                "INSERT INTO users (id, telegramId, lang) VALUES (?, ?, 'en')",
                (uid, telegram_id))
            conn.execute(
                "INSERT INTO user_tariff_cs (uid, tariff_id, balance, notify_count, "
                "time_left) VALUES (?, 3, 30000, -1, ?)", (uid, time_left))
            conn.execute(
                "INSERT INTO user_channel_cs (user_telegram_id, channel_id, last_guid, "
                "last_date, notify) VALUES (?, ?, ?, ?, 1)",
                (telegram_id, CHANNEL_ID, _pgd(1), first_date))
        conn.commit()
    finally:
        conn.close()


def _cursor(telegram_id):
    db = SQLighter(config.db_path)
    try:
        return db.connection.execute(
            "SELECT last_guid FROM user_channel_cs WHERE user_telegram_id = ?",
            (telegram_id,)).fetchone()[0]
    finally:
        db.close()


def _circle():
    db = SQLighter(config.db_path)
    try:
        channel = db.get_channel(CHANNEL_ID)
        paid = db.get_uccs_by_channel(
            CHANNEL_ID, have_subscription=True, notifications_enabled=True)
        free = db.get_uccs_by_channel(
            CHANNEL_ID, have_subscription=False, notifications_enabled=True)
    finally:
        db.close()
    return _run(lambda: updater.send_new_records_by_channel(
        channel, paid, nosubs_connections=free, tg_channel_connections=None))


def _manual_refresh(telegram_id):
    db = SQLighter(config.db_path)
    try:
        channel = db.get_channel(CHANNEL_ID)
        mine = [c for c in db.get_uccs_by_channel(CHANNEL_ID)
                if c['user_telegram_id'] == telegram_id]
    finally:
        db.close()
    return _run(lambda: updater.send_new_records_by_channel(
        channel, mine, manual=True))


def _run(call):
    SENT.clear()
    FEED["requests"].clear()
    call()
    return list(SENT), list(FEED["requests"])


def main():
    server = HTTPServer(("127.0.0.1", 0), _Feed)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    feed_url = "http://127.0.0.1:%d/feed.xml" % server.server_port
    def capture(job, **_kwargs):
        info = job['func_params']['podcastInfo']
        # The updater drops seen episodes and reverses the remainder into chronological order.
        assert info['media']['sample'] == (info['title'] == 'Tuesday')
        SENT.append((info['title'], sorted(job['func_params']['chat_ids'])))
    updater.outbox.enqueue = capture
    try:
        FEED["version"] = 1
        _setup(feed_url)
        sent, requests = _circle()
        _assert_eq(requests, ["200 full"], "first circle has no ETag yet")
        _assert_eq(sent, [], "everyone already has Monday")

        # Everyone current: the 304 is trusted, no full download.
        sent, requests = _circle()
        _assert_eq(requests, ["304"], "current payers: one conditional GET")
        _assert_eq(sent, [], "nothing to send")

        # Tuesday is out; A taps refresh before the circle.
        FEED["version"] = 2
        sent, requests = _manual_refresh(PAYER_A)
        _assert_eq(sent, [("Tuesday", [PAYER_A])], "refresh sends Tuesday to A")
        _assert_eq(_cursor(PAYER_B), _pgd(1), "B has not got Tuesday yet")

        sent, requests = _circle()
        _assert_eq(requests, ["304", "200 full"], "304 with B behind refetches in full")
        _assert_eq(sent, [("Tuesday", [PAYER_B])], "B gets Tuesday in this circle")
        _assert_eq(_cursor(PAYER_B), _pgd(2), "B's cursor at Tuesday")

        sent, requests = _circle()
        _assert_eq(requests, ["304"], "all current again: no second full download")
        _assert_eq(sent, [], "nothing sent twice")

        # A free listener behind does not force a full download; the 304
        # branch still reminds them.
        FEED["version"] = 1
        _setup(feed_url)
        _circle()
        conn = connect_sqlite(config.db_path)
        conn.execute("UPDATE user_channel_cs SET last_guid = 'older', last_date = 'older' "
                     "WHERE user_telegram_id = ?", (FREE_C,))
        conn.commit()
        conn.close()
        sent, requests = _circle()
        _assert_eq(requests, ["304"], "free listener behind: no refetch")
        _assert_eq(
            digest_outbox.get_row(FREE_C, database=config.db_path) is not None,
            True, "free listener behind is still flagged for the digest")

        # Loop guard. The episode list rewrote channels.last_* in its own
        # format; a full parse of the same version finds every payer current
        # (lastBuildDate) and returns early, so they stay "behind". One full
        # refetch per feed version, then the 304 is trusted.
        FEED["version"] = 1
        FEED["build_date"] = EPISODES[1][1]
        _setup(feed_url)
        runtime_kv.delete_kv("feed_refetch_%s" % CHANNEL_ID, database=config.db_path)
        _circle()
        conn = connect_sqlite(config.db_path)
        conn.execute("UPDATE channels SET last_guid = 'list-view-format', "
                     "last_date = 'list-view-date' WHERE id = ?", (CHANNEL_ID,))
        conn.commit()
        conn.close()
        sent, requests = _circle()
        _assert_eq(requests, ["304", "200 full"], "drifted channel: one full refetch")
        _assert_eq(sent, [], "the parse finds everyone current")
        sent, requests = _circle()
        _assert_eq(requests, ["304"], "same version again: no second download")
        _assert_eq(sent, [], "still nothing to send")

        # Acast: a <script> before <channel> used to parse to no items at all.
        FEED["version"] = 2
        FEED["build_date"] = None
        FEED["script"] = True
        _setup(feed_url)
        runtime_kv.delete_kv("feed_refetch_%s" % CHANNEL_ID, database=config.db_path)
        sent, requests = _circle()
        _assert_eq(sent, [("Tuesday", [PAYER_A, PAYER_B])],
                   "script before <channel>: the episode is parsed and sent")
        _assert_eq(_cursor(PAYER_B), _pgd(2), "cursor at the real episode, not '__'")

        # Quiet start. While the feed parsed to nothing, the channel and every
        # subscriber got the cursor "__". The first real parse moves those
        # cursors to the newest episode without sending or reminding; a chat
        # with a real (stale) cursor catches up as usual.
        _setup(feed_url)
        runtime_kv.delete_kv("feed_refetch_%s" % CHANNEL_ID, database=config.db_path)
        conn = connect_sqlite(config.db_path)
        conn.execute("UPDATE channels SET last_guid = '__' WHERE id = ?", (CHANNEL_ID,))
        conn.execute("UPDATE user_channel_cs SET last_guid = '__' "
                     "WHERE user_telegram_id IN (?, ?)", (PAYER_A, FREE_C))
        conn.execute("DELETE FROM digest_outbox WHERE user_telegram_id = ?", (FREE_C,))
        conn.commit()
        conn.close()
        sent, requests = _circle()
        _assert_eq(sent, [("Tuesday", [PAYER_B])],
                   "empty cursor gets nothing on the first parse; stale real cursor catches up")
        _assert_eq(_cursor(PAYER_A), _pgd(2), "empty cursor moved to the newest episode")
        _assert_eq(_cursor(FREE_C), _pgd(2), "free empty cursor moved too")
        _assert_eq(digest_outbox.get_row(FREE_C, database=config.db_path), None,
                   "free empty cursor is not reminded")
        FEED["version"] = 3
        sent, requests = _circle()
        _assert_eq(sent, [("Wednesday", [PAYER_A, PAYER_B])],
                   "next episode goes to everyone as usual")
        _assert_eq(digest_outbox.get_row(FREE_C, database=config.db_path) is not None, True,
                   "and the free listener is reminded as usual")

        # Every payer empty: nobody is left to send to, links.pop() empties
        # guids, and the end-of-parse sync used to be skipped: the cursors stayed
        # "__" and every later episode was "quiet" too (payers never got files).
        FEED["version"] = 2
        _setup(feed_url)
        runtime_kv.delete_kv("feed_refetch_%s" % CHANNEL_ID, database=config.db_path)
        conn = connect_sqlite(config.db_path)
        conn.execute("UPDATE channels SET last_guid = '__' WHERE id = ?", (CHANNEL_ID,))
        conn.execute("UPDATE user_channel_cs SET last_guid = '__'")
        conn.commit()
        conn.close()
        sent, requests = _circle()
        _assert_eq(sent, [], "all payers empty: nothing sent on the first parse")
        _assert_eq((_cursor(PAYER_A), _cursor(PAYER_B)), (_pgd(2), _pgd(2)),
                   "all payers empty: cursors still moved to the newest")
        FEED["version"] = 3
        sent, requests = _circle()
        _assert_eq(sent, [("Wednesday", [PAYER_A, PAYER_B])],
                   "all payers empty: the next episode is delivered")

        # The prod case after the parser fix (6 Minute English): the feed has
        # not changed since it parsed to nothing, so every circle got 304 and
        # the channel and all cursors stayed "__". The first parse came with
        # the next episode, and the quiet start skipped exactly that episode.
        # A 304 on an empty channel refetches once per version, so the quiet
        # start lands on the old version and the next episode is delivered.
        FEED["version"] = 2
        _setup(feed_url)
        runtime_kv.delete_kv("feed_refetch_%s" % CHANNEL_ID, database=config.db_path)
        _circle()  # stores the ETag of version 2
        conn = connect_sqlite(config.db_path)
        conn.execute("UPDATE channels SET last_guid = '__' WHERE id = ?", (CHANNEL_ID,))
        conn.execute("UPDATE user_channel_cs SET last_guid = '__'")
        conn.commit()
        conn.close()
        sent, requests = _circle()
        _assert_eq(requests, ["304", "200 full"], "304 on an empty channel: one full refetch")
        _assert_eq(sent, [], "the refetch is a quiet start: old episodes are not sent")
        _assert_eq((_cursor(PAYER_A), _cursor(PAYER_B)), (_pgd(2), _pgd(2)),
                   "empty channel: cursors moved before the next episode")
        sent, requests = _circle()
        _assert_eq(requests, ["304"], "same version again: no second download")
        FEED["version"] = 3
        sent, requests = _circle()
        _assert_eq(sent, [("Wednesday", [PAYER_A, PAYER_B])],
                   "empty channel behind a 304: the next episode is delivered")

        # A payer stuck at "__" while the channel already has a real latest
        # (left by the bug above, or subscribed while the feed was broken):
        # it has seen the channel's latest, and gets the next episode.
        FEED["version"] = 2
        _setup(feed_url)
        runtime_kv.delete_kv("feed_refetch_%s" % CHANNEL_ID, database=config.db_path)
        conn = connect_sqlite(config.db_path)
        conn.execute("UPDATE user_channel_cs SET last_guid = '__' WHERE user_telegram_id = ?",
                     (PAYER_A,))
        conn.commit()
        conn.close()
        sent, requests = _circle()
        _assert_eq(sent, [("Tuesday", [PAYER_A, PAYER_B])],
                   "stuck empty cursor, real channel latest: the next episode is sent")
        _assert_eq(_cursor(PAYER_A), _pgd(2), "and its cursor is real again")

        # A channel still parsing to nothing ("__" latest) must not remind
        # free listeners with a real cursor, nor overwrite it with "__".
        conn = connect_sqlite(config.db_path)
        conn.execute("UPDATE channels SET last_guid = '__' WHERE id = ?", (CHANNEL_ID,))
        conn.execute("DELETE FROM digest_outbox WHERE user_telegram_id = ?", (FREE_C,))
        conn.commit()
        conn.close()
        before = _cursor(FREE_C)
        updater.flag_nosubs_for_digest({FREE_C: _pgd(3)}, "__", "x", CHANNEL_ID)
        _assert_eq(digest_outbox.get_row(FREE_C, database=config.db_path), None,
                   "empty channel latest: no reminder")
        _assert_eq(_cursor(FREE_C), before, "empty channel latest: cursor kept")
        FEED["script"] = False

        # Same episode, new id: the host re-renders Tuesday's pubDate as GMT
        # (the prod case: "+0300" vs "GMT"). Free listeners are not told
        # "new episodes are out", neither on the full parse nor on the 304
        # after it; payers are not re-sent.
        FEED["version"] = 2
        _setup(feed_url)
        runtime_kv.delete_kv("feed_refetch_%s" % CHANNEL_ID, database=config.db_path)
        _circle()  # Tuesday: payers get it, C is reminded
        conn = connect_sqlite(config.db_path)
        conn.execute("DELETE FROM digest_outbox WHERE user_telegram_id = ?", (FREE_C,))
        conn.commit()
        conn.close()
        FEED["redate"] = True
        sent, requests = _circle()
        _assert_eq(requests, ["200 conditional"], "the host changed the feed")
        _assert_eq(sent, [], "re-dated episode is not re-sent")
        _assert_eq(digest_outbox.get_row(FREE_C, database=config.db_path), None,
                   "re-dated episode: no 'new episodes' for free listeners")
        sent, requests = _circle()
        _assert_eq(requests, ["304"], "unchanged since")
        _assert_eq(digest_outbox.get_row(FREE_C, database=config.db_path), None,
                   "304 after it: channel id differs from the cursor, dates do not")
        FEED["redate"] = False

        # get_strped_datetime answers 1970-01-01 for junk: an unparseable
        # channel date is "unknown" (ids decide), not "older than everything".
        _assert_eq(updater._when("list-view-date"), None, "junk date is unknown")
        updater.flag_nosubs_for_digest(
            {FREE_C: "old-id"}, "new-id", "x", CHANNEL_ID,
            cursor_dates={FREE_C: "2026-09-29T23:00:00+0000"},
            latest_at=updater._when("list-view-date"))
        _assert_eq(digest_outbox.get_row(FREE_C, database=config.db_path) is not None, True,
                   "unknown channel date: a different id still reminds, as before")

        # A stable feed failure pauses polling, never the listener's preference
        # or cursor. The recovery job swaps URL/validators; the next circle
        # catches up through its normal per-chat outbox path.
        from unittest.mock import patch
        from app.jobs.feed_recovery import process_one
        from db import feed_recovery, listening
        FEED['version'] = 2
        _setup('https://old.example/rss')
        feed_recovery.note_ok(CHANNEL_ID)
        with patch.object(updater.app.service.podcast.podcast, 'fetch_channel_feed', return_value=(
                False, {'failureReason':'gone'}, 'rss', 'https://old.example/rss')):
            for _ in range(3):
                _circle()
        _assert_eq(feed_recovery.statuses([CHANNEL_ID])[CHANNEL_ID]['paused'], 1,
                   'stable failure has a durable pause')
        conn = connect_sqlite(config.db_path)
        prefs = conn.execute('SELECT notify,last_guid FROM user_channel_cs ORDER BY user_telegram_id').fetchall()
        conn.close()
        _assert_eq([tuple(r) for r in prefs], [(1,_pgd(1))]*3,
                   'failure preserves every opt-in and cursor')
        process_one(lookup=lambda _: feed_url, validate=lambda url: url == feed_url)
        # RSS-only feeds have no iTunes id: they are rechecked at their stored
        # URL. Simulate the listed feed's catalogue move explicitly here.
        conn = connect_sqlite(config.db_path)
        conn.execute('UPDATE channels SET itunes_id=123456 WHERE id=?', (CHANNEL_ID,))
        conn.commit()
        conn.close()
        feed_recovery.enqueue(CHANNEL_ID, 'manual', manual=True, now=100000000000)
        process_one(lookup=lambda _: feed_url, validate=lambda url: url == feed_url, now=100000000001)
        sent, requests = _circle()
        _assert_eq(sent, [('Tuesday',[PAYER_A,PAYER_B])], 'repaired feed catches up for both payers')
        _assert_eq(listening.digest(FREE_C)[0]['title'], 'Tuesday', 'free digest has the actual new episode')
        with patch.object(updater.app.service.podcast.podcast, 'fetch_channel_feed', return_value=(
                False, {'failureReason':'unavailable'}, 'rss', feed_url)), \
                patch.object(updater, 'outer_sender', return_value=True):
            _manual_refresh(PAYER_A)
        state = feed_recovery.statuses([CHANNEL_ID])[CHANNEL_ID]
        _assert_eq((state['status'],state['paused']), ('pending',0),
                   'manual failure schedules recovery without pausing notifications')
        _assert_eq(_cursor(PAYER_A), _pgd(2), 'manual failure preserves the current cursor')

        # The digest bookmark is a side task: a locked database there must
        # not cost the circle its delivery, nor the free cursor its move.
        FEED['version'] = 1
        _setup(feed_url)
        _circle()
        FEED['version'] = 2
        locked = sqlite3.OperationalError('database is locked')
        with patch.object(updater, 'remember_latest', side_effect=locked), \
                patch.object(updater.listening, 'flag_digest', side_effect=locked):
            sent, requests = _circle()
        _assert_eq(sent, [('Tuesday',[PAYER_A,PAYER_B])], 'bookmark failure still delivers')
        _assert_eq(_cursor(FREE_C), _pgd(2), 'bookmark failure still moves the free cursor')

        # A www. address refused while the same one without www. answers (the
        # updater's retry): the address that answered is stored, the next
        # circle asks it first and the refusal is not repeated every hour.
        www_url = feed_url.replace("/feed.xml", "/www.feed.xml")
        FEED['version'] = 1
        FEED['www_refused'] = True
        _setup(www_url)
        sent, requests = _circle()
        _assert_eq((requests[0], requests[-1]), ('403', '200 full'), 'the refused www. address is retried without it')
        _assert_eq(SQLighter(config.db_path).get_channel(CHANNEL_ID)['rss_link'], feed_url,
                   'the address that answered is stored')
        FEED['version'] = 2
        sent, requests = _circle()
        _assert_eq((sent, requests), ([('Tuesday', [PAYER_A, PAYER_B])], ['200 conditional']),
                   'the next circle asks the stored address once and delivers')
        FEED['www_refused'] = False
        FEED['version'] = 1
        _setup(www_url)
        _circle()
        _assert_eq(SQLighter(config.db_path).get_channel(CHANNEL_ID)['rss_link'], www_url,
                   'a www. address that answers keeps it')
    finally:
        server.shutdown()
    print("all updater 304 checks passed")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""Durable send_outbox: rec/update jobs survive a process restart.

Uses a temporary file DB only — never opens production databases.
Run from the repo root: python db/test_send_outbox.py
"""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from db.sqliteAdapter import SQLighter  # noqa: E402
from app.core.sender import outbox  # noqa: E402


def _assert_eq(got, expected, label):
    if got != expected:
        raise AssertionError("%s: expected %r, got %r" % (label, expected, got))
    print("ok  %s = %r" % (label, got))


def _assert_true(got, label):
    if not got:
        raise AssertionError("%s: expected truthy, got %r" % (label, got))
    print("ok  %s" % label)


def _rec_job(chat_id=1001, link="https://example.com/ep.mp3", record_uniq_id='ep1'):
    return {
        'action': 'rec',
        'user_id': chat_id,
        'func_params': {
            'link': link,
            'chat_ids': {chat_id: {}},
            'utglangs': {chat_id: 'en'},
            'bitratestg': {chat_id: 64},
            'podcastInfo': {
                'id': 7,
                'title': 'Episode',
                'chName': 'Show',
                'recordUniqId': record_uniq_id,
            },
        },
    }


def _circle_job(channel_id=99, chat_ids=None, record_uniq_id='ep1'):
    if chat_ids is None:
        chat_ids = {1001: {}, 1002: {}}
    langs = {chat_id: 'en' for chat_id in chat_ids}
    bitrates = {chat_id: 64 for chat_id in chat_ids}
    return {
        'action': 'circle',
        'user_id': 'c%s' % channel_id,
        'func_params': {
            'link': 'https://example.com/c.mp3',
            'chat_ids': chat_ids,
            'utglangs': langs,
            'bitratestg': bitrates,
            'podcastInfo': {
                'id': channel_id,
                'title': 'Episode',
                'chName': 'Show',
                'recordUniqId': record_uniq_id,
            },
            'with_status_message': False,
            'consume_notify': True,
        },
    }


def _simulate_restart(db_path):
    """New SQLighter like a fresh process, then reclaim leased rows."""
    import db.sqliteAdapter as sqlite_adapter
    sqlite_adapter._send_outbox_ready.clear()
    sqlite_adapter._runtime_kv_ready.clear()
    sqlite_adapter._digest_outbox_ready.clear()
    sqlite_adapter._users_digest_ready.clear()
    sqlite_adapter._users_deleted_at_checked = False
    sqlite_adapter._channel_http_validators_checked = False
    outbox.clear_in_flight()
    db = SQLighter(db_path)
    try:
        tables = [
            row[0] for row in db.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()]
        _assert_true('send_outbox' in tables, "restart SQLighter sees send_outbox")
    finally:
        db.close()
    return outbox.reclaim(database=db_path, force=True)


def test_dispatch_without_balancer_stays_pending(db_path):
    recs_name = 'app.controller.builders.recsModule'
    _assert_true(
        recs_name not in sys.modules,
        "recsModule must not be imported by outbox tests")
    outbox_id = outbox.enqueue(
        _rec_job(chat_id=8008), database=db_path, dispatch=True)
    _assert_true(
        recs_name not in sys.modules,
        "dispatch=True must not import recsModule")
    row = outbox.get_row(outbox_id, database=db_path)
    _assert_eq(row['status'], 'pending', "no balancer: row stays pending")


def test_sqlighter_creates_table(db_path):
    db = SQLighter(db_path)
    try:
        names = [
            row[0] for row in db.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()]
        _assert_true('send_outbox' in names, "SQLighter creates send_outbox")
        _assert_true(
            'bot_runtime_kv' in names, "SQLighter creates bot_runtime_kv")
        _assert_true(
            'digest_outbox' in names, "SQLighter creates digest_outbox")
        columns = [
            row[1] for row in db.connection.execute(
                "PRAGMA table_info(send_outbox)").fetchall()]
        for required in (
                'id', 'created_at', 'action', 'user_id', 'payload_json',
                'status', 'attempts', 'leased_until', 'available_at'):
            _assert_true(required in columns, "column %s" % required)
    finally:
        db.close()


def test_enqueue_survives_restart(db_path):
    job = _rec_job(chat_id=1001, link="https://example.com/ep.mp3")
    outbox_id = outbox.enqueue(job, database=db_path, dispatch=False)
    _assert_true(outbox_id >= 1, "enqueue returned id")
    row = outbox.get_row(outbox_id, database=db_path)
    _assert_eq(row['status'], 'pending', "stored status before restart")
    _assert_eq(row['action'], 'rec', "stored action")

    _simulate_restart(db_path)
    claimed = outbox.claim(database=db_path)
    _assert_true(claimed is not None, "claim after restart returned a job")
    _assert_eq(claimed['outbox_id'], outbox_id, "same outbox id after restart")
    _assert_eq(claimed['action'], 'rec', "action after restart")
    _assert_eq(
        claimed['func_params']['link'], "https://example.com/ep.mp3",
        "link after restart")
    _assert_eq(
        claimed['func_params']['chat_ids'][1001], {},
        "chat_id map after restart")


def test_claim_done_not_claimed_again(db_path):
    outbox.enqueue(_rec_job(chat_id=2002), database=db_path, dispatch=False)
    first = outbox.claim(database=db_path)
    _assert_true(first is not None, "first claim")
    second = outbox.claim(database=db_path)
    _assert_eq(second, None, "leased row is not claimed again")

    outbox.mark_done(
        first['outbox_id'], database=db_path,
        attempts=first['outbox_attempts'])
    row = outbox.get_row(first['outbox_id'], database=db_path)
    _assert_eq(row['status'], 'done', "status after success")
    third = outbox.claim(database=db_path)
    _assert_eq(third, None, "done row is not claimed again")


def test_fail_or_retry_skips_done_row(db_path):
    """Crash after Telegram ACK but during file delete must not resend."""
    outbox_id = outbox.enqueue(
        _rec_job(chat_id=2102), database=db_path, dispatch=False)
    claimed = outbox.claim(database=db_path, outbox_id=outbox_id)
    outbox.mark_done(
        claimed['outbox_id'], database=db_path,
        attempts=claimed['outbox_attempts'])
    outcome = outbox.fail_or_retry(
        claimed['outbox_id'], error=RuntimeError("cleanup"),
        database=db_path, attempts=claimed['outbox_attempts'], dispatch=False)
    _assert_eq(outcome, 'skipped', "fail_or_retry ignores a done receipt")
    row = outbox.get_row(outbox_id, database=db_path)
    _assert_eq(row['status'], 'done', "stays done after cleanup crash")
    _assert_eq(outbox.claim(database=db_path), None, "done is not claimed")
    outbox.mark_done(
        claimed['outbox_id'], database=db_path,
        attempts=claimed['outbox_attempts'])
    row = outbox.get_row(outbox_id, database=db_path)
    _assert_eq(row['status'], 'done', "second mark_done is a no-op")


def test_crash_after_lease_reclaim(db_path):
    outbox_id = outbox.enqueue(
        _rec_job(chat_id=3003), database=db_path, dispatch=False)
    leased = outbox.claim(database=db_path, outbox_id=outbox_id)
    _assert_true(leased is not None, "claimed before crash")
    row = outbox.get_row(outbox_id, database=db_path)
    _assert_eq(row['status'], 'leased', "status after claim")

    # Lease still in the future: expired-only reclaim must leave it leased.
    expired_only = outbox.reclaim(database=db_path, force=False)
    _assert_eq(expired_only, 0, "unexpired lease is not reclaimed")
    row = outbox.get_row(outbox_id, database=db_path)
    _assert_eq(row['status'], 'leased', "still leased before expiry")

    db = SQLighter(db_path)
    try:
        db.cursor.execute(
            "UPDATE send_outbox SET leased_until = ? WHERE id = ?",
            ("2000-01-01T00:00:00Z", outbox_id))
        db.connection.commit()
    finally:
        db.close()

    # Live process still holds the job: do not reclaim even if the clock expired.
    skipped = outbox.reclaim(database=db_path, force=False)
    _assert_eq(skipped, 0, "in-flight expired lease is not reclaimed")
    row = outbox.get_row(outbox_id, database=db_path)
    _assert_eq(row['status'], 'leased', "still leased while in-flight")

    # Crash: in-memory set is gone, expired lease can be retried (at-least-once).
    outbox.clear_in_flight()
    n = outbox.reclaim(database=db_path, force=False)
    _assert_true(n >= 1, "expired lease reclaimed after crash")
    row = outbox.get_row(outbox_id, database=db_path)
    _assert_eq(row['status'], 'pending', "reclaim makes it pending again")

    claimed = outbox.claim(database=db_path)
    _assert_eq(claimed['outbox_id'], outbox_id, "reclaimed job can be claimed")


def test_heartbeat_renews_in_flight_lease(db_path):
    outbox_id = outbox.enqueue(
        _rec_job(chat_id=9009), database=db_path, dispatch=False)
    claimed = outbox.claim(database=db_path, outbox_id=outbox_id)
    _assert_true(claimed is not None, "claimed for heartbeat")
    db = SQLighter(db_path)
    try:
        db.cursor.execute(
            "UPDATE send_outbox SET leased_until = ? WHERE id = ?",
            ("2000-01-01T00:00:00Z", outbox_id))
        db.connection.commit()
    finally:
        db.close()
    n = outbox.heartbeat(database=db_path)
    _assert_true(n >= 1, "heartbeat renewed in-flight row")
    row = outbox.get_row(outbox_id, database=db_path)
    _assert_true(
        row['leased_until'] > "2000-01-01T00:00:00Z",
        "leased_until moved into the future")
    skipped = outbox.reclaim(database=db_path, force=False)
    _assert_eq(skipped, 0, "renewed lease is not reclaimed")
    outbox.mark_done(
        outbox_id, database=db_path, attempts=claimed['outbox_attempts'])


def test_payload_json_round_trip(db_path):
    chat_id = 4004
    link = "https://cdn.example.com/audio.mp3"
    outbox_id = outbox.enqueue(
        _rec_job(chat_id=chat_id, link=link),
        database=db_path, dispatch=False)
    row = outbox.get_row(outbox_id, database=db_path)
    payload = json.loads(row['payload_json'])
    _assert_eq(payload['func_params']['link'], link, "stored link")
    _assert_true(
        str(chat_id) in payload['func_params']['chat_ids'],
        "stored chat_ids uses JSON string keys")

    claimed = outbox.claim(database=db_path, outbox_id=outbox_id)
    _assert_eq(claimed['func_params']['link'], link, "round-trip link")
    _assert_eq(
        claimed['user_id'], chat_id, "round-trip user_id as int")
    _assert_eq(
        claimed['func_params']['chat_ids'][chat_id], {},
        "round-trip chat_id key as int")
    _assert_eq(
        claimed['func_params']['utglangs'][chat_id], 'en',
        "round-trip utglangs")


def test_update_payload_drops_telegram_objects(db_path):
    class FakeCallback(object):
        def __init__(self):
            self.id = "cb"

    chat_id = 5005
    outbox_id = outbox.enqueue({
        'action': 'update',
        'user_id': chat_id,
        'bot': object(),
        'func_params': {
            'data': {
                'chat_id': chat_id,
                'language_code': 'ru',
                'callback': FakeCallback(),
                'message': FakeCallback(),
                'go_back_action': lambda: None,
            },
            'is_user_have_bot_subscription': True,
        },
    }, database=db_path, dispatch=False)
    row = outbox.get_row(outbox_id, database=db_path)
    payload = json.loads(row['payload_json'])
    stored = payload['func_params']
    _assert_eq(stored['chat_id'], chat_id, "update chat_id")
    _assert_eq(stored['language_code'], 'ru', "update language_code")
    _assert_eq(
        stored['is_user_have_bot_subscription'], True,
        "update subscription flag")
    _assert_true('callback' not in stored, "callback not persisted")
    _assert_true('data' not in stored, "ControllerParams not persisted")

    claimed = outbox.claim(database=db_path, outbox_id=outbox_id)
    data = claimed['func_params']['data']
    _assert_eq(data['chat_id'], chat_id, "reconstructed chat_id")
    _assert_eq(data['language_code'], 'ru', "reconstructed language_code")
    _assert_eq(data['callback'], None, "callback is None after dequeue")
    _assert_eq(
        claimed['func_params']['is_user_have_bot_subscription'], True,
        "reconstructed subscription flag")


def test_claim_is_exclusive(db_path):
    outbox.enqueue(_rec_job(chat_id=6006), database=db_path, dispatch=False)
    results = [None, None]
    barrier = threading.Barrier(2)

    def worker(index):
        barrier.wait(timeout=5)
        results[index] = outbox.claim(database=db_path)

    threads = [
        threading.Thread(target=worker, args=(0,)),
        threading.Thread(target=worker, args=(1,)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
        if thread.is_alive():
            raise AssertionError("claim thread did not finish")
    got = [item for item in results if item is not None]
    _assert_eq(len(got), 1, "exactly one claim wins")


def test_max_attempts_marks_failed(db_path):
    outbox_id = outbox.enqueue(
        _rec_job(chat_id=7007), database=db_path, dispatch=False)
    last_outcome = None
    for _ in range(outbox.MAX_ATTEMPTS):
        claimed = outbox.claim(database=db_path, outbox_id=outbox_id)
        _assert_true(claimed is not None, "claim before max attempts")
        last_outcome = outbox.fail_or_retry(
            outbox_id, error=RuntimeError("boom"),
            database=db_path, attempts=claimed['outbox_attempts'],
            dispatch=False)
        if last_outcome == 'pending':
            # backoff is in the future; the next claim in this test should not wait
            db = SQLighter(db_path)
            try:
                db.cursor.execute(
                    "UPDATE send_outbox SET available_at = ? WHERE id = ?",
                    ("2000-01-01T00:00:00Z", outbox_id))
                db.connection.commit()
            finally:
                db.close()
    _assert_eq(last_outcome, 'failed', "failed after max attempts")
    row = outbox.get_row(outbox_id, database=db_path)
    _assert_eq(row['status'], 'failed', "row status failed")
    _assert_eq(
        outbox.claim(database=db_path, outbox_id=outbox_id), None,
        "failed row is not claimed")


def test_heartbeat_extends_lease(db_path):
    outbox_id = outbox.enqueue(
        _rec_job(chat_id=9009), database=db_path, dispatch=False)
    claimed = outbox.claim(database=db_path, outbox_id=outbox_id)
    _assert_true(claimed is not None, "claimed for heartbeat")
    before = outbox.get_row(outbox_id, database=db_path)['leased_until']
    n = outbox.heartbeat(database=db_path)
    _assert_true(n >= 1, "heartbeat renewed at least one lease")
    after = outbox.get_row(outbox_id, database=db_path)['leased_until']
    _assert_true(after >= before, "leased_until did not go backwards")
    outbox.mark_done(outbox_id, database=db_path, attempts=claimed['outbox_attempts'])


def test_lease_is_short(_db_path=None):
    _assert_true(
        outbox.LEASE_SECONDS <= 5 * 60, "lease is at most 5 minutes")
    _assert_true(
        outbox.HEARTBEAT_SECONDS < outbox.LEASE_SECONDS,
        "heartbeat is faster than the lease")
    _assert_true(
        outbox.TOUCH_MIN_INTERVAL_SECONDS < outbox.HEARTBEAT_SECONDS,
        "touch from the worker is at least as frequent as the belt loop")


def test_flood_wait_seconds(_db_path=None):
    _assert_eq(
        outbox.flood_wait_seconds(
            RuntimeError("Too Many Requests: retry after 37")),
        38, "bot api retry-after plus one")
    _assert_eq(
        outbox.flood_wait_seconds(
            RuntimeError("A wait of 10 seconds is required")),
        11, "telethon flood wait plus one")
    wrapped = outbox.OutboxRetryableError(
        RuntimeError("Too Many Requests: retry after 12"))
    _assert_eq(
        outbox.flood_wait_seconds(wrapped), 13,
        "OutboxRetryableError unwraps cause")
    _assert_eq(
        outbox.flood_wait_seconds(RuntimeError("chat not found")),
        None, "non-flood is None")

    class _DiskBusy(Exception):
        retry_after_seconds = 60
    _assert_eq(
        outbox.flood_wait_seconds(outbox.OutboxRetryableError(_DiskBusy())), 60,
        "cause retry_after_seconds (disk budget) sets the delay")
    _assert_eq(
        outbox._retry_delay(1, outbox.OutboxRetryableError(_DiskBusy())), 60,
        "disk wait is not the 2s backoff")

    class _HostWait(Exception):
        def __init__(self, seconds):
            super().__init__("429 Client Error: Too Many Requests for url: https://cdn.example/ep.mp3")
            self.response = type('Response', (), {'headers': {'Retry-After': str(seconds)}})()
    _assert_eq(
        outbox._retry_delay(1, _HostWait(300)), 300,
        "the episode host's Retry-After sets the delay, not the 2s backoff")
    _assert_eq(
        (outbox._is_terminal_rec_error(_HostWait(300)), outbox._is_terminal_rec_error(_HostWait(8 * 86400))),
        (False, True), "a host wait of a week fails the row at once, minutes retry")


def test_touch_renews_one_lease(db_path):
    first_id = outbox.enqueue(
        _rec_job(chat_id=9101), database=db_path, dispatch=False)
    second_id = outbox.enqueue(
        _rec_job(chat_id=9102), database=db_path, dispatch=False)
    first = outbox.claim(database=db_path, outbox_id=first_id)
    second = outbox.claim(database=db_path, outbox_id=second_id)
    db = SQLighter(db_path)
    try:
        db.cursor.execute(
            "UPDATE send_outbox SET leased_until = ? WHERE id IN (?, ?)",
            ("2000-01-01T00:00:00Z", first_id, second_id))
        db.connection.commit()
    finally:
        db.close()
    n = outbox.touch(
        first_id, database=db_path, attempts=first['outbox_attempts'])
    _assert_eq(n, 1, "touch updated one row")
    first_row = outbox.get_row(first_id, database=db_path)
    second_row = outbox.get_row(second_id, database=db_path)
    _assert_true(
        first_row['leased_until'] > "2000-01-01T00:00:00Z",
        "touched row moved into the future")
    _assert_eq(
        second_row['leased_until'], "2000-01-01T00:00:00Z",
        "untouched row stayed expired")
    outbox.mark_done(
        first_id, database=db_path, attempts=first['outbox_attempts'])
    n = outbox.touch(
        first_id, database=db_path, attempts=first['outbox_attempts'])
    _assert_eq(n, 0, "touch of a done row is a no-op")
    outbox.mark_done(
        second_id, database=db_path, attempts=second['outbox_attempts'])


def test_fail_or_retry_uses_telegram_retry_after(db_path):
    outbox_id = outbox.enqueue(
        _rec_job(chat_id=9202), database=db_path, dispatch=False)
    claimed = outbox.claim(database=db_path, outbox_id=outbox_id)
    before = outbox.now_iso()
    outcome = outbox.fail_or_retry(
        outbox_id,
        error=RuntimeError("Too Many Requests: retry after 37"),
        database=db_path, attempts=claimed['outbox_attempts'],
        dispatch=False)
    _assert_eq(outcome, 'pending', "429 goes back to pending")
    row = outbox.get_row(outbox_id, database=db_path)
    _assert_eq(row['status'], 'pending', "row is pending")
    _assert_true(
        row['available_at'] > before,
        "available_at is in the future")
    claimed_early = outbox.claim(database=db_path, outbox_id=outbox_id)
    _assert_eq(claimed_early, None, "not claimable before retry-after")


def test_force_reclaim_after_restart(db_path):
    outbox_id = outbox.enqueue(
        _rec_job(chat_id=9010), database=db_path, dispatch=False)
    outbox.claim(database=db_path, outbox_id=outbox_id)
    _simulate_restart(db_path)
    row = outbox.get_row(outbox_id, database=db_path)
    _assert_eq(row['status'], 'pending', "force reclaim on restart")
    claimed = outbox.claim(database=db_path)
    _assert_eq(claimed['outbox_id'], outbox_id, "restarted job is claimable")


def test_rec_payload_circle_flags(db_path):
    outbox_id = outbox.enqueue({
        'action': 'rec',
        'user_id': 'c42',
        'func_params': {
            'link': 'https://example.com/ep.mp3',
            'chat_ids': {1001: {'silent': True}, 1002: {}},
            'utglangs': {1001: 'ru', 1002: 'en'},
            'bitratestg': {1001: 64, 1002: 128},
            'podcastInfo': {'id': 42, 'title': 'Ep', 'recordUniqId': 'g1'},
            'with_status_message': False,
            'consume_notify': True,
        },
    }, database=db_path, dispatch=False)
    claimed = outbox.claim(database=db_path, outbox_id=outbox_id)
    params = claimed['func_params']
    _assert_eq(params['with_status_message'], False, "no status toast")
    _assert_eq(params['consume_notify'], True, "circle consumes notify")
    _assert_eq(claimed['user_id'], 'c42', "circle user_id stays a string")
    _assert_eq(params['chat_ids'][1001]['silent'], True, "chat params kept")


def test_old_rec_payload_defaults_to_click(db_path):
    claimed_params = outbox.func_params_from_storage('rec', {
        'link': 'https://example.com/ep.mp3',
        'chat_ids': {'1001': {}},
        'utglangs': {'1001': 'en'},
        'bitratestg': {'1001': 64},
        'podcastInfo': {},
    })
    _assert_eq(
        claimed_params['with_status_message'], True,
        "legacy rec still shows status")
    _assert_eq(
        claimed_params['consume_notify'], False,
        "legacy rec does not consume notify")


def test_update_rec_recipients_shrinks_chats(db_path):
    outbox_id = outbox.enqueue({
        'action': 'rec',
        'user_id': 'c7',
        'func_params': {
            'link': 'https://example.com/ep.mp3',
            'chat_ids': {11: {}, 12: {}, 13: {}},
            'utglangs': {11: 'en', 12: 'ru', 13: 'en'},
            'bitratestg': {11: 64, 12: 64, 13: 64},
            'podcastInfo': {'recordUniqId': 'ep7'},
            'with_status_message': False,
            'consume_notify': True,
        },
    }, database=db_path, dispatch=False)
    claimed = outbox.claim(database=db_path, outbox_id=outbox_id)
    n = outbox.update_rec_recipients(
        outbox_id,
        {12: {}, 13: {}},
        utglangs={12: 'ru', 13: 'en'},
        bitratestg={12: 64, 13: 64},
        database=db_path, attempts=claimed['outbox_attempts'])
    _assert_eq(n, 1, "recipients updated")
    row = outbox.get_row(outbox_id, database=db_path)
    payload = json.loads(row['payload_json'])
    chats = payload['func_params']['chat_ids']
    _assert_eq(sorted(int(k) for k in chats), [12, 13], "delivered chat dropped")
    _assert_true('11' not in chats, "ack'd chat gone")
    outbox.fail_or_retry(
        outbox_id, error=RuntimeError("Too Many Requests: retry after 1"),
        database=db_path, attempts=claimed['outbox_attempts'], dispatch=False)
    db = SQLighter(db_path)
    try:
        db.cursor.execute(
            "UPDATE send_outbox SET available_at = ? WHERE id = ?",
            ("2000-01-01T00:00:00Z", outbox_id))
        db.connection.commit()
    finally:
        db.close()
    again = outbox.claim(database=db_path, outbox_id=outbox_id)
    _assert_eq(
        sorted(again['func_params']['chat_ids']),
        [12, 13], "retry loads remaining chats")
    n = outbox.update_rec_recipients(
        outbox_id, {12: {}}, database=db_path, attempts=0)
    _assert_eq(n, 0, "wrong attempts does not shrink")


def _set_created_at(db_path, outbox_id, created_at):
    db = SQLighter(db_path)
    try:
        db.cursor.execute(
            "UPDATE send_outbox SET created_at = ? WHERE id = ?",
            (created_at, outbox_id))
        db.connection.commit()
    finally:
        db.close()


def _expire_lease(db_path, outbox_id):
    db = SQLighter(db_path)
    try:
        db.cursor.execute(
            "UPDATE send_outbox SET leased_until = ? WHERE id = ?",
            ("2000-01-01T00:00:00Z", outbox_id))
        db.connection.commit()
    finally:
        db.close()


def test_stalled_job_is_released_and_retried(db_path):
    """A worker stuck on a call that never returns: heartbeat used to renew
    its lease for as long as the process lived, so the row (and the user's
    place in the pool) stayed taken and MAX_ATTEMPTS never counted."""
    outbox_id = outbox.enqueue(
        _rec_job(chat_id=7101), database=db_path, dispatch=False)
    stuck = outbox.claim(database=db_path, action='rec')
    _assert_eq(stuck['outbox_id'], outbox_id, "claimed by the worker that gets stuck")
    _assert_eq(outbox.release_stalled(database=db_path), [], "a fresh claim is live")
    later = time.monotonic() + outbox.STALL_SECONDS + 1
    _assert_eq(outbox.release_stalled(database=db_path, now=later), [outbox_id],
               "no progress for STALL_SECONDS: released")
    _expire_lease(db_path, outbox_id)
    _assert_eq(outbox.heartbeat(database=db_path, now=later), 0,
               "heartbeat no longer renews it")
    _assert_eq(outbox.reclaim(database=db_path, force=False), 1,
               "its lease expires and the row is reclaimed")
    retry = outbox.claim(database=db_path, action='rec')
    _assert_eq((retry['outbox_id'], retry['outbox_attempts']), (outbox_id, 2),
               "another worker retries it, attempts count")
    outbox.mark_done(outbox_id, database=db_path, attempts=stuck['outbox_attempts'])
    _assert_eq(outbox.get_row(outbox_id, database=db_path)['status'], 'leased',
               "the stuck call returning late changes nothing")
    _assert_eq(outbox.release_stalled(database=db_path), [],
               "the retry is held (the late call did not drop it)")
    outbox.mark_done(outbox_id, database=db_path, attempts=retry['outbox_attempts'])
    _assert_eq(outbox.get_row(outbox_id, database=db_path)['status'], 'done',
               "the retry completes it")


def test_touch_is_progress(db_path):
    outbox_id = outbox.enqueue(
        _rec_job(chat_id=7102), database=db_path, dispatch=False)
    job = outbox.claim(database=db_path, action='rec')
    key = (db_path, outbox_id)
    # claimed almost STALL_SECONDS ago, still downloading
    outbox._in_flight[key] = time.monotonic() - outbox.STALL_SECONDS + 5
    _assert_eq(outbox.touch(outbox_id, database=db_path, attempts=job['outbox_attempts']), 1,
               "a progress callback touches the row")
    _assert_eq(outbox.release_stalled(database=db_path, now=time.monotonic() + 10), [],
               "a touch restarts the clock: a long live download is not stuck")
    # released while silent, then the call comes back before the lease expired
    _assert_eq(outbox.release_stalled(
        database=db_path, now=time.monotonic() + outbox.STALL_SECONDS + 1), [outbox_id],
        "silent: released")
    outbox.touch(outbox_id, database=db_path, attempts=job['outbox_attempts'])
    _expire_lease(db_path, outbox_id)
    _assert_eq(outbox.heartbeat(database=db_path), 1,
               "a job that came back is covered by heartbeat again")
    _assert_eq(outbox.reclaim(database=db_path, force=False), 0, "and is not reclaimed")
    outbox.mark_done(outbox_id, database=db_path, attempts=job['outbox_attempts'])
    _assert_eq(outbox.touch(outbox_id, database=db_path, attempts=job['outbox_attempts']), 0,
               "touch after done is a no-op")
    _assert_eq(key in outbox._in_flight, False, "and does not hold the row again")


def test_claim_circle_oldest_first(db_path):
    """Circle: one row per episode, one in flight per channel. Newest first
    sent a catch-up out of order and let new rows pass an old one forever."""
    first = outbox.enqueue(
        _circle_job(channel_id=61, chat_ids={1: {}}, record_uniq_id='e1'),
        database=db_path, dispatch=False)
    second = outbox.enqueue(
        _circle_job(channel_id=61, chat_ids={1: {}}, record_uniq_id='e2'),
        database=db_path, dispatch=False)
    other = outbox.enqueue(
        _circle_job(channel_id=62, chat_ids={2: {}}, record_uniq_id='x1'),
        database=db_path, dispatch=False)
    _set_created_at(db_path, first, "2026-01-01T00:00:00Z")
    _set_created_at(db_path, second, "2026-01-01T00:00:01Z")
    _set_created_at(db_path, other, "2026-01-01T00:00:02Z")
    got = outbox.claim(database=db_path, action='circle')
    _assert_eq(got['outbox_id'], first, "oldest circle row first")
    got_other = outbox.claim(database=db_path, action='circle')
    _assert_eq(got_other['outbox_id'], other, "its channel is busy: the next channel")
    outbox.mark_done(first, database=db_path, attempts=got['outbox_attempts'])
    got_second = outbox.claim(database=db_path, action='circle')
    _assert_eq(got_second['outbox_id'], second, "then that channel's next episode, in order")
    clicks = [outbox.enqueue(_rec_job(chat_id=chat_id), database=db_path, dispatch=False)
              for chat_id in (7201, 7202)]
    _set_created_at(db_path, clicks[0], "2026-01-01T00:00:00Z")
    _set_created_at(db_path, clicks[1], "2026-01-01T00:00:05Z")
    _assert_eq(outbox.claim(database=db_path, action='rec')['outbox_id'], clicks[1],
               "clicks stay newest first")


def _set_status(db_path, outbox_id, status):
    db = SQLighter(db_path)
    try:
        db.cursor.execute(
            "UPDATE send_outbox SET status = ? WHERE id = ?",
            (status, outbox_id))
        db.connection.commit()
    finally:
        db.close()


def test_purge_keep_days(_db_path=None):
    _assert_true(outbox.DONE_KEEP_DAYS >= 1, "done rows kept at least a day")
    _assert_true(
        outbox.FAILED_KEEP_DAYS >= outbox.DONE_KEEP_DAYS,
        "failed rows kept at least as long as done")
    try:
        outbox.purge_old(done_after_days=0)
    except ValueError:
        print("ok  purge refuses keep days below 1")
    else:
        raise AssertionError("keep days 0 must be rejected")


def test_purge_keeps_failed_longer(db_path):
    ten_days_ago = outbox.iso_before(10)
    done_id = outbox.enqueue(
        _rec_job(chat_id=9311), database=db_path, dispatch=False)
    failed_id = outbox.enqueue(
        _rec_job(chat_id=9312), database=db_path, dispatch=False)
    _set_status(db_path, done_id, 'done')
    _set_status(db_path, failed_id, 'failed')
    _set_created_at(db_path, done_id, ten_days_ago)
    _set_created_at(db_path, failed_id, ten_days_ago)
    counts = outbox.purge_old(database=db_path)
    _assert_eq(counts['done'], 1, "10-day-old done deleted")
    _assert_eq(counts['failed'], 0, "10-day-old failed kept")
    _assert_eq(
        outbox.get_row(done_id, database=db_path), None, "done gone")
    _assert_eq(
        outbox.get_row(failed_id, database=db_path)['status'],
        'failed', "failed still there")


def test_purge_old_leaves_live_rows(db_path):
    ancient = "2000-01-01T00:00:00Z"
    recent = outbox.now_iso()
    old_done = outbox.enqueue(
        _rec_job(chat_id=9301), database=db_path, dispatch=False)
    new_done = outbox.enqueue(
        _rec_job(chat_id=9302), database=db_path, dispatch=False)
    old_failed = outbox.enqueue(
        _rec_job(chat_id=9303), database=db_path, dispatch=False)
    new_failed = outbox.enqueue(
        _rec_job(chat_id=9304), database=db_path, dispatch=False)
    old_pending = outbox.enqueue(
        _rec_job(chat_id=9305), database=db_path, dispatch=False)
    old_leased = outbox.enqueue(
        _rec_job(chat_id=9306), database=db_path, dispatch=False)
    outbox.claim(database=db_path, outbox_id=old_leased)

    _set_status(db_path, old_done, 'done')
    _set_status(db_path, new_done, 'done')
    _set_status(db_path, old_failed, 'failed')
    _set_status(db_path, new_failed, 'failed')
    _set_created_at(db_path, old_done, ancient)
    _set_created_at(db_path, old_failed, ancient)
    _set_created_at(db_path, old_pending, ancient)
    _set_created_at(db_path, old_leased, ancient)
    _set_created_at(db_path, new_done, recent)
    _set_created_at(db_path, new_failed, recent)

    counts = outbox.purge_old(database=db_path)
    _assert_eq(counts['done'], 1, "one old done row deleted")
    _assert_eq(counts['failed'], 1, "one old failed row deleted")
    _assert_eq(
        outbox.get_row(old_done, database=db_path), None, "old done gone")
    _assert_eq(
        outbox.get_row(old_failed, database=db_path), None, "old failed gone")
    _assert_eq(
        outbox.get_row(new_done, database=db_path)['status'],
        'done', "recent done kept")
    _assert_eq(
        outbox.get_row(new_failed, database=db_path)['status'],
        'failed', "recent failed kept")
    _assert_eq(
        outbox.get_row(old_pending, database=db_path)['status'],
        'pending', "ancient pending kept")
    _assert_eq(
        outbox.get_row(old_leased, database=db_path)['status'],
        'leased', "ancient leased kept")
    claimed = outbox.claim(database=db_path, outbox_id=old_pending)
    _assert_eq(
        claimed['outbox_id'], old_pending, "pending still claimable after purge")


def test_rec_recipient_chat_ids_for_circle_job(db_path):
    outbox_id = outbox.enqueue({
        'action': 'rec',
        'user_id': 'c11019',
        'func_params': {
            'link': 'https://example.com/ep.mp3',
            'chat_ids': {878025719: {}},
            'utglangs': {878025719: 'ru'},
            'bitratestg': {878025719: 64},
            'podcastInfo': {
                'id': 11019,
                'title': 'Episode',
                'chName': 'Show',
                'channelLink': 'https://example.com/show',
            },
            'with_status_message': False,
            'consume_notify': True,
        },
    }, database=db_path, dispatch=False)
    row = outbox.get_row(outbox_id, database=db_path)
    _assert_eq(
        outbox.rec_recipient_chat_ids(row), [878025719],
        "circle job listeners, not c11019")


def test_fail_or_retry_timeout_is_terminal(db_path):
    outbox_id = outbox.enqueue(
        _rec_job(chat_id=8008), database=db_path, dispatch=False)
    claimed = outbox.claim(database=db_path, outbox_id=outbox_id)
    timeout = RuntimeError(
        "HTTPSConnectionPool(host='m.cdn.firstory.me', port=443): "
        "Max retries exceeded with url: /x.mp3 "
        "(Caused by ReadTimeoutError(Read timed out. (read timeout=30)))")
    outcome = outbox.fail_or_retry(
        outbox_id, error=timeout, database=db_path,
        attempts=claimed['outbox_attempts'], dispatch=False)
    _assert_eq(outcome, 'failed', "cdn timeout fails the row")
    row = outbox.get_row(outbox_id, database=db_path)
    _assert_eq(row['status'], 'failed', "status failed after timeout")
    _assert_eq(
        outbox.claim(database=db_path, outbox_id=outbox_id), None,
        "failed timeout row is not claimed")


def test_audio_error_classification(_db_path=None):
    from lib.telegram.general.errors import (
        audio_source_gone, request_entity_too_large)
    _assert_true(
        audio_source_gone(RuntimeError(
            "404 Client Error: Not Found for url: https://x/a.mp3")),
        "http 404 is gone")
    _assert_true(
        audio_source_gone(RuntimeError(
            "HTTPSConnectionPool(host='m.cdn.firstory.me', port=443): "
            "Max retries exceeded (Caused by ReadTimeoutError("
            "Read timed out. (read timeout=30)))")),
        "cdn read timeout is gone")
    _assert_true(
        audio_source_gone(RuntimeError(
            "Bad Request: failed to get HTTP URL content")),
        "telegram url fetch fail is gone")
    _assert_true(
        request_entity_too_large(RuntimeError(
            "Error code: 413. Description: Request Entity Too Large")),
        "bot api 413 is too large")
    _assert_eq(
        request_entity_too_large(RuntimeError(
            "Bad Request: file must be non-empty")),
        False, "empty-file 400 is not 413")
    _assert_eq(
        request_entity_too_large(RuntimeError(
            "A wait of 4130 seconds is required (caused by SendMediaRequest)")),
        False, "413 inside a number is not 413")


def test_claim_prefers_fresh_user_over_circle_and_old(db_path):
    circle_id = outbox.enqueue(
        _circle_job(channel_id=99, chat_ids={1: {}}, record_uniq_id='c-old'),
        database=db_path, dispatch=False)
    old_id = outbox.enqueue(
        _rec_job(chat_id=11), database=db_path, dispatch=False)
    _set_created_at(db_path, old_id, "2020-01-01T00:00:00Z")
    _set_created_at(db_path, circle_id, "2020-01-01T00:00:01Z")
    fresh_id = outbox.enqueue(
        _rec_job(chat_id=22), database=db_path, dispatch=False)
    claimed = outbox.claim(database=db_path)
    _assert_eq(claimed['outbox_id'], fresh_id, "fresh click first")
    claimed = outbox.claim(database=db_path)
    _assert_eq(claimed['outbox_id'], old_id, "old click before circle")
    claimed = outbox.claim(database=db_path)
    _assert_eq(claimed['outbox_id'], circle_id, "circle last")


def test_claim_action_filter(db_path):
    rec_id = outbox.enqueue(
        _rec_job(chat_id=31), database=db_path, dispatch=False)
    upd_id = outbox.enqueue({
        'action': 'update',
        'user_id': 31,
        'func_params': {'chat_id': 31, 'language_code': 'en'},
    }, database=db_path, dispatch=False)
    claimed = outbox.claim(database=db_path, action='update')
    _assert_eq(claimed['outbox_id'], upd_id, "update claim skips rec")
    claimed = outbox.claim(database=db_path, action='rec')
    _assert_eq(claimed['outbox_id'], rec_id, "rec claim skips update")
    circle_id = outbox.enqueue(
        _circle_job(channel_id=31, chat_ids={31: {}}, record_uniq_id='c31'),
        database=db_path, dispatch=False)
    claimed = outbox.claim(database=db_path, action='rec')
    _assert_eq(claimed, None, "rec pool does not take circle")
    claimed = outbox.claim(database=db_path, action='circle')
    _assert_eq(claimed['outbox_id'], circle_id, "circle pool takes circle")


def test_claim_skips_exhausted(db_path):
    dead_id = outbox.enqueue(
        _rec_job(chat_id=41), database=db_path, dispatch=False)
    live_id = outbox.enqueue(
        _rec_job(chat_id=42), database=db_path, dispatch=False)
    db = SQLighter(db_path)
    try:
        db.cursor.execute(
            "UPDATE send_outbox SET attempts = ? WHERE id = ?",
            (outbox.MAX_ATTEMPTS, dead_id))
        db.connection.commit()
    finally:
        db.close()
    _set_created_at(db_path, live_id, "2020-01-01T00:00:00Z")
    claimed = outbox.claim(database=db_path)
    _assert_eq(claimed['outbox_id'], live_id, "exhausted not claimed")
    n = outbox.fail_exhausted(database=db_path)
    _assert_eq(n, 1, "one exhausted failed")
    _assert_eq(
        outbox.get_row(dead_id, database=db_path)['status'],
        'failed', "dead is failed")


def test_clean_old_outbox_job(db_path):
    from app.jobs import clean_old_data
    old_done = outbox.enqueue(
        _rec_job(chat_id=9401), database=db_path, dispatch=False)
    _set_status(db_path, old_done, 'done')
    _set_created_at(db_path, old_done, "2000-01-01T00:00:00Z")
    counts = clean_old_data.clean_old_outbox(database=db_path)
    _assert_eq(counts['done'], 1, "daily job deletes old done")
    _assert_eq(
        outbox.get_row(old_done, database=db_path), None,
        "daily job removed the row")


def test_claim_one_lease_per_user(db_path):
    busy = outbox.enqueue(
        _rec_job(chat_id=801, record_uniq_id='a-new'),
        database=db_path, dispatch=False)
    waiting = outbox.enqueue(
        _rec_job(chat_id=801, record_uniq_id='a-old'),
        database=db_path, dispatch=False)
    other = outbox.enqueue(
        _rec_job(chat_id=802, record_uniq_id='b'),
        database=db_path, dispatch=False)
    _set_created_at(db_path, waiting, "2020-01-01T00:00:00Z")
    _set_created_at(db_path, other, "2021-01-01T00:00:00Z")
    _set_created_at(db_path, busy, "2022-01-01T00:00:00Z")
    first = outbox.claim(database=db_path, action='rec')
    _assert_eq(first['outbox_id'], busy, "newest click for user 801")
    second = outbox.claim(database=db_path, action='rec')
    _assert_eq(second['outbox_id'], other, "other user, not 801's second file")
    third = outbox.claim(database=db_path, action='rec')
    _assert_eq(third, None, "801 still holds the rec slot")
    outbox.mark_done(
        busy, database=db_path, attempts=first['outbox_attempts'])
    third = outbox.claim(database=db_path, action='rec')
    _assert_eq(third['outbox_id'], waiting, "801's next file after slot frees")
    upd_id = outbox.enqueue({
        'action': 'update',
        'user_id': 801,
        'func_params': {'chat_id': 801, 'language_code': 'en'},
    }, database=db_path, dispatch=False)
    claimed_upd = outbox.claim(database=db_path, action='update')
    _assert_eq(
        claimed_upd['outbox_id'], upd_id,
        "rec lease does not block that user's update")


def test_claim_rec_pool_skips_circle(db_path):
    circle_id = outbox.enqueue(
        _circle_job(channel_id=5, chat_ids={9: {}}, record_uniq_id='c-ep'),
        database=db_path, dispatch=False)
    claimed = outbox.claim(database=db_path, action='rec')
    _assert_eq(claimed, None, "rec workers skip circle jobs")
    user_id = outbox.enqueue(
        _rec_job(chat_id=9, record_uniq_id='c-ep'),
        database=db_path, dispatch=False)
    claimed = outbox.claim(database=db_path, action='rec')
    _assert_eq(claimed['outbox_id'], user_id, "rec workers take the click")
    _assert_eq(
        outbox.get_row(circle_id, database=db_path)['status'],
        'pending', "circle stayed pending for its own pool")


def test_legacy_c_star_rec_migrates_to_circle(db_path):
    conn = outbox._connect(db_path)
    try:
        conn.execute(
            "INSERT INTO send_outbox "
            "(created_at, action, user_id, payload_json, status, attempts, "
            "leased_until, available_at) "
            "VALUES ('2020-01-01T00:00:00Z', 'rec', 'c88', '{}', "
            "'pending', 0, NULL, '2020-01-01T00:00:00Z')")
    finally:
        conn.close()
    outbox._ready.clear()  # the fix runs once per process: the next one finds the row
    row = outbox.get_row(1, database=db_path)
    _assert_eq(row['action'], 'circle', "legacy c* rec becomes circle")
    claimed = outbox.claim(database=db_path, action='rec')
    _assert_eq(claimed, None, "migrated row is not in rec pool")
    claimed = outbox.claim(database=db_path, action='circle')
    _assert_eq(claimed['outbox_id'], 1, "migrated row is in circle pool")


def test_enqueue_user_rec_reuses_pending_not_done(db_path):
    first = outbox.enqueue_user_rec(
        _rec_job(chat_id=501, record_uniq_id='same-ep'),
        database=db_path, dispatch=False)
    second = outbox.enqueue_user_rec(
        _rec_job(chat_id=501, record_uniq_id='same-ep'),
        database=db_path, dispatch=False)
    _assert_eq(second, first, "pending click is not duplicated")
    claimed = outbox.claim(database=db_path, outbox_id=first)
    leased = outbox.enqueue_user_rec(
        _rec_job(chat_id=501, record_uniq_id='same-ep'),
        database=db_path, dispatch=False)
    _assert_eq(leased, first, "leased click is not duplicated")
    outbox.mark_done(
        first, database=db_path, attempts=claimed['outbox_attempts'])
    again = outbox.enqueue_user_rec(
        _rec_job(chat_id=501, record_uniq_id='same-ep'),
        database=db_path, dispatch=False)
    _assert_true(again != first, "done click can download again")
    _assert_eq(
        outbox.get_row(again, database=db_path)['status'],
        'pending', "re-download is a new pending row")


def test_enqueue_user_rec_after_failed(db_path):
    first = outbox.enqueue_user_rec(
        _rec_job(chat_id=502, record_uniq_id='fail-ep'),
        database=db_path, dispatch=False)
    _set_status(db_path, first, 'failed')
    again = outbox.enqueue_user_rec(
        _rec_job(chat_id=502, record_uniq_id='fail-ep'),
        database=db_path, dispatch=False)
    _assert_true(again != first, "failed click can download again")
    _assert_eq(
        outbox.get_row(again, database=db_path)['status'],
        'pending', "retry after failed is pending")


def test_enqueue_user_rec_drops_circle_recipient(db_path):
    circle_id = outbox.enqueue(
        _circle_job(
            channel_id=8, chat_ids={601: {}, 602: {}}, record_uniq_id='live-ep'),
        database=db_path, dispatch=False)
    user_id = outbox.enqueue_user_rec(
        _rec_job(chat_id=601, record_uniq_id='live-ep'),
        database=db_path, dispatch=False)
    row = outbox.get_row(circle_id, database=db_path)
    chats = outbox.rec_recipient_chat_ids(row)
    _assert_eq(chats, [602], "click removed from pending circle")
    _assert_eq(row['status'], 'pending', "circle still has another chat")
    other = outbox.enqueue_user_rec(
        _rec_job(chat_id=602, record_uniq_id='live-ep'),
        database=db_path, dispatch=False)
    row = outbox.get_row(circle_id, database=db_path)
    _assert_eq(row['status'], 'done', "empty circle job is done")
    _assert_eq(
        outbox.rec_recipient_chat_ids(row), [], "no listeners left")
    _assert_true(user_id != other, "two listeners get two user jobs")


def test_read_takes_no_write_lock(db_path):
    """An outbox read waits for no writer: the table's DDL and fix ran on every connection, and
    the fix's UPDATE took the write lock even when it matched nothing."""
    outbox._connect(db_path).close()  # the process's first connection makes the table
    writer = sqlite3.connect(db_path, timeout=0)
    writer.execute("BEGIN IMMEDIATE")  # another process mid-write
    real = outbox.connect_sqlite
    outbox.connect_sqlite = lambda database: real(database, timeout_seconds=0.2)
    try:
        started = time.monotonic()
        found = outbox.find_open_user_rec(5, "ep-1", database=db_path)
        _assert_eq(found, None, "the read answers while another process writes")
        _assert_eq(time.monotonic() - started < 0.15, True, "without waiting for its lock")
    finally:
        outbox.connect_sqlite = real
        writer.rollback()
        writer.close()


def main():
    tmpdir = tempfile.mkdtemp(prefix="yourcast_send_outbox_")
    cases = (
        test_dispatch_without_balancer_stays_pending,
        test_sqlighter_creates_table,
        test_enqueue_survives_restart,
        test_claim_done_not_claimed_again,
        test_fail_or_retry_skips_done_row,
        test_crash_after_lease_reclaim,
        test_heartbeat_renews_in_flight_lease,
        test_payload_json_round_trip,
        test_update_payload_drops_telegram_objects,
        test_claim_is_exclusive,
        test_max_attempts_marks_failed,
        test_heartbeat_extends_lease,
        test_lease_is_short,
        test_flood_wait_seconds,
        test_touch_renews_one_lease,
        test_fail_or_retry_uses_telegram_retry_after,
        test_fail_or_retry_timeout_is_terminal,
        test_force_reclaim_after_restart,
        test_rec_payload_circle_flags,
        test_old_rec_payload_defaults_to_click,
        test_update_rec_recipients_shrinks_chats,
        test_rec_recipient_chat_ids_for_circle_job,
        test_audio_error_classification,
        test_purge_keep_days,
        test_purge_old_leaves_live_rows,
        test_purge_keeps_failed_longer,
        test_claim_prefers_fresh_user_over_circle_and_old,
        test_claim_action_filter,
        test_claim_skips_exhausted,
        test_clean_old_outbox_job,
        test_claim_one_lease_per_user,
        test_claim_rec_pool_skips_circle,
        test_stalled_job_is_released_and_retried,
        test_touch_is_progress,
        test_claim_circle_oldest_first,
        test_legacy_c_star_rec_migrates_to_circle,
        test_enqueue_user_rec_reuses_pending_not_done,
        test_enqueue_user_rec_after_failed,
        test_enqueue_user_rec_drops_circle_recipient,
        test_read_takes_no_write_lock,
    )
    for index, case in enumerate(cases):
        path = os.path.join(tmpdir, "case_%d.db" % index)
        print("-- %s" % case.__name__)
        # Guard: tests must never point at the production database file.
        if os.path.abspath(path) == os.path.abspath(os.path.join(
                _ROOT, "db", "yourcast.db")):
            raise AssertionError("refusing to use production yourcast.db")
        case(path)
    print("all send_outbox checks passed")


if __name__ == "__main__":
    main()

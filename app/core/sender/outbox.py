# -*- coding: utf-8 -*-
"""Durable SQLite outbox for user-triggered rec/update send jobs.

The table is the source of truth. Workers claim one row when they are idle;
the in-memory queue must not hold the whole backlog. User clicks (`rec`) and
RSS circle (`circle`) are separate actions with separate worker pools, so
they scale independently. Fresh clicks are still claimed before leftover
legacy `c*` rows if any mixed `rec` jobs remain.

User rec is keyed by outbox status, not a forever "already sent" flag:
pending/leased for the same chat+episode is the in-flight click (do not
enqueue a second); done/failed means they may tap download again.

One user occupies at most one worker per action (the old user_threads
booking). Extra clicks from the same chat wait; they must not fill the
whole rec pool.

Lease is short (~5 min). The worker must touch() the row while it downloads
or sends. A job silent for STALL_SECONDS is let go (release_stalled) and
retried; the balancer gives its slot a fresh thread.
done is Telegram ACK; a 429 goes back to pending with available_at.
Old done/failed rows are deleted by purge_old(); pending and leased stay.
"""
import datetime
import json
import sqlite3
import sys
import threading
import time

import config
from config import db_path
from db.connection import connect_sqlite
from lib.tools.logger import logger
from lib.telegram.general.errors import audio_source_gone, enclosure_retry_after

# Short lease: the worker must touch() while downloading/sending.
# A dead worker then frees the row in minutes, not half an hour.
LEASE_SECONDS = 5 * 60
HEARTBEAT_SECONDS = 30
TOUCH_MIN_INTERVAL_SECONDS = 15
# No progress (claim or touch) this long: the worker is stuck on a call that
# never returns. Downloads and uploads touch() from their progress callback,
# a 429 releases the row instead of sleeping, so a live job is never this quiet.
STALL_SECONDS = 30 * 60
MAX_ATTEMPTS = 8
MAX_BACKOFF_SECONDS = 5 * 60
# Finished rows stay for a short window (debug / future idempotency), then go.
# pending and leased are never deleted.
DONE_KEEP_DAYS = 7
FAILED_KEEP_DAYS = 14
ACTIONS = ('rec', 'circle', 'update')
REC_SEND_ACTIONS = ('rec', 'circle')


class OutboxRetryableError(Exception):
    """Release the lease and retry later. Do not mark the job done.

    Used for Telegram 429 / FloodWait on a rec job: the row stays in sqlite
    with available_at, the worker does not sleep holding the lease.
    """

    def __init__(self, cause=None):
        self.cause = cause
        if cause is None:
            super().__init__("outbox retry")
        else:
            super().__init__(str(cause))


CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS send_outbox (
    id INTEGER PRIMARY KEY,
    created_at TEXT,
    action TEXT NOT NULL,
    user_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    leased_until TEXT NULL,
    available_at TEXT NOT NULL
)
"""

CREATE_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS send_outbox_claim_idx
    ON send_outbox (status, available_at, id)
"""

_timers_lock = threading.Lock()
_timers = []
_in_flight_lock = threading.Lock()
# (database_path, outbox_id) currently held by this process -> monotonic time
# of its last progress (claim or touch).
_in_flight = {}


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        '%Y-%m-%dT%H:%M:%SZ')


def iso_after(seconds):
    delta = datetime.timedelta(seconds=max(float(seconds), 0.0))
    when = datetime.datetime.now(datetime.timezone.utc) + delta
    return when.strftime('%Y-%m-%dT%H:%M:%SZ')


def _database(database):
    return db_path if database is None else database


def _inflight_add(database, outbox_id):
    """Claimed, or touched by the worker that holds it: progress now."""
    with _in_flight_lock:
        _in_flight[(_database(database), int(outbox_id))] = time.monotonic()


def _inflight_discard(database, outbox_id):
    with _in_flight_lock:
        _in_flight.pop((_database(database), int(outbox_id)), None)


def _inflight_ids(database):
    database = _database(database)
    with _in_flight_lock:
        return [oid for db, oid in _in_flight if db == database]


def clear_in_flight():
    """Drop the in-memory lease set. A new process starts empty; tests use this
    to simulate a crash without killing the interpreter."""
    with _in_flight_lock:
        _in_flight.clear()


_ensure_lock = threading.Lock()
_ready = set()


def ensure_table(connection, database=None):
    """The table, its index and the old circle rows' fix: once per process and database.

    It ran on every connection, reads too: the UPDATE takes the write lock even when it
    matches nothing, so every outbox read queued behind writers and blocked them.
    """
    key = None if database is None else _database(database)
    if key is not None and key in _ready:
        return
    with _ensure_lock:
        if key is not None and key in _ready:
            return
        connection.execute(CREATE_TABLE_SQL)
        connection.execute(CREATE_INDEX_SQL)
        # Pre-split circle jobs lived as rec + synthetic c{channelId}.
        connection.execute(
            "UPDATE send_outbox SET action = 'circle' "
            "WHERE action = 'rec' AND user_id GLOB 'c*'"
        )
        try:
            connection.commit()
        except sqlite3.OperationalError:
            # autocommit connections have nothing to commit
            pass
        if key is not None:
            _ready.add(key)


def _connect(database):
    database = _database(database)
    conn = connect_sqlite(database)
    conn.row_factory = sqlite3.Row
    conn.isolation_level = None
    ensure_table(conn, database)
    return conn


def _maybe_int(value):
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return value
    return value


def _jsonable(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return str(value)


def is_circle_user_id(user_id):
    """Circle rec jobs use synthetic user_id `c{channelId}`."""
    return str(user_id).startswith('c')


def _record_uniq_id_from_payload(payload):
    func_params = (payload or {}).get('func_params') or {}
    podcast_info = func_params.get('podcastInfo') or {}
    value = podcast_info.get('recordUniqId')
    if value in (None, '', 'None'):
        return None
    return str(value)


def rec_recipient_chat_ids(row):
    """Listener chats still on a rec job (not the synthetic c123 user_id)."""
    if not row:
        return []
    try:
        payload = json.loads(row.get('payload_json') or '{}')
    except (TypeError, ValueError):
        return []
    chats = (payload.get('func_params') or {}).get('chat_ids') or {}
    if isinstance(chats, dict):
        keys = chats.keys()
    elif isinstance(chats, list):
        keys = chats
    else:
        return []
    result = []
    for key in keys:
        chat_id = _maybe_int(key)
        if isinstance(chat_id, int):
            result.append(chat_id)
    return result


def _restore_id_map(value):
    if not isinstance(value, dict):
        return {}
    return {_maybe_int(key): item for key, item in value.items()}


def payload_for_storage(job):
    """JSON object stored in send_outbox.payload_json (no Telegram objects)."""
    action = job.get('action')
    if action not in ACTIONS:
        raise ValueError("outbox action must be 'rec', 'circle' or 'update', got %r" % (
            action,))
    user_id = job.get('user_id')
    if user_id is None:
        raise ValueError("outbox job is missing user_id")

    func_params = job.get('func_params') or {}
    if action in REC_SEND_ACTIONS:
        stored_params = {
            'link': func_params.get('link'),
            'chat_ids': _jsonable(func_params.get('chat_ids') or {}),
            'utglangs': _jsonable(func_params.get('utglangs') or {}),
            'bitratestg': _jsonable(func_params.get('bitratestg') or {}),
            'podcastInfo': _jsonable(func_params.get('podcastInfo') or {}),
            'with_status_message': bool(
                func_params.get('with_status_message', True)),
            'consume_notify': bool(func_params.get('consume_notify', False)),
        }
    else:
        data = func_params.get('data')
        chat_id = func_params.get('chat_id')
        language_code = func_params.get('language_code')
        if isinstance(data, dict):
            if chat_id is None:
                chat_id = data.get('chat_id', user_id)
            if language_code is None:
                language_code = data.get('language_code')
        elif data is not None:
            if chat_id is None:
                chat_id = getattr(data, 'chat_id', user_id)
            if language_code is None:
                language_code = getattr(data, 'language_code', None)
        elif chat_id is None:
            chat_id = user_id
        stored_params = {
            'chat_id': _maybe_int(chat_id),
            'language_code': language_code,
            'is_user_have_bot_subscription': bool(
                func_params.get('is_user_have_bot_subscription')),
        }

    return json.dumps({
        'action': action,
        'user_id': user_id,
        'func_params': stored_params,
    }, ensure_ascii=False)


def func_params_from_storage(action, stored_params):
    stored_params = stored_params or {}
    if action in REC_SEND_ACTIONS:
        return {
            'link': stored_params.get('link'),
            'chat_ids': _restore_id_map(stored_params.get('chat_ids')),
            'utglangs': _restore_id_map(stored_params.get('utglangs')),
            'bitratestg': _restore_id_map(stored_params.get('bitratestg')),
            'podcastInfo': stored_params.get('podcastInfo') or {},
            'with_status_message': bool(
                stored_params.get('with_status_message', True)),
            'consume_notify': bool(stored_params.get('consume_notify', False)),
        }

    chat_id = _maybe_int(stored_params.get('chat_id'))
    language_code = stored_params.get('language_code')
    return {
        'data': {
            'chat_id': chat_id,
            'language_code': language_code,
            'callback': None,
            'message': None,
        },
        'is_user_have_bot_subscription': bool(
            stored_params.get('is_user_have_bot_subscription')),
        'chat_id': chat_id,
        'language_code': language_code,
    }


def job_from_row(row):
    row = dict(row)
    payload = json.loads(row['payload_json'])
    action = row['action']
    return {
        'action': action,
        'user_id': _maybe_int(payload.get('user_id', row['user_id'])),
        'outbox_id': row['id'],
        'outbox_attempts': row['attempts'],
        'func_params': func_params_from_storage(
            action, payload.get('func_params')),
    }


def flood_wait_seconds(error):
    """Telegram retry-after, an enclosure host's Retry-After, or a cause's own retry_after_seconds, else None."""
    if error is None:
        return None
    if isinstance(error, OutboxRetryableError) and error.cause is not None:
        error = error.cause
    # Local back-pressure (disk budget) says when to come back.
    explicit = getattr(error, 'retry_after_seconds', None)
    if explicit:
        return int(explicit)
    # The episode's host asked to wait (429 Retry-After under an hour; longer is terminal).
    host_wait = enclosure_retry_after(error)
    if host_wait:
        return int(host_wait)
    from lib.telegram.general.errors import (
        get_timeout_from_error_bot, get_timeout_from_error_client)
    pause = get_timeout_from_error_bot(error)
    if not pause:
        pause = get_timeout_from_error_client(error)
    if pause:
        return int(pause)
    return None


def _retry_delay(attempts, error):
    pause = flood_wait_seconds(error)
    if pause:
        return pause
    return min(MAX_BACKOFF_SECONDS, 2 ** max(int(attempts), 1))


def _is_terminal_rec_error(error):
    """Dead enclosure/CDN: fail the row, do not burn MAX_ATTEMPTS."""
    return audio_source_gone(error)


def _recs_module():
    return sys.modules.get('app.controller.builders.recsModule')


def _balancer_ready():
    recs_module = _recs_module()
    if recs_module is None:
        return False
    balancer = getattr(recs_module, 't_podcast_sender', None)
    return bool(
        balancer is not None and getattr(balancer, 'outbox_ready', False))


def _nudge():
    """Ask the balancer to claim into idle workers. Do not claim here."""
    recs_module = _recs_module()
    if recs_module is None:
        return
    balancer = getattr(recs_module, 't_podcast_sender', None)
    if balancer is None:
        return
    try:
        balancer.main_queue.put({'action': 'drain'})
    except Exception as e:
        logger.err("outbox nudge failed:", e)


def _schedule_retry(outbox_id, delay, database):
    def _run():
        try:
            _nudge()
        except Exception as e:
            logger.err("outbox scheduled retry failed:", e)

    timer = threading.Timer(max(float(delay), 0.0), _run)
    timer.daemon = True
    with _timers_lock:
        _timers[:] = [item for item in _timers if item.is_alive()]
        _timers.append(timer)
    timer.start()


def enqueue(job, database=None, dispatch=True):
    """Insert a pending row. Idle workers claim it; do not pile the queue."""
    database = _database(database)
    payload_json = payload_for_storage(job)
    action = job['action']
    user_id = str(job['user_id'])
    created_at = now_iso()
    conn = _connect(database)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            cursor = conn.execute(
                "INSERT INTO send_outbox "
                "(created_at, action, user_id, payload_json, status, attempts, "
                "leased_until, available_at) "
                "VALUES (?, ?, ?, ?, 'pending', 0, NULL, ?)",
                (created_at, action, user_id, payload_json, created_at),
            )
            outbox_id = cursor.lastrowid
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()

    if dispatch and _balancer_ready():
        _nudge()
    return outbox_id


def find_open_user_rec(user_id, record_uniq_id, database=None):
    """Id of a pending/leased user click for this chat+episode, else None.

    done/failed are ignored so a later tap can download again.
    """
    if record_uniq_id in (None, '', 'None') or user_id is None:
        return None
    if is_circle_user_id(user_id):
        return None
    database = _database(database)
    wanted = str(record_uniq_id)
    conn = _connect(database)
    try:
        rows = conn.execute(
            "SELECT id, payload_json FROM send_outbox "
            "WHERE action = 'rec' AND status IN ('pending', 'leased') "
            "AND user_id = ? AND user_id NOT GLOB 'c*'",
            (str(user_id),),
        ).fetchall()
    finally:
        conn.close()
    for row in rows:
        try:
            payload = json.loads(row['payload_json'] or '{}')
        except (TypeError, ValueError):
            continue
        if _record_uniq_id_from_payload(payload) == wanted:
            return int(row['id'])
    return None


def open_user_rec_links(user_id, database=None):
    """Enclosure links of this chat's clicks not delivered yet (pending/leased)."""
    if user_id is None or is_circle_user_id(user_id):
        return set()
    conn = _connect(_database(database))
    try:
        rows = conn.execute(
            "SELECT payload_json FROM send_outbox "
            "WHERE action = 'rec' AND status IN ('pending', 'leased') AND user_id = ?",
            (str(user_id),),
        ).fetchall()
    finally:
        conn.close()
    links = set()
    for row in rows:
        try:
            link = (json.loads(row['payload_json'] or '{}').get('func_params') or {}).get('link')
        except (TypeError, ValueError, AttributeError):
            continue
        if link:
            links.add(link)
    return links


def drop_circle_recipient(chat_id, record_uniq_id, database=None):
    """Take a chat off pending/leased circle recs for this episode.

    A user click should not wait for circle, and circle should not send
    the same file again after that click. Empty circle rows become done.
    """
    if record_uniq_id in (None, '', 'None') or chat_id is None:
        return 0
    database = _database(database)
    wanted = str(record_uniq_id)
    chat_id = _maybe_int(chat_id)
    dropped = 0
    conn = _connect(database)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            rows = conn.execute(
                "SELECT * FROM send_outbox "
                "WHERE action IN ('circle', 'rec') "
                "AND status IN ('pending', 'leased') "
                "AND user_id GLOB 'c*'",
            ).fetchall()
            for row in rows:
                try:
                    payload = json.loads(row['payload_json'] or '{}')
                except (TypeError, ValueError):
                    continue
                if _record_uniq_id_from_payload(payload) != wanted:
                    continue
                func_params = payload.get('func_params') or {}
                chats = _restore_id_map(func_params.get('chat_ids'))
                if chat_id not in chats:
                    continue
                chats.pop(chat_id, None)
                langs = _restore_id_map(func_params.get('utglangs'))
                langs.pop(chat_id, None)
                bitrates = _restore_id_map(func_params.get('bitratestg'))
                bitrates.pop(chat_id, None)
                func_params['chat_ids'] = _jsonable(chats)
                func_params['utglangs'] = _jsonable(langs)
                func_params['bitratestg'] = _jsonable(bitrates)
                payload['func_params'] = func_params
                payload_json = json.dumps(payload, ensure_ascii=False)
                if chats:
                    conn.execute(
                        "UPDATE send_outbox SET payload_json = ? "
                        "WHERE id = ? AND status IN ('pending', 'leased')",
                        (payload_json, row['id']),
                    )
                else:
                    conn.execute(
                        "UPDATE send_outbox "
                        "SET payload_json = ?, status = 'done', "
                        "leased_until = NULL "
                        "WHERE id = ? AND status IN ('pending', 'leased')",
                        (payload_json, row['id']),
                    )
                    _inflight_discard(database, row['id'])
                dropped += 1
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
    return dropped


def enqueue_user_rec(job, database=None, dispatch=True):
    """Enqueue a user click, or reuse pending/leased for the same episode.

    done/failed are not reused. Circle recipients for this episode are
    dropped so the click is not followed by a second circle send.
    """
    func_params = job.get('func_params') or {}
    podcast_info = func_params.get('podcastInfo') or {}
    record_uniq_id = podcast_info.get('recordUniqId')
    user_id = job.get('user_id')
    drop_circle_recipient(user_id, record_uniq_id, database=database)
    existing = find_open_user_rec(user_id, record_uniq_id, database=database)
    if existing is not None:
        if dispatch:
            _nudge()
        return existing
    return enqueue(job, database=database, dispatch=dispatch)


def release_stalled(database=None, now=None):
    """Stop holding jobs that made no progress for STALL_SECONDS.

    heartbeat() renews every in-flight lease while the process lives, so a
    worker stuck on a call that never returns would keep its row, and its
    user's place in the pool, until a restart, and MAX_ATTEMPTS would never
    count. A released id leaves the in-flight set: heartbeat stops renewing
    it, the lease expires, reclaim() makes the row pending and another worker
    retries it (attempts + 1). If the stuck call returns after all, its
    mark_done / fail_or_retry carry the old attempts and do nothing
    (at-least-once: the episode may be sent twice).
    """
    database = _database(database)
    stamp = time.monotonic() if now is None else now
    with _in_flight_lock:
        stalled = sorted(
            oid for (db, oid), last in _in_flight.items()
            if db == database and stamp - last >= STALL_SECONDS)
        for oid in stalled:
            _in_flight.pop((database, oid), None)
    for oid in stalled:
        logger.err(
            "outbox job id=%s made no progress for %d min: the worker is "
            "stuck; its lease is left to expire and the row is retried "
            "(at-least-once: the episode may be sent twice)" % (
                oid, STALL_SECONDS // 60))
    return stalled


def heartbeat(database=None, now=None):
    """Renew leased_until for jobs this process is still working on.

    Belt for work that is not calling touch() itself. The download/send
    path should touch the one outbox_id it holds. A job silent for
    STALL_SECONDS is released first, not renewed (release_stalled).
    """
    database = _database(database)
    release_stalled(database, now=now)
    ids = _inflight_ids(database)
    if not ids:
        return 0
    leased_until = iso_after(LEASE_SECONDS)
    placeholders = ",".join("?" * len(ids))
    conn = _connect(database)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                "UPDATE send_outbox SET leased_until = ? "
                "WHERE status = 'leased' AND id IN (%s)" % placeholders,
                [leased_until] + ids,
            )
            count = conn.execute("SELECT changes()").fetchone()[0]
            conn.execute("COMMIT")
            return count
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def touch(outbox_id, database=None, attempts=None):
    """Renew the lease of one in-progress job. Safe no-op if already done.

    A renewed lease is progress: heartbeat keeps covering the job, also one
    release_stalled() let go while its lease had not expired yet.
    """
    if outbox_id is None:
        return 0
    database = _database(database)
    leased_until = iso_after(LEASE_SECONDS)
    conn = _connect(database)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if attempts is None:
                conn.execute(
                    "UPDATE send_outbox SET leased_until = ? "
                    "WHERE id = ? AND status = 'leased'",
                    (leased_until, int(outbox_id)),
                )
            else:
                conn.execute(
                    "UPDATE send_outbox SET leased_until = ? "
                    "WHERE id = ? AND status = 'leased' AND attempts = ?",
                    (leased_until, int(outbox_id), int(attempts)),
                )
            count = conn.execute("SELECT changes()").fetchone()[0]
            conn.execute("COMMIT")
            if count:
                _inflight_add(database, outbox_id)
            return count
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def reclaim(database=None, force=False):
    """Move leased rows back to pending.

    Expired leases (leased_until in the past) are reclaimed unless this
    process still holds them in-flight (heartbeat should keep those leases
    in the future; skip-in-flight is the belt). force=True also reclaims
    unexpired leases — use that on process start, when the previous process
    is gone and in-flight is empty.
    """
    database = _database(database)
    now = now_iso()
    skip_ids = [] if force else _inflight_ids(database)
    conn = _connect(database)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if force:
                where = "status = 'leased'"
                params = []
            else:
                where = (
                    "status = 'leased' AND "
                    "(leased_until IS NULL OR leased_until <= ?)")
                params = [now]
            if skip_ids:
                placeholders = ",".join("?" * len(skip_ids))
                where += " AND id NOT IN (%s)" % placeholders
                params.extend(skip_ids)
            to_reclaim = conn.execute(
                "SELECT id, action, user_id, attempts FROM send_outbox "
                "WHERE " + where,
                params,
            ).fetchall()
            for row in to_reclaim:
                logger.warn(
                    "outbox reclaiming %s lease id=%s action=%s "
                    "user=%s attempts=%s "
                    "(at-least-once: episode may be sent twice)" % (
                        "force" if force else "expired",
                        row["id"], row["action"], row["user_id"],
                        row["attempts"]))
            if to_reclaim:
                conn.execute(
                    "UPDATE send_outbox "
                    "SET status = 'pending', leased_until = NULL "
                    "WHERE " + where,
                    params,
                )
            count = len(to_reclaim)
            conn.execute("COMMIT")
            return count
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def fail_exhausted(database=None):
    """Mark rows that already used MAX_ATTEMPTS as failed.

    Skip ids this process still holds: a worker may be on attempt 8.
    Does not alert the creator — these are leftovers, not a new failure.
    """
    database = _database(database)
    skip_ids = _inflight_ids(database)
    conn = _connect(database)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            where = (
                "status IN ('pending', 'leased') AND attempts >= ?")
            params = [MAX_ATTEMPTS]
            if skip_ids:
                placeholders = ",".join("?" * len(skip_ids))
                where += " AND id NOT IN (%s)" % placeholders
                params.extend(skip_ids)
            rows = conn.execute(
                "SELECT id FROM send_outbox WHERE " + where, params,
            ).fetchall()
            if rows:
                conn.execute(
                    "UPDATE send_outbox "
                    "SET status = 'failed', leased_until = NULL "
                    "WHERE " + where,
                    params,
                )
                logger.warn(
                    "outbox failed %s exhausted jobs (attempts>=%s)" % (
                        len(rows), MAX_ATTEMPTS))
            conn.execute("COMMIT")
            return len(rows)
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


_CIRCLE_ROW = "CASE WHEN action = 'circle' OR user_id GLOB 'c*'"


def claim(database=None, outbox_id=None, action=None):
    """Claim one available pending row. Returns a memory-queue job or None.

    Without outbox_id: user rec before circle. Clicks newest first (the
    person who tapped is waiting now); circle oldest first: one row per
    episode and one in flight per channel, so a catch-up arrives in order
    and an old row is never passed by newer ones.
    Skip a user who already has a leased row of the same action — one
    clicker cannot occupy every rec worker.
    Rows at MAX_ATTEMPTS are skipped (fail_exhausted marks them failed).
    """
    database = _database(database)
    now = now_iso()
    leased_until = iso_after(LEASE_SECONDS)
    conn = _connect(database)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if outbox_id is not None:
                row = conn.execute(
                    "SELECT * FROM send_outbox "
                    "WHERE id = ? AND status = 'pending' AND available_at <= ?",
                    (outbox_id, now),
                ).fetchone()
            else:
                params = [now, MAX_ATTEMPTS]
                action_sql = ""
                if action is not None:
                    action_sql = "AND action = ? "
                    params.append(action)
                row = conn.execute(
                    "SELECT * FROM send_outbox "
                    "WHERE status = 'pending' AND available_at <= ? "
                    "AND attempts < ? " + action_sql +
                    "AND NOT EXISTS ("
                    "SELECT 1 FROM send_outbox AS busy "
                    "WHERE busy.status = 'leased' "
                    "AND busy.user_id = send_outbox.user_id "
                    "AND busy.action = send_outbox.action) "
                    "ORDER BY " + _CIRCLE_ROW + " THEN 1 ELSE 0 END, "
                    + _CIRCLE_ROW + " THEN created_at END ASC, "
                    + _CIRCLE_ROW + " THEN id END ASC, "
                    "created_at DESC, id DESC LIMIT 1",
                    params,
                ).fetchone()
            if row is None:
                conn.execute("COMMIT")
                return None
            attempts = int(row['attempts']) + 1
            conn.execute(
                "UPDATE send_outbox "
                "SET status = 'leased', attempts = ?, leased_until = ? "
                "WHERE id = ? AND status = 'pending'",
                (attempts, leased_until, row['id']),
            )
            if conn.execute("SELECT changes()").fetchone()[0] != 1:
                conn.execute("ROLLBACK")
                return None
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        job = job_from_row(row)
        job['outbox_attempts'] = attempts
        _inflight_add(database, row['id'])
        return job
    finally:
        conn.close()


def mark_done(outbox_id, database=None, attempts=None):
    database = _database(database)
    changed = 0
    conn = _connect(database)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if attempts is None:
                conn.execute(
                    "UPDATE send_outbox "
                    "SET status = 'done', leased_until = NULL "
                    "WHERE id = ? AND status = 'leased'",
                    (outbox_id,),
                )
            else:
                conn.execute(
                    "UPDATE send_outbox "
                    "SET status = 'done', leased_until = NULL "
                    "WHERE id = ? AND status = 'leased' AND attempts = ?",
                    (outbox_id, attempts),
                )
            changed = conn.execute("SELECT changes()").fetchone()[0]
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
    if changed:
        _inflight_discard(database, outbox_id)


def update_rec_recipients(
        outbox_id, chat_ids, utglangs=None, bitratestg=None,
        database=None, attempts=None):
    """Rewrite remaining rec recipients on a leased row.

    Call after a partial Telegram ACK so a retry does not resend to chats
    that already got the episode.
    """
    if outbox_id is None:
        return 0
    database = _database(database)
    conn = _connect(database)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT * FROM send_outbox WHERE id = ?",
                (int(outbox_id),),
            ).fetchone()
            if (
                    row is None or row['status'] != 'leased'
                    or row['action'] not in REC_SEND_ACTIONS
            ):
                conn.execute("COMMIT")
                return 0
            if attempts is not None and int(row['attempts']) != int(attempts):
                conn.execute("COMMIT")
                return 0
            payload = json.loads(row['payload_json'])
            func_params = payload.get('func_params') or {}
            func_params['chat_ids'] = _jsonable(chat_ids or {})
            if utglangs is not None:
                func_params['utglangs'] = _jsonable(utglangs)
            if bitratestg is not None:
                func_params['bitratestg'] = _jsonable(bitratestg)
            payload['func_params'] = func_params
            conn.execute(
                "UPDATE send_outbox SET payload_json = ? WHERE id = ? "
                "AND status = 'leased'",
                (json.dumps(payload, ensure_ascii=False), int(outbox_id)),
            )
            changed = conn.execute("SELECT changes()").fetchone()[0]
            conn.execute("COMMIT")
            return int(changed)
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def _notify_permanently_failed(outbox_id, row, error):
    action = row.get("action") if row else "?"
    user_id = row.get("user_id") if row else "?"
    attempts = row.get("attempts") if row else "?"
    logger.err(
        "outbox job permanently failed id=%s action=%s user=%s "
        "attempts=%s error=%s" % (
            outbox_id, action, user_id, attempts, error))
    if not config.server:
        return
    try:
        from app.controller.builders.adminModule import send_message_to_creator
        send_message_to_creator(
            "#outbox_failed job %s action=%s user=%s after %s attempts: %s" % (
                outbox_id, action, user_id, attempts, error),
            level="error")
    except Exception as notify_e:
        logger.err("outbox failed to alert creator:", notify_e)
    if action in REC_SEND_ACTIONS:
        _notify_rec_unavailable(row)
        return
    try:
        from lib.telegram.general.message_master import outer_sender  # marks a chat that blocked the bot
        outer_sender(int(user_id), [{'type': 'text', 'text': "Не получилось отправить. Попробуйте ещё раз позже."}])
    except Exception as user_e:
        logger.err("outbox failed to alert user:", user_e)


def _notify_rec_unavailable(row):
    """Tell remaining listeners the file is gone; never int('c123')."""
    try:
        payload = json.loads(row.get('payload_json') or '{}')
    except (TypeError, ValueError):
        return
    func_params = payload.get('func_params') or {}
    info = func_params.get('podcastInfo') or {}
    link = func_params.get('link') or ''
    channel_link = info.get('channelLink') or info.get('itunesLink') or ''
    langs = _restore_id_map(func_params.get('utglangs') or {})
    try:
        from app.i18n.messages import format_record_unavailable
        from lib.telegram.general.message_master import outer_sender
    except Exception as import_e:
        logger.err("outbox rec unavailable imports:", import_e)
        return
    for chat_id in rec_recipient_chat_ids(row):
        lang = langs.get(chat_id) or 'en'
        try:
            text = format_record_unavailable(lang, channel_link, link)
            outer_sender(chat_id, [{'type': 'text', 'text': text}])
        except Exception as user_e:
            logger.err("outbox failed to alert rec chat:", chat_id, user_e)


def fail_or_retry(
        outbox_id, error=None, database=None, attempts=None, dispatch=True):
    """On worker exception: pending + backoff, or failed after MAX_ATTEMPTS."""
    database = _database(database)
    delay = None
    outcome = 'skipped'
    failed_row = None
    conn = _connect(database)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT * FROM send_outbox WHERE id = ?",
                (outbox_id,),
            ).fetchone()
            if row is None or row['status'] != 'leased':
                conn.execute("COMMIT")
                return outcome
            current_attempts = int(row['attempts'])
            if attempts is not None and current_attempts != int(attempts):
                conn.execute("COMMIT")
                return outcome
            if current_attempts >= MAX_ATTEMPTS or _is_terminal_rec_error(error):
                conn.execute(
                    "UPDATE send_outbox "
                    "SET status = 'failed', leased_until = NULL "
                    "WHERE id = ?",
                    (outbox_id,),
                )
                conn.execute("COMMIT")
                outcome = 'failed'
                failed_row = dict(row)
            else:
                delay = _retry_delay(current_attempts, error)
                conn.execute(
                    "UPDATE send_outbox "
                    "SET status = 'pending', leased_until = NULL, "
                    "available_at = ? "
                    "WHERE id = ?",
                    (iso_after(delay), outbox_id),
                )
                conn.execute("COMMIT")
                outcome = 'pending'
                failed_row = None
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()

    if outcome in ('failed', 'pending'):
        _inflight_discard(database, outbox_id)
    if outcome == 'failed':
        _notify_permanently_failed(outbox_id, failed_row, error)
    if outcome == 'pending' and dispatch and delay is not None:
        _schedule_retry(outbox_id, delay, database)
    return outcome


def get_row(outbox_id, database=None):
    database = _database(database)
    conn = _connect(database)
    try:
        row = conn.execute(
            "SELECT * FROM send_outbox WHERE id = ?", (outbox_id,)
        ).fetchone()
        return dict(row) if row is not None else None
    finally:
        conn.close()


def _keep_days(value, default):
    days = default if value is None else int(value)
    if days < 1:
        raise ValueError("outbox keep days must be at least 1")
    return days


def iso_before(days):
    delta = datetime.timedelta(days=max(int(days), 0))
    when = datetime.datetime.now(datetime.timezone.utc) - delta
    return when.strftime('%Y-%m-%dT%H:%M:%SZ')


def purge_old(
        database=None, done_after_days=None, failed_after_days=None):
    """Delete old done/failed rows. Never touches pending or leased.

    Does not VACUUM: that needs ~2x disk. SQLite reuses the freed pages.
    """
    database = _database(database)
    done_days = _keep_days(done_after_days, DONE_KEEP_DAYS)
    failed_days = _keep_days(failed_after_days, FAILED_KEEP_DAYS)
    done_cutoff = iso_before(done_days)
    failed_cutoff = iso_before(failed_days)
    conn = _connect(database)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                "DELETE FROM send_outbox "
                "WHERE status = 'done' AND created_at IS NOT NULL "
                "AND created_at < ?",
                (done_cutoff,),
            )
            done_deleted = conn.execute("SELECT changes()").fetchone()[0]
            conn.execute(
                "DELETE FROM send_outbox "
                "WHERE status = 'failed' AND created_at IS NOT NULL "
                "AND created_at < ?",
                (failed_cutoff,),
            )
            failed_deleted = conn.execute("SELECT changes()").fetchone()[0]
            conn.execute("COMMIT")
            return {
                'done': int(done_deleted),
                'failed': int(failed_deleted),
            }
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()

"""Podcasts made from a link or a file (app/service/studio): one row per text a chat sent.

A row is a draft when the text is read (the card with the lengths is shown), then
pending once a length is tapped, working while the jobs role makes it, and done or
failed. A draft nobody started expires after DRAFT_SECONDS, and a chat keeps at most
MAX_DRAFTS; the text of a row that ended (done, failed, expired, cancelled) is dropped,
its title and link or file name FORGET_SECONDS later: the source is the user's and is
kept only as long as the podcast needs it.

Minutes are a quota of the plan (features `studio_minutes`, in any 30 days): a start
reserves the length asked for in the transaction that checks what is left, so two
taps reserve once and two cards cannot both spend the last minutes. A done row is
charged what was made (`charged`, seconds, never more than reserved); a failed one
nothing. One podcast at a time per chat: a start while another is on its way is
refused.

Prod SQLite is 3.31: no RETURNING, claims use BEGIN IMMEDIATE.
Lock: python db/test_studio.py
"""
import secrets
import sqlite3
import threading
import time

from config import db_path
from db.connection import connect_sqlite

DRAFT, PENDING, WORKING, DONE, FAILED, EXPIRED, CANCELLED = (
    'draft', 'pending', 'working', 'done', 'failed', 'expired', 'cancelled')
ENDED = (DONE, FAILED, EXPIRED, CANCELLED)
QUOTA_DAYS = 30
DRAFT_SECONDS = 24 * 3600
# drafts a chat keeps (each holds up to 100k characters): a new one cancels the oldest past it
MAX_DRAFTS = 5
# the title and the link or file name of a row that ended are forgotten after this (stats keep the rest)
FORGET_SECONDS = 7 * 86400
LEASE_SECONDS = 30 * 60
MAX_ATTEMPTS = 2
KEEP_DAYS = 400
# start(): what came of it
STARTED, GONE, BUSY, QUOTA = 'started', 'gone', 'busy', 'quota'

_ready = set()
_lock = threading.Lock()
SCHEMA = '''
CREATE TABLE IF NOT EXISTS studio_jobs (
    id INTEGER PRIMARY KEY, ref TEXT NOT NULL UNIQUE, chat_id INTEGER NOT NULL, kind TEXT NOT NULL,
    origin TEXT NOT NULL, title TEXT NOT NULL, text TEXT, chars INTEGER NOT NULL,
    truncated INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, minutes INTEGER NOT NULL DEFAULT 0,
    reserved INTEGER NOT NULL DEFAULT 0, charged INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0, leased_until REAL,
    created_at REAL NOT NULL, started_at REAL, finished_at REAL,
    card_message INTEGER, reply_to INTEGER, lang TEXT, ui_lang TEXT
);
CREATE INDEX IF NOT EXISTS studio_jobs_chat ON studio_jobs(chat_id, status, started_at);
CREATE INDEX IF NOT EXISTS studio_jobs_status ON studio_jobs(status, id);
'''


def connect(database=None):
    database = db_path if database is None else database
    c = connect_sqlite(database)
    c.row_factory = sqlite3.Row
    with _lock:
        if database not in _ready or database == ':memory:':
            c.executescript(SCHEMA)
            _ready.add(database)
    return c


def _immediate(c):
    c.isolation_level = None
    c.execute('BEGIN IMMEDIATE')


def create_draft(chat_id, kind, origin, title, text, truncated=False, reply_to=None, ui_lang=None,
                 database=None, now=None) -> str:
    """A draft for the text read; its ref (what the card's buttons carry)."""
    ref = secrets.token_hex(6)
    now = time.time() if now is None else now
    c = connect(database)
    try:
        with c:
            c.execute('UPDATE studio_jobs SET status=?, text=NULL, finished_at=? WHERE id IN (SELECT id FROM '
                      'studio_jobs WHERE chat_id=? AND status=? ORDER BY id DESC LIMIT -1 OFFSET ?)',
                      (CANCELLED, now, int(chat_id), DRAFT, MAX_DRAFTS - 1))
            c.execute('INSERT INTO studio_jobs (ref, chat_id, kind, origin, title, text, chars, truncated, status, '
                      'created_at, reply_to, ui_lang) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                      (ref, int(chat_id), kind, str(origin)[:2000], str(title)[:500], text, len(text),
                       int(bool(truncated)), DRAFT, now, reply_to, ui_lang))
        return ref
    finally:
        c.close()


def job(ref, chat_id=None, database=None) -> dict | None:
    """The row of `ref`, only when it is `chat_id`'s (when given)."""
    c = connect(database)
    try:
        row = c.execute('SELECT * FROM studio_jobs WHERE ref=?', (str(ref),)).fetchone()
    finally:
        c.close()
    if row is None or (chat_id is not None and int(row['chat_id']) != int(chat_id)):
        return None
    return dict(row)


def set_card(ref, message_id, database=None):
    c = connect(database)
    try:
        with c:
            c.execute('UPDATE studio_jobs SET card_message=? WHERE ref=?', (message_id, ref))
    finally:
        c.close()


def _used(c, chat_id, since) -> int:
    return int(c.execute(
        "SELECT COALESCE(SUM(CASE WHEN status=? THEN charged ELSE reserved END), 0) FROM studio_jobs "
        "WHERE chat_id=? AND status IN (?,?,?) AND started_at>=?",
        (DONE, int(chat_id), PENDING, WORKING, DONE, since)).fetchone()[0])


def used_seconds(chat_id, now=None, database=None) -> int:
    """Seconds of the quota this chat used in the last 30 days: done ones as made, those on their way
    as reserved."""
    since = (time.time() if now is None else now) - QUOTA_DAYS * 86400
    c = connect(database)
    try:
        return _used(c, chat_id, since)
    finally:
        c.close()


def in_flight(chat_id, database=None) -> bool:
    c = connect(database)
    try:
        return c.execute('SELECT 1 FROM studio_jobs WHERE chat_id=? AND status IN (?,?) LIMIT 1',
                         (int(chat_id), PENDING, WORKING)).fetchone() is not None
    finally:
        c.close()


def start(ref, chat_id, minutes, limit_seconds, lang=None, database=None, now=None) -> str:
    """Queue the draft `ref` of `chat_id` for `minutes`, reserving them within `limit_seconds` of the
    last 30 days: STARTED, GONE (not this chat's draft any more: started, cancelled, expired, forged),
    BUSY (another podcast of the chat on its way), QUOTA (not enough left)."""
    now = time.time() if now is None else now
    need = int(minutes) * 60
    c = connect(database)
    try:
        _immediate(c)
        try:
            row = c.execute('SELECT chat_id, status FROM studio_jobs WHERE ref=?', (str(ref),)).fetchone()
            if row is None or int(row['chat_id']) != int(chat_id) or row['status'] != DRAFT:
                result = GONE
            elif c.execute('SELECT 1 FROM studio_jobs WHERE chat_id=? AND status IN (?,?) LIMIT 1',
                           (int(chat_id), PENDING, WORKING)).fetchone() is not None:
                result = BUSY
            elif need <= 0 or _used(c, chat_id, now - QUOTA_DAYS * 86400) + need > int(limit_seconds):
                result = QUOTA
            else:
                c.execute('UPDATE studio_jobs SET status=?, minutes=?, reserved=?, started_at=?, lang=? '
                          'WHERE ref=? AND status=?', (PENDING, int(minutes), need, now, lang, str(ref), DRAFT))
                result = STARTED
            c.execute('COMMIT')
            return result
        except Exception:
            c.execute('ROLLBACK')
            raise
    finally:
        c.close()


def cancel(ref, chat_id, database=None, now=None) -> bool:
    """Drop `chat_id`'s draft `ref` and its text; False when it is no draft of the chat."""
    c = connect(database)
    try:
        with c:
            return c.execute('UPDATE studio_jobs SET status=?, text=NULL, finished_at=? '
                             'WHERE ref=? AND chat_id=? AND status=?',
                             (CANCELLED, time.time() if now is None else now, str(ref), int(chat_id),
                              DRAFT)).rowcount > 0
    finally:
        c.close()


def claim(database=None, now=None) -> dict | None:
    """Lease the oldest pending row (or one whose lease ran out), or None."""
    now = time.time() if now is None else now
    c = connect(database)
    try:
        _immediate(c)
        try:
            row = c.execute('SELECT * FROM studio_jobs WHERE status=? OR (status=? AND leased_until<?) '
                            'ORDER BY id LIMIT 1', (PENDING, WORKING, now)).fetchone()
            if row is None:
                c.execute('COMMIT')
                return None
            c.execute('UPDATE studio_jobs SET status=?, attempts=attempts+1, leased_until=? WHERE id=?',
                      (WORKING, now + LEASE_SECONDS, row['id']))
            c.execute('COMMIT')
            claimed = dict(row)
            claimed['attempts'] += 1
            claimed['status'] = WORKING
            return claimed
        except Exception:
            c.execute('ROLLBACK')
            raise
    finally:
        c.close()


def finish(job_id, seconds, cost_usd, database=None, now=None):
    """Done: charged what was made, never more than reserved; the text goes."""
    c = connect(database)
    try:
        with c:
            c.execute('UPDATE studio_jobs SET status=?, charged=MIN(reserved, ?), cost_usd=?, text=NULL, '
                      'finished_at=?, leased_until=NULL WHERE id=?',
                      (DONE, max(int(seconds), 0), float(cost_usd), time.time() if now is None else now, job_id))
    finally:
        c.close()


def retry_or_fail(claimed, cost_usd=0.0, database=None, now=None) -> bool:
    """A failed attempt: back to pending while attempts are left, else failed (charged nothing, the text
    goes). True when it failed for good."""
    final = int(claimed['attempts']) >= MAX_ATTEMPTS
    c = connect(database)
    try:
        with c:
            if final:
                c.execute('UPDATE studio_jobs SET status=?, charged=0, cost_usd=cost_usd+?, text=NULL, '
                          'finished_at=?, leased_until=NULL WHERE id=?',
                          (FAILED, float(cost_usd), time.time() if now is None else now, claimed['id']))
            else:
                c.execute('UPDATE studio_jobs SET status=?, cost_usd=cost_usd+?, leased_until=NULL WHERE id=?',
                          (PENDING, float(cost_usd), claimed['id']))
        return final
    finally:
        c.close()


def cleanup(database=None, now=None) -> int:
    """Expire drafts older than DRAFT_SECONDS (their text goes) and forget rows past KEEP_DAYS;
    the drafts expired."""
    now = time.time() if now is None else now
    c = connect(database)
    try:
        with c:
            expired = c.execute('UPDATE studio_jobs SET status=?, text=NULL, finished_at=? '
                                'WHERE status=? AND created_at<?',
                                (EXPIRED, now, DRAFT, now - DRAFT_SECONDS)).rowcount
            c.execute('UPDATE studio_jobs SET text=NULL WHERE status IN (?,?,?,?) AND text IS NOT NULL', ENDED)
            c.execute("UPDATE studio_jobs SET title='', origin=kind WHERE status IN (?,?,?,?) AND finished_at<? "
                      "AND title!=''", (*ENDED, now - FORGET_SECONDS))
            c.execute('DELETE FROM studio_jobs WHERE created_at<?', (now - KEEP_DAYS * 86400,))
        return expired
    finally:
        c.close()

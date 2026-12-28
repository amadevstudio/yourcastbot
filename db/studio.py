"""Links and files made into summaries, texts and podcasts (app/service/studio): a row per card and per podcast.

A card is a draft row. A podcast's length tapped on it makes a row of its own, a copy of the
card's (`start`): pending, working while the jobs role makes it, then done or failed. That row
carries the card from then on (`card_message`: the worker edits it, and its buttons carry
the row's ref), so one card can make another length after the first.
The text serves the card's summary and full text too (`readable`), so it is kept
TEXT_SECONDS from when it was sent whatever the podcast did, then dropped (at once when
cancelled); a draft nobody started expires then, and a chat keeps at most MAX_DRAFTS.
The title and link or file name go FORGET_SECONDS after the row ended: the source is
the user's and is kept only as long as the card needs it.

What was made of a text is cached by the text's SHA-256 (`text_hash`, `studio_cache`):
its summary per language, its podcast (Telegram's file_id of the audio) per language,
length, model and voices. The same file sent again, forwarded or uploaded anew, or a
page whose text did not change, is served from it at no cost; a changed text is a new
hash. Only someone who has the same text reaches it, as an episode's summary is served
to anyone who has the episode; the cache keeps no source text.

Minutes are a quota of the plan (features `studio_minutes`, in any 30 days): a start
reserves the length asked for in the transaction that checks what is left, so two
taps reserve once and two cards cannot both spend the last minutes. A done row is
charged what was made (`charged`, seconds, never more than reserved); a failed one
nothing. One podcast at a time per chat: a start while another is on its way is
refused.

Prod SQLite is 3.31: no RETURNING, claims use BEGIN IMMEDIATE.
Lock: python db/test_studio.py
"""
import hashlib
import secrets
import sqlite3
import threading
import time

from config import db_path
from db.connection import connect_sqlite

DRAFT, PENDING, WORKING, DONE, FAILED, EXPIRED, CANCELLED = (
    'draft', 'pending', 'working', 'done', 'failed', 'expired', 'cancelled')
ACTIVE = (PENDING, WORKING)
ENDED = (DONE, FAILED, EXPIRED, CANCELLED)
QUOTA_DAYS = 30
DRAFT_SECONDS = TEXT_SECONDS = 24 * 3600
CACHE_DAYS = 180
SUMMARY, PODCAST = 'summary', 'podcast'  # studio_cache.kind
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
    card_message INTEGER, reply_to INTEGER, lang TEXT, ui_lang TEXT, text_hash TEXT
);
CREATE INDEX IF NOT EXISTS studio_jobs_chat ON studio_jobs(chat_id, status, started_at);
CREATE INDEX IF NOT EXISTS studio_jobs_status ON studio_jobs(status, id);
CREATE TABLE IF NOT EXISTS studio_cache (
    text_hash TEXT NOT NULL, kind TEXT NOT NULL, variant TEXT NOT NULL, value TEXT NOT NULL,
    cost_usd REAL NOT NULL DEFAULT 0, created_at REAL NOT NULL, PRIMARY KEY (text_hash, kind, variant)
);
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
    digest = text_hash(text)
    ref = secrets.token_hex(6)
    now = time.time() if now is None else now
    c = connect(database)
    try:
        with c:
            c.execute('UPDATE studio_jobs SET status=?, text=NULL, finished_at=? WHERE id IN (SELECT id FROM '
                      'studio_jobs WHERE chat_id=? AND status=? ORDER BY id DESC LIMIT -1 OFFSET ?)',
                      (CANCELLED, now, int(chat_id), DRAFT, MAX_DRAFTS - 1))
            c.execute('INSERT INTO studio_jobs (ref, chat_id, kind, origin, title, text, chars, truncated, status, '
                      'created_at, reply_to, ui_lang, text_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                      (ref, int(chat_id), kind, str(origin)[:2000], str(title)[:500], text, len(text),
                       int(bool(truncated)), DRAFT, now, reply_to, ui_lang, digest))
        return ref
    finally:
        c.close()


def text_hash(text) -> str:
    return hashlib.sha256(str(text or '').encode('utf-8')).hexdigest()


def cached(digest, kind, variant, database=None) -> str | None:
    """What was made of the text with SHA-256 `digest`: a summary, or a podcast's file_id; None."""
    c = connect(database)
    try:
        row = c.execute('SELECT value FROM studio_cache WHERE text_hash=? AND kind=? AND variant=?',
                        (digest, kind, variant)).fetchone()
        return row[0] if row else None
    finally:
        c.close()


def made_at(digest, kind, variant, database=None) -> float | None:
    """When what is cached was made (app/service/ai/engines.py tells an old one by it); None: nothing is."""
    c = connect(database)
    try:
        row = c.execute('SELECT created_at FROM studio_cache WHERE text_hash=? AND kind=? AND variant=?',
                        (digest, kind, variant)).fetchone()
        return row[0] if row else None
    finally:
        c.close()


def remember(digest, kind, variant, value, cost_usd=0.0, database=None, now=None):
    c = connect(database)
    try:
        with c:
            c.execute('INSERT OR REPLACE INTO studio_cache (text_hash, kind, variant, value, cost_usd, created_at) '
                      'VALUES (?,?,?,?,?,?)', (digest, kind, variant, str(value), float(cost_usd),
                                               time.time() if now is None else now))
    finally:
        c.close()


def forget(digest, kind, variant, *, value, database=None) -> bool:
    """Forget a rejected file_id only if it is still the one cached for this variant."""
    c = connect(database)
    try:
        with c:
            return c.execute('DELETE FROM studio_cache WHERE text_hash=? AND kind=? AND variant=? AND value=?',
                             (digest, kind, variant, value)).rowcount == 1
    finally:
        c.close()


def readable(ref, chat_id, database=None) -> dict | None:
    """`chat_id`'s row of `ref` while its text is kept (the card's summary and full text), else None."""
    row = job(ref, chat_id, database)
    return row if row is not None and row.get('text') and row['status'] not in (CANCELLED, EXPIRED) else None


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


def _used(c, chat_id, since) -> int:
    return int(c.execute(
        "SELECT COALESCE(SUM(CASE WHEN status=? THEN charged ELSE reserved END), 0) FROM studio_jobs "
        "WHERE chat_id=? AND status IN (?,?,?) AND started_at>=?",
        (DONE, int(chat_id), *ACTIVE, DONE, since)).fetchone()[0])


def used_seconds(chat_id, now=None, database=None) -> int:
    """Seconds of the quota this chat used in the last 30 days: done ones as made, those on their way
    as reserved."""
    since = (time.time() if now is None else now) - QUOTA_DAYS * 86400
    c = connect(database)
    try:
        return _used(c, chat_id, since)
    finally:
        c.close()


def _in_flight(c, chat_id) -> bool:
    return c.execute('SELECT 1 FROM studio_jobs WHERE chat_id=? AND status IN (?,?) LIMIT 1',
                     (int(chat_id), *ACTIVE)).fetchone() is not None


def in_flight(chat_id, database=None) -> bool:
    c = connect(database)
    try:
        return _in_flight(c, chat_id)
    finally:
        c.close()


def start(ref, chat_id, minutes, limit_seconds, lang=None, message_id=None, database=None,
          now=None) -> tuple[str, str | None]:
    """Queue a podcast of `minutes` of the text of `chat_id`'s card `ref`, reserving them within
    `limit_seconds` of the last 30 days, as a row of its own that carries the card (`message_id`). What
    came of it and the new row's ref: STARTED; GONE (no text of the chat's there: cancelled, expired,
    forged), BUSY (another podcast of the chat on its way), QUOTA (not enough left): None."""
    now = time.time() if now is None else now
    need = int(minutes) * 60
    c = connect(database)
    try:
        _immediate(c)
        try:
            row = c.execute('SELECT id, text, created_at, status FROM studio_jobs WHERE ref=? AND chat_id=?',
                            (str(ref), int(chat_id))).fetchone()
            new_ref = None
            if (row is None or not row['text'] or row['created_at'] < now - TEXT_SECONDS
                    or row['status'] in (EXPIRED, CANCELLED)):
                result = GONE
            elif _in_flight(c, chat_id):
                result = BUSY
            elif need <= 0 or _used(c, chat_id, now - QUOTA_DAYS * 86400) + need > int(limit_seconds):
                result = QUOTA
            else:
                new_ref = secrets.token_hex(6)
                c.execute(
                    'INSERT INTO studio_jobs (ref, chat_id, kind, origin, title, text, chars, truncated, status, '
                    'minutes, reserved, created_at, started_at, lang, ui_lang, reply_to, text_hash, card_message) '
                    'SELECT ?, chat_id, kind, origin, title, text, chars, truncated, ?, ?, ?, created_at, ?, ?, '
                    'ui_lang, reply_to, text_hash, ? FROM studio_jobs WHERE id=?',
                    (new_ref, PENDING, int(minutes), need, now, lang, message_id, row['id']))
                result = STARTED
            c.execute('COMMIT')
            return result, new_ref
        except Exception:
            c.execute('ROLLBACK')
            raise
    finally:
        c.close()


def cancel(ref, chat_id, database=None, now=None) -> bool:
    """Drop the text of `chat_id`'s card `ref`, in every row of the chat that holds it (the draft and the
    podcasts made of it; not one on its way); False when there is none."""
    now = time.time() if now is None else now
    c = connect(database)
    try:
        with c:
            row = c.execute('SELECT text_hash FROM studio_jobs WHERE ref=? AND chat_id=? AND text IS NOT NULL '
                            'AND status NOT IN (?,?,?,?)', (str(ref), int(chat_id), *ACTIVE, CANCELLED, EXPIRED)
                            ).fetchone()
            if row is None:
                return False
            c.execute('UPDATE studio_jobs SET status=CASE WHEN status=? THEN ? ELSE status END, text=NULL, '
                      'finished_at=COALESCE(finished_at, ?) WHERE chat_id=? AND text_hash=? AND text IS NOT NULL '
                      'AND status NOT IN (?,?)', (DRAFT, CANCELLED, now, int(chat_id), row['text_hash'], *ACTIVE))
            return True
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
    """Done: charged what was made, never more than reserved (the text stays for the card's summary and
    full text, until TEXT_SECONDS)."""
    c = connect(database)
    try:
        with c:
            c.execute('UPDATE studio_jobs SET status=?, charged=MIN(reserved, ?), cost_usd=cost_usd+?, '
                      'finished_at=?, leased_until=NULL WHERE id=?',
                      (DONE, max(int(seconds), 0), float(cost_usd), time.time() if now is None else now, job_id))
    finally:
        c.close()


def retry_or_fail(claimed, cost_usd=0.0, database=None, now=None) -> bool:
    """A failed attempt: back to pending while attempts are left, else failed (charged nothing). True when
    it failed for good."""
    final = int(claimed['attempts']) >= MAX_ATTEMPTS
    c = connect(database)
    try:
        with c:
            if final:
                c.execute('UPDATE studio_jobs SET status=?, charged=0, cost_usd=cost_usd+?, '
                          'finished_at=?, leased_until=NULL WHERE id=?',
                          (FAILED, float(cost_usd), time.time() if now is None else now, claimed['id']))
            else:
                c.execute('UPDATE studio_jobs SET status=?, cost_usd=cost_usd+?, leased_until=NULL WHERE id=?',
                          (PENDING, float(cost_usd), claimed['id']))
        return final
    finally:
        c.close()


def cleanup(database=None, now=None) -> int:
    """Expire drafts older than DRAFT_SECONDS, drop texts older than TEXT_SECONDS (not of a podcast on its
    way: the worker still reads it), forget titles FORGET_SECONDS after a row ended, cache entries past
    CACHE_DAYS and rows past KEEP_DAYS; the drafts expired."""
    now = time.time() if now is None else now
    c = connect(database)
    try:
        with c:
            expired = c.execute('UPDATE studio_jobs SET status=?, text=NULL, finished_at=? '
                                'WHERE status=? AND created_at<?',
                                (EXPIRED, now, DRAFT, now - DRAFT_SECONDS)).rowcount
            c.execute('UPDATE studio_jobs SET text=NULL WHERE text IS NOT NULL AND status NOT IN (?,?) '
                      'AND (created_at<? OR status=?)', (*ACTIVE, now - TEXT_SECONDS, CANCELLED))
            c.execute('DELETE FROM studio_cache WHERE created_at<?', (now - CACHE_DAYS * 86400,))
            c.execute("UPDATE studio_jobs SET title='', origin=kind WHERE status IN (?,?,?,?) AND finished_at<? "
                      "AND title!=''", (*ENDED, now - FORGET_SECONDS))
            c.execute('DELETE FROM studio_jobs WHERE created_at<?', (now - KEEP_DAYS * 86400,))
        return expired
    finally:
        c.close()
